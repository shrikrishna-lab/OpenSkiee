"""Windows audio capture (MicRecorder) and TTS playback (SpeechSpeaker) helpers."""

from __future__ import annotations

import array
import ctypes
import queue
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from typing import Any

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_FUNCTION = 0x00030000
WIM_DATA = 0x3C0

VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_SPACE = 0x20


class _WaveFormatEx(ctypes.Structure):
    _fields_ = [
        ("wFormatTag", wintypes.WORD),
        ("nChannels", wintypes.WORD),
        ("nSamplesPerSec", wintypes.DWORD),
        ("nAvgBytesPerSec", wintypes.DWORD),
        ("nBlockAlign", wintypes.WORD),
        ("wBitsPerSample", wintypes.WORD),
        ("cbSize", wintypes.WORD),
    ]


class _WaveHdr(ctypes.Structure):
    _fields_ = [
        ("lpData", ctypes.c_void_p),
        ("dwBufferLength", wintypes.DWORD),
        ("dwBytesRecorded", wintypes.DWORD),
        ("dwUser", ctypes.c_size_t),
        ("dwFlags", wintypes.DWORD),
        ("dwLoops", wintypes.DWORD),
        ("lpNext", ctypes.c_void_p),
        ("reserved", ctypes.c_size_t),
    ]


_WAVE_IN_PROC = (
    ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t, ctypes.c_size_t)
    if sys.platform == "win32"
    else None
)


def _configure_winmm(winmm: Any) -> Any:
    """Attach explicit 64-bit-safe argtypes and restype to WinMM waveIn functions."""
    if getattr(winmm, "_freefall_configured", False):
        return winmm
    p_handle = ctypes.POINTER(wintypes.HANDLE)
    p_wfx = ctypes.POINTER(_WaveFormatEx)
    p_hdr = ctypes.POINTER(_WaveHdr)

    winmm.waveInOpen.argtypes = [p_handle, wintypes.UINT, p_wfx, ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
    winmm.waveInOpen.restype = wintypes.UINT

    for fn in (winmm.waveInPrepareHeader, winmm.waveInAddBuffer, winmm.waveInUnprepareHeader):
        fn.argtypes = [wintypes.HANDLE, p_hdr, wintypes.UINT]
        fn.restype = wintypes.UINT

    for fn in (winmm.waveInStart, winmm.waveInReset, winmm.waveInClose):
        fn.argtypes = [wintypes.HANDLE]
        fn.restype = wintypes.UINT

    winmm._freefall_configured = True
    return winmm


_VK_MAP = {
    "ctrl": VK_CONTROL,
    "control": VK_CONTROL,
    "alt": VK_MENU,
    "menu": VK_MENU,
    "shift": 0x10,
    "space": VK_SPACE,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
}


def parse_hotkey_vks(hotkey: str) -> tuple[int, ...]:
    """Parse a human-readable hotkey string (e.g. 'Ctrl+Alt+Space') to VK codes."""
    vks: list[int] = []
    for raw in str(hotkey or "").split("+"):
        tok = raw.strip().lower()
        if not tok:
            continue
        if tok in _VK_MAP:
            vks.append(_VK_MAP[tok])
        elif len(tok) == 1 and tok.isalnum():
            vks.append(ord(tok.upper()))
        elif tok.startswith("f") and tok[1:].isdigit():
            fn = int(tok[1:])
            if 1 <= fn <= 24:
                vks.append(0x6F + fn)
    return tuple(vks) if vks else (VK_CONTROL, VK_MENU, VK_SPACE)


def hotkey_down(hotkey: str = "Ctrl+Alt+Space") -> bool:
    """True while the configured Push-to-Talk chord is held on Windows."""
    if sys.platform != "win32":
        return False
    u32 = ctypes.windll.user32
    return all((u32.GetAsyncKeyState(vk) & 0x8000) != 0 for vk in parse_hotkey_vks(hotkey))


class MicRecorder:
    """Records PCM16 audio: sounddevice if installed, else WinMM.

    The recording is delivered as ``rate`` Hz mono by default (24 kHz for the
    brain).  WinMM commonly only opens a laptop microphone array at its own
    mix format (48 kHz stereo), and asking Windows to downmix on the way in
    both quiets the signal and can cancel the two capsules against each other.
    So when 24 kHz mono is asked for, capture at 48 kHz stereo if the device
    accepts it, keep the louder channel and average sample pairs down to
    24 kHz mono.
    """

    def __init__(self, rate: int = 24000, channels: int = 1, chunk_ms: int = 100):
        self.rate = rate
        self.channels = channels
        self.chunk_samples = max(240, int(rate * chunk_ms / 1000))
        self._chunk_ms = chunk_ms
        self._q: queue.Queue[bytes] = queue.Queue(maxsize=64)
        self._lock = threading.Lock()
        self._stopping = False
        self._sd_stream: Any = None
        self._winmm: Any = None
        self._hwi: wintypes.HANDLE | None = None
        self._bufs: list[tuple[_WaveHdr, ctypes.Array]] = []
        self._cb_ref: Any = None
        self._cap_rate = rate
        self._cap_channels = channels
        self._carry = array.array("h")
        self.backend = "none"

    def start(self) -> bool:
        self.stop()
        with self._lock:
            self._stopping = False
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        if self._try_sounddevice():
            self.backend = "sounddevice"
            return True
        if sys.platform == "win32" and self._start_winmm():
            self.backend = "winmm"
            return True
        self.backend = "none"
        return False

    def _push(self, pcm: bytes) -> None:
        if not pcm:
            return
        try:
            self._q.put_nowait(pcm)
        except queue.Full:
            try:
                self._q.get_nowait()
                self._q.put_nowait(pcm)
            except queue.Empty:
                pass

    def _try_sounddevice(self) -> bool:
        try:
            import sounddevice as sd  # type: ignore
        except Exception:
            return False
        try:

            def callback(indata, _frames, _time_info, _status):
                self._push(bytes(indata))

            stream = sd.RawInputStream(
                samplerate=self.rate,
                channels=self.channels,
                dtype="int16",
                blocksize=self.chunk_samples,
                callback=callback,
            )
            stream.start()
            self._sd_stream = stream
            return True
        except Exception:
            self._sd_stream = None
            return False

    def _to_target(self, pcm: bytes) -> bytes:
        """Turn one captured buffer into the configured rate/channel PCM16."""
        if not pcm:
            return b""
        cap_rate, cap_ch = self._cap_rate, self._cap_channels
        rate, channels = self.rate, self.channels
        if (cap_rate, cap_ch) == (rate, channels):
            return pcm
        src = array.array("h")
        src.frombytes(pcm[: len(pcm) // 2 * 2])
        if sys.byteorder != "little":
            src.byteswap()
        frames = len(src) // cap_ch
        if frames == 0:
            return b""
        if cap_ch > 1:
            # Laptop arrays can wire the capsules out of phase: their sum
            # cancels, so use whichever channel carries the most energy.
            best, best_energy = 0, -1
            for c in range(cap_ch):
                ch = src[c : frames * cap_ch : cap_ch]
                energy = sum(v * v for v in ch)
                if energy > best_energy:
                    best, best_energy = c, energy
            src = src[best : frames * cap_ch : cap_ch]
        else:
            src = src[:frames]
        if cap_rate == rate:
            mono = src
        elif cap_rate == rate * 2:
            if self._carry:
                src = array.array("h", [self._carry[0]]) + src
                self._carry = array.array("h")
            pairs = len(src) // 2
            mono = array.array("h", [0]) * pairs
            for i in range(pairs):
                mono[i] = (src[2 * i] + src[2 * i + 1]) // 2
            if len(src) & 1:
                self._carry = array.array("h", [src[-1]])
        else:
            out_len = max(1, int(len(src) * rate / cap_rate))
            step = cap_rate / rate
            mono = array.array("h", [0]) * out_len
            for i in range(out_len):
                pos = i * step
                j = min(int(pos), len(src) - 1)
                frac = pos - j
                nxt = src[min(j + 1, len(src) - 1)]
                mono[i] = int(round(src[j] + (nxt - src[j]) * frac))
        if channels != 1:
            multi = array.array("h", [0]) * (len(mono) * channels)
            for c in range(channels):
                multi[c::channels] = mono
            mono = multi
        if sys.byteorder != "little":
            mono.byteswap()
        return mono.tobytes()

    def _push_capture(self, pcm: bytes) -> None:
        self._push(self._to_target(pcm))

    def _start_winmm(self) -> bool:
        if _WAVE_IN_PROC is None:
            return False
        winmm = _configure_winmm(ctypes.windll.winmm)
        if (self.rate, self.channels) == (24000, 1):
            formats = [(48000, 2), (48000, 1), (24000, 2), (24000, 1)]
        else:
            formats = [(self.rate, self.channels)]
        seen: set[tuple[int, int]] = set()
        for cap_rate, cap_ch in formats:
            if (cap_rate, cap_ch) in seen:
                continue
            seen.add((cap_rate, cap_ch))
            if self._open_winmm(winmm, cap_rate, cap_ch):
                return True
        return False

    def _open_winmm(self, winmm: Any, cap_rate: int, cap_ch: int) -> bool:
        with self._lock:
            self._stopping = False
        self._cap_rate = cap_rate
        self._cap_channels = cap_ch
        self._carry = array.array("h")
        wfx = _WaveFormatEx(
            wFormatTag=WAVE_FORMAT_PCM,
            nChannels=cap_ch,
            nSamplesPerSec=cap_rate,
            nAvgBytesPerSec=cap_rate * cap_ch * 2,
            nBlockAlign=cap_ch * 2,
            wBitsPerSample=16,
            cbSize=0,
        )
        hwi = wintypes.HANDLE()
        by_ptr: dict[int, tuple[_WaveHdr, ctypes.Array]] = {}

        def on_wave(_handle, msg, _inst, param1, _param2):
            if msg != WIM_DATA:
                return
            entry = by_ptr.get(int(param1))
            if entry is None:
                return
            hdr, _raw = entry
            with self._lock:
                if self._stopping or self._hwi is None or not self._hwi.value:
                    return
                n = int(hdr.dwBytesRecorded)
                if n > 0 and hdr.lpData:
                    self._push_capture(ctypes.string_at(hdr.lpData, n))
                hdr.dwBytesRecorded = 0
                if not self._stopping and self._hwi is not None and self._hwi.value:
                    winmm.waveInAddBuffer(self._hwi, ctypes.byref(hdr), ctypes.sizeof(_WaveHdr))

        cb = _WAVE_IN_PROC(on_wave)
        cb_addr = ctypes.cast(cb, ctypes.c_void_p).value or 0
        rc = winmm.waveInOpen(ctypes.byref(hwi), WAVE_MAPPER, ctypes.byref(wfx), cb_addr, 0, CALLBACK_FUNCTION)
        if rc != 0 or not hwi.value:
            return False

        frames = max(240, int(cap_rate * self._chunk_ms / 1000))
        buf_bytes = frames * cap_ch * 2
        entries: list[tuple[_WaveHdr, ctypes.Array]] = []
        try:
            for _ in range(4):
                raw = (ctypes.c_ubyte * buf_bytes)()
                hdr = _WaveHdr(
                    lpData=ctypes.cast(raw, ctypes.c_void_p).value,
                    dwBufferLength=buf_bytes,
                )
                if winmm.waveInPrepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(_WaveHdr)) != 0:
                    raise OSError("waveInPrepareHeader failed")
                if winmm.waveInAddBuffer(hwi, ctypes.byref(hdr), ctypes.sizeof(_WaveHdr)) != 0:
                    raise OSError("waveInAddBuffer failed")
                entries.append((hdr, raw))
                by_ptr[ctypes.addressof(hdr)] = (hdr, raw)
            if winmm.waveInStart(hwi) != 0:
                raise OSError("waveInStart failed")
        except Exception:
            with self._lock:
                self._stopping = True
            winmm.waveInReset(hwi)
            for hdr, _ in entries:
                winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(_WaveHdr))
            winmm.waveInClose(hwi)
            return False

        with self._lock:
            self._winmm = winmm
            self._hwi = hwi
            self._bufs = entries
            self._cb_ref = cb
        return True

    def drain(self) -> list[bytes]:
        chunks: list[bytes] = []
        while True:
            try:
                chunks.append(self._q.get_nowait())
            except queue.Empty:
                break
        return chunks

    def stop(self) -> None:
        if self._sd_stream is not None:
            try:
                self._sd_stream.stop()
                self._sd_stream.close()
            except Exception:
                pass
            self._sd_stream = None

        with self._lock:
            self._stopping = True
            winmm = self._winmm
            hwi = self._hwi
            bufs = list(self._bufs)

        if winmm is not None and hwi is not None and hwi.value:
            try:
                winmm.waveInReset(hwi)
            except Exception:
                pass
            for hdr, _ in bufs:
                try:
                    winmm.waveInUnprepareHeader(hwi, ctypes.byref(hdr), ctypes.sizeof(_WaveHdr))
                except Exception:
                    pass
            try:
                winmm.waveInClose(hwi)
            except Exception:
                pass

        with self._lock:
            self._winmm = None
            self._hwi = None
            self._bufs = []
            self._cb_ref = None
        self.backend = "none"


class SpeechSpeaker:
    """Non-blocking Windows TTS helper for `say` utterances."""

    def __init__(self):
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._last_text = ""
        self._last_ts = 0.0

    def speak(self, text: str) -> None:
        cleaned = " ".join((text or "").split())
        if not cleaned or sys.platform != "win32":
            return
        now = time.monotonic()
        if cleaned == self._last_text and now - self._last_ts < 2.0:
            return
        self._last_text = cleaned
        self._last_ts = now
        self.stop()
        safe = cleaned.replace("'", "''")
        ps = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Speak('{safe}')"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-Command", ps],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            with self._lock:
                self._proc = proc
        except Exception:
            pass

    def stop(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
