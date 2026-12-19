"""Hex/OpenCode-compatible Dot Scope simulation for the floating pill.

Pure-Python port of the ``rune_hud::dot_scope`` simulation from Hex
(https://github.com/anomalyco/hex): a field of dots lit by a braided pair of
oscilloscope traces that follow the voice, with a phosphor tail.  The
simulation is deterministic and runs on fixed steps, so any frame rate draws
the same picture.  ``advance`` yields one (brightness, freshness) pair per dot
row by row; the UI turns those into the rounded plate, glow, halo and dots.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Iterable

TAU = math.tau

# The original steps physics at 240 Hz and beams every other step.  The Python
# port steps at 120 Hz and beams every other step (60 Hz), which keeps the same
# exponential smoothing while being cheap enough for a Tk event loop.
STEP = 1.0 / 120.0
BEAM_EVERY = 2

HISTORY = 512
SAMPLES_PER_COLUMN = 3
SPEEDS = (0.8, 1.25, 1.85, 2.6)
BASE = (0.55, 0.42, 0.3, 0.2)
SPATIAL = (1.4, 2.4, 3.8, 5.6)

START_WIDTH = 30.0
ENTER = 0.42
WIPE = 0.3
PASS_INSET = 9.0
PHOSPHOR_HEAD = 0.15
BREATH_PERIOD = 5.5
HIDDEN_SCALE = 0.9
HIDDEN_SOFTNESS = 3.0
WORK_HELIX = 2.6
FLOW_SPACING = 0.7
CARRIER_REST = 0.14
RING_BIRTH = 0.15
BEAM_FADE = 0.14

MAX_COLUMNS = 96
MAX_ROWS = 15
MAX_DOTS = 1024
PLATE_HEIGHT = 26.0

# Stage names used by the pill.
RECORDING = "recording"
PROCESSING = "processing"
DONE = "done"
FAILED = "failed"


@dataclass(frozen=True)
class DotScopeTuning:
    """Dot Scope defaults from Hex's prototype."""

    columns: int = 43
    rows: int = 9
    spacing: float = 2.6
    width: float = 112.0
    processing_width: float = 76.0
    height: float = PLATE_HEIGHT
    braid_speed: float = 1.0
    helix_cycles: float = 1.6
    gain: float = 1.0
    response: float = 6.5
    release: float = 0.15
    history_speed: float = 150.0
    phosphor: float = 0.6
    glow: float = 1.0
    saturation: float = 1.0
    shimmer_pass: float = 0.55
    shimmer: float = 1.0
    transition: float = 0.3
    bounce: float = 0.15
    auto_level: bool = True
    auto_release: float = 3.0
    noise_floor: float = -60.0
    processing: str = "flow"


@dataclass(frozen=True)
class DotPose:
    width: float
    height: float
    opacity: float
    scale: float
    softness: float
    cool: float
    fail: float
    glow: float
    grid: float
    live: float
    reveal: float
    level: float
    clock: float
    done: float
    shift: float


@dataclass(frozen=True)
class DotPalette:
    """Dot Scope's colours for one frame, sRGB floats in [0, 1]."""

    base: tuple[float, float, float]
    core: tuple[float, float, float]
    plate: tuple[float, float, float, float]
    rim: tuple[float, float, float, float]
    shadow: tuple[float, float, float, float]

    def rgb(self, key: str, alpha: float | None = None) -> tuple[float, float, float, float]:
        col = getattr(self, key)
        if alpha is None:
            return (col[0], col[1], col[2], 1.0)
        return (col[0], col[1], col[2], alpha)


def fixed_level(loudness: float) -> float:
    return _clamp((loudness + 40.0) / 30.0, 0.0, 1.0)


AUTO_MIN_SPAN = 16.0
AUTO_RANGE = 24.0
AUTO_ROOM_MARGIN = 5.0
AUTO_ATTACK = 0.04
ROOM_FALL = 0.3
ROOM_RISE = 6.0


class AutoLevel:
    """Slow auto level: the recent peak reads as full, the room as silent."""

    __slots__ = ("peak", "room")

    def __init__(self, peak: float = -30.0, room: float = -55.0):
        self.peak = peak
        self.room = room

    def copy(self) -> "AutoLevel":
        return AutoLevel(self.peak, self.room)

    def step(self, loudness: float, h: float, release: float, noise_floor: float) -> float:
        db = max(loudness, -120.0)
        room_time = ROOM_FALL if db < self.room else ROOM_RISE
        self.room += (db - self.room) * (1.0 - math.exp(-h / room_time))
        lowest = max(self.room, noise_floor) + AUTO_MIN_SPAN
        if db > self.peak:
            self.peak += (db - self.peak) * (1.0 - math.exp(-h / AUTO_ATTACK))
        else:
            self.peak += (lowest - self.peak) * (1.0 - math.exp(-h / max(release, 1e-3)))
        self.peak = max(self.peak, lowest)
        return self.level(db, noise_floor)

    def level(self, loudness: float, noise_floor: float) -> float:
        low = max(max(self.room, noise_floor) + AUTO_ROOM_MARGIN, self.peak - AUTO_RANGE)
        return _clamp((loudness - low) / max(self.peak - low, 1.0), 0.0, 1.0)


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else hi if value > hi else value


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _smoothstep(a: float, b: float, x: float) -> float:
    if b == a:
        t = 1.0 if x >= b else 0.0
    else:
        t = _clamp((x - a) / (b - a), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _bump(d: float, w: float) -> float:
    r = d / w
    return math.exp(-r * r)


def _hermite(start: float, speed: float, end: float, t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    t2 = t * t
    t3 = t2 * t
    return (2.0 * t3 - 3.0 * t2 + 1.0) * start + (t3 - 2.0 * t2 + t) * WIPE * speed + (3.0 * t2 - 2.0 * t3) * end


def _pass_position(p: float) -> float:
    return 0.5 - 0.5 * math.cos(math.pi * _clamp(p, 0.0, 1.0))


@dataclass(frozen=True)
class _Spec:
    duration: float
    bounce: float

    def omega(self) -> float:
        return TAU / max(self.duration, 0.01)

    def zeta(self) -> float:
        if self.bounce >= 0.0:
            return max(1.0 - self.bounce, 0.0)
        return 1.0 / max(1.0 + self.bounce, 0.01)


class _Spring:
    __slots__ = ("x", "v", "target")

    def __init__(self, x: float):
        self.x = x
        self.v = 0.0
        self.target = x

    def jump(self, x: float) -> None:
        self.x = x
        self.v = 0.0
        self.target = x

    def step_to(self, target: float, spec: _Spec, dt: float) -> None:
        self.target = target
        if dt <= 0.0:
            return
        omega = spec.omega()
        zeta = spec.zeta()
        x0 = self.x - target
        v0 = self.v
        if zeta < 1.0 - 1e-4:
            decay = zeta * omega
            omega_d = omega * math.sqrt(1.0 - zeta * zeta)
            exp = math.exp(-decay * dt)
            sin = math.sin(omega_d * dt)
            cos = math.cos(omega_d * dt)
            sin_over_d = sin / omega_d
            self.x = target + exp * (x0 * (cos + decay * sin_over_d) + v0 * sin_over_d)
            self.v = exp * (-x0 * omega * omega * sin_over_d + v0 * (cos - decay * sin_over_d))
        elif zeta > 1.0 + 1e-4:
            root = math.sqrt(zeta * zeta - 1.0)
            root_sum = zeta + root
            slow_root = -omega / root_sum
            fast_root = -omega * root_sum
            denom = slow_root - fast_root
            slow_exp = math.exp(slow_root * dt)
            fast_exp = math.exp(fast_root * dt)
            p00 = (-fast_root * slow_exp + slow_root * fast_exp) / denom
            p01 = (slow_exp - fast_exp) / denom
            p10 = slow_root * fast_root * (fast_exp - slow_exp) / denom
            p11 = (slow_root * slow_exp - fast_root * fast_exp) / denom
            self.x = target + p00 * x0 + p01 * v0
            self.v = p10 * x0 + p11 * v0
        else:
            exp = math.exp(-omega * dt)
            c = v0 + omega * x0
            self.x = target + (x0 + c * dt) * exp
            self.v = (v0 - omega * c * dt) * exp


_REDUCED_FADE = _Spec(0.16, 0.0)
_LAND = _Spec(0.08, 0.0)


class _Voice:
    __slots__ = ("level", "reservoir", "energy", "kick", "kick_velocity", "band")

    def __init__(self) -> None:
        self.level = 0.0
        self.reservoir = 0.0
        self.energy = 0.0
        self.kick = 0.0
        self.kick_velocity = 0.0
        self.band = 0.0

    def step(self, raw: float, h: float) -> None:
        previous = self.level
        time = 0.035 if raw > self.level else 0.095
        self.level += (raw - self.level) * (1.0 - math.exp(-h / time))
        rise = max((self.level - previous) / h, 0.0)
        self.reservoir += (1.75 * self.level * self.level - self.reservoir / 1.8) * h
        self.energy = 1.0 - math.exp(-self.reservoir * 1.45)
        w, z = TAU * 1.3, 0.22
        self.kick_velocity += (
            -w * w * self.kick - 2.0 * z * w * self.kick_velocity + 15.0 * rise + 2.2 * self.level
        ) * h
        self.kick += self.kick_velocity * h
        time = 0.025 if raw > self.band else 0.14
        self.band += (raw - self.band) * (1.0 - math.exp(-h / time))


class _Trace:
    __slots__ = (
        "envelope",
        "amplitude",
        "amplitude_velocity",
        "glow_fast",
        "glow_spring",
        "glow_spring_velocity",
        "glow_slow",
        "glow",
        "phases",
        "history",
        "head",
    )

    def __init__(self, phases: Iterable[float]) -> None:
        self.envelope = 0.0
        self.amplitude = 0.0
        self.amplitude_velocity = 0.0
        self.glow_fast = 0.0
        self.glow_spring = 0.0
        self.glow_spring_velocity = 0.0
        self.glow_slow = 0.0
        self.glow = 0.0
        self.phases = list(phases)
        self.history = [0.0] * (HISTORY * 5)
        self.head = 0

    def tick(self, voice: _Voice, live: float, speed: float, tuning: DotScopeTuning, h: float) -> None:
        def follow(value: float, target: float, rise: float, fall: float) -> float:
            time = rise if target > value else fall
            return value + (target - value) * (1.0 - math.exp(-h / time))

        self.envelope = follow(self.envelope, voice.level, 0.022, tuning.release)
        w, z = TAU * tuning.response, 0.52
        self.amplitude_velocity += (
            -w * w * (self.amplitude - self.envelope) - 2.0 * z * w * self.amplitude_velocity
        ) * h
        self.amplitude += self.amplitude_velocity * h
        self.glow_fast = follow(self.glow_fast, voice.level, 0.045, 0.13)
        gw, gz = TAU * 3.6, 0.5
        self.glow_spring_velocity += (
            -gw * gw * (self.glow_spring - self.glow_fast) - 2.0 * gz * gw * self.glow_spring_velocity
        ) * h
        self.glow_spring += self.glow_spring_velocity * h
        self.glow_slow = follow(self.glow_slow, voice.level, 0.15, 0.7)
        swell = 0.8 * max(self.glow_spring - 0.25, 0.0) + 0.04 * max(voice.kick, -0.5)
        self.glow = min(max(swell, 0.0) + 0.42 * self.glow_slow + 0.2 * voice.energy, 1.15) * live
        go = 0.6 + 1.1 * min(self.envelope * 1.6, 1.0)
        for i, speed_hz in enumerate(SPEEDS):
            self.phases[i] = (self.phases[i] + h * TAU * speed_hz * go * speed) % TAU
        emphasis = 0.35 + 0.65 * min(voice.band / (voice.band + 0.06), 2.0)
        offset = self.head * 5
        amplitude = max(self.amplitude, 0.0) * live
        self.history[offset] = amplitude
        for c, base in enumerate(BASE):
            self.history[offset + 1 + c] = amplitude * base * emphasis
        self.head = (self.head + 1) % HISTORY

    def past(self, delay: float, channel: int) -> float:
        d = min(delay / STEP, float(HISTORY - 2))
        i = int(math.floor(d))
        k = d - i
        a = (self.head + 2 * HISTORY - 1 - i) % HISTORY
        b = (a + HISTORY - 1) % HISTORY
        return self.history[a * 5 + channel] * (1.0 - k) + self.history[b * 5 + channel] * k


class _Working:
    """Flow's bands or Pulse's rings, as light along the plate."""

    __slots__ = ("kind", "offset", "spacing", "time", "period", "speed")

    def __init__(
        self,
        kind: str,
        *,
        offset: float = 0.0,
        spacing: float = 0.0,
        time: float = 0.0,
        period: float = 0.0,
        speed: float = 0.0,
    ) -> None:
        self.kind = kind
        self.offset = offset
        self.spacing = spacing
        self.time = time
        self.period = period
        self.speed = speed

    def light(self, x: float, half_width: float) -> float:
        if self.kind == "flow":
            spacing = self.spacing
            d = (x - self.offset + spacing / 2.0) % spacing - spacing / 2.0
            return _bump(d, 7.0)
        d = abs(x)
        light = 0.0
        age = self.time % self.period
        while age * self.speed < half_width + 12.0 and age <= self.time + 1e-4:
            radius = age * self.speed
            fade = _smoothstep(0.0, RING_BIRTH, age) * (1.0 - 0.6 * _smoothstep(0.3 * half_width, half_width, radius))
            light += _bump(d - radius, 6.0) * fade
            age += self.period
        return min(light, 1.0)


class _Scan:
    __slots__ = ("helix", "decay", "tail", "grid", "kind", "data")

    def __init__(self, helix: float, decay: float, tail: float, grid: float, kind: str, **data: float) -> None:
        self.helix = helix
        self.decay = decay
        self.tail = tail
        self.grid = grid
        self.kind = kind
        self.data = data

    def at(self, x: float) -> tuple[float, float, float]:
        d = self.data
        if self.kind == "enter":
            reach = d["reach"]
            ax = abs(x)
            drawn = d["unfold"] * (1.0 - _smoothstep(max(reach - 14.0, 0.0), max(reach, 0.001), ax))
            amplitude = drawn * (1.0 - _smoothstep(max(reach - 22.0, 0.0), max(reach - 3.0, 0.001), ax))
            beam = d["head"] * _bump(ax - reach, 6.0)
            swell = 1.8 * d["unfold"] * (d["head"] / 2.8) * _bump(ax - max(reach - 14.0, 0.0), 14.0)
            return amplitude, amplitude + beam, swell
        if self.kind == "process":
            iron, front, head = d["iron"], d["front"], d["head"]
            return iron, iron + head * _bump(x - front, 5.0), 0.0
        if self.kind == "work":
            working: _Working = d["working"]  # type: ignore[assignment]
            light = working.light(x, d["half_width"])
            return 1.0, 1.0 + d["head"] * light, d["swell"] * light
        # clear
        ax = abs(x)
        front = d["front"]
        keep = d["field"] * _smoothstep(front - 12.0, front - 2.0, ax)
        working = d["working"]  # type: ignore[assignment]
        light = working.light(x, d["half_width"])
        return (
            keep,
            keep * (1.0 + d["glow"] * light)
            + d["head"] * _bump(ax - front, 6.0)
            + d["beam"] * _bump(x - d["beam_at"], 5.0),
            keep * d["swell"] * light,
        )


class DotScope:
    """The Dot Scope simulation (port of Hex's ``dot_scope::Scope``)."""

    def __init__(self, tuning: DotScopeTuning | None = None):
        self.tuning = tuning or DotScopeTuning()
        self.stage = RECORDING
        self.elapsed = 0.0
        self.speed_at_done = 0.0
        self.done_from = 0.0
        self.flow_offset = 0.0
        self.flow_turn = 0.0
        self.auto = AutoLevel()
        self.level = 0.0
        self.voices = [_Voice(), _Voice()]
        self.traces = [_Trace((0.1, 1.7, 3.3, 4.6)), _Trace((2.4, 0.6, 5.1, 1.9))]
        self.live = 0.0
        self.carrier = 0.0
        self.time = 0.0
        self.steps = 0
        self.pending = 0.0
        self.reduce_motion = False
        self.columns = self.tuning.columns
        self.rows = self.tuning.rows
        self.shift = 0.0
        self.head = [[0.0] * (self.columns * self.rows) for _ in range(2)]
        self.tail = [[0.0] * (self.columns * self.rows) for _ in range(2)]
        self.dots = [[0.0, 0.0] for _ in range(self.columns * self.rows)]
        samples = (self.columns - 1) * SAMPLES_PER_COLUMN + 1
        self.ys = [[0.0] * samples for _ in range(2)]
        self.brightness = [[0.0] * samples for _ in range(2)]
        self.grid = 0.0
        self.width = _Spring(START_WIDTH)
        self.opacity = _Spring(0.0)
        self.scale = _Spring(HIDDEN_SCALE)
        self.softness = _Spring(HIDDEN_SOFTNESS)
        self.cool = _Spring(0.0)
        self.fail = _Spring(0.0)
        self.crisp_start = False

    def copy(self) -> "DotScope":
        return replace(self)

    def restart(self, reduce_motion: bool = False) -> None:
        auto = self.auto.copy()
        crisp = self.crisp_start
        self.__init__(self.tuning)
        self.auto = auto
        self.crisp_start = crisp
        if reduce_motion:
            self.scale.jump(1.0)
            self.softness.jump(0.0)
            self.width.jump(self.tuning.width)

    def pose(self) -> DotPose:
        t = self.tuning
        return DotPose(
            width=max(self.width.x, t.height),
            height=t.height,
            opacity=_clamp(self.opacity.x, 0.0, 1.0),
            scale=max(self.scale.x, 0.01),
            softness=_clamp(self.softness.x, 0.0, HIDDEN_SOFTNESS),
            cool=_clamp(self.cool.x, 0.0, 1.0),
            fail=_clamp(self.fail.x, 0.0, 1.0),
            glow=(self.traces[0].glow + self.traces[1].glow) / 2.0 * t.glow,
            grid=self.grid,
            live=self.live,
            reveal=max((self.scale.x - HIDDEN_SCALE) / (1.0 - HIDDEN_SCALE), 0.0),
            level=_clamp(self.voices[0].level, 0.0, 1.0),
            clock=0.0 if self.reduce_motion else self.elapsed,
            done=1.0 if self.stage == DONE else 0.0,
            shift=self.shift,
        )

    def advance(
        self, dt: float, *, stage: str, loudness: float = -60.0, visible: bool = True, reduce_motion: bool = False
    ) -> None:
        """Advance by ``dt`` seconds in fixed 120 Hz steps."""
        if stage != self.stage:
            if stage == DONE:
                self.arm_done()
            if stage == PROCESSING:
                self.flow_offset = -self.width.x / 2.0 - 4.0
            self.stage = stage
            self.elapsed = 0.0
        self.reduce_motion = reduce_motion
        self.pending += _clamp(dt, 0.0, 0.25)
        while self.pending >= STEP:
            self.pending -= STEP
            self._step(loudness, visible)

    def _step(self, loudness: float, visible: bool) -> None:
        h = STEP
        t = self.tuning
        recording = self.stage == RECORDING and visible
        if recording:
            if t.auto_level:
                self.level = self.auto.step(loudness, h, t.auto_release, t.noise_floor)
            else:
                self.level = fixed_level(loudness)
            level = _clamp(self.level * t.gain, 0.0, 1.0)
        else:
            self.level = 0.0
            level = 0.0
        self.voices[0].step(level, h)
        self.voices[1].step(level * 0.85, h)
        live_target = 1.0 if recording else 0.0
        self.live += (live_target - self.live) * (1.0 - math.exp(-h / 0.55))
        speed = 0.0 if self.reduce_motion else t.braid_speed
        for trace, voice in zip(self.traces, self.voices):
            trace.tick(voice, self.live, speed, t, h)
        energy = max(self.voices[0].energy, self.voices[1].energy)
        working = self.stage in (PROCESSING, DONE)
        flowing = working and t.processing == "flow"
        self.flow_turn += ((1.0 if flowing else 0.0) - self.flow_turn) * (1.0 - math.exp(-h / 0.25))
        if working:
            self.flow_offset += self._flow_speed() * h
        rest = CARRIER_REST + 0.22 * energy
        turn = rest + (self._flow_turn_hz() - rest) * self.flow_turn
        self.carrier = (self.carrier + h * TAU * turn * speed) % TAU

        if self.stage == RECORDING:
            width = t.width
        elif self.stage in (PROCESSING, DONE):
            width = t.processing_width
        else:
            width = self.width.target
        cool = 1.0 if self.stage in (PROCESSING, DONE) else 0.0
        fail = 1.0 if self.stage == FAILED else 0.0
        shown = 1.0 if visible else 0.0
        fade = _Spec(t.transition, 0.0)
        bouncy = _Spec(t.transition, t.bounce)
        if self.reduce_motion:
            self.width.jump(width)
            self.scale.jump(1.0)
            self.softness.jump(0.0)
            self.opacity.step_to(shown, _REDUCED_FADE, h)
            self.cool.step_to(cool, _REDUCED_FADE, h)
            self.fail.step_to(fail, _REDUCED_FADE, h)
        else:
            lands = self.crisp_start and visible and self.stage == RECORDING
            arrive, settle = (_LAND, _LAND) if lands else (fade, bouncy)
            self.width.step_to(width, bouncy, h)
            self.opacity.step_to(shown, arrive, h)
            self.scale.step_to(1.0 if visible else HIDDEN_SCALE, settle, h)
            self.softness.step_to(0.0 if visible else HIDDEN_SOFTNESS, arrive, h)
            self.cool.step_to(cool, fade, h)
            self.fail.step_to(fail, fade, h)

        self.elapsed += h
        self.time += h
        self.steps += 1
        if self.steps % BEAM_EVERY == 0:
            self._beam(BEAM_EVERY * h)

    def _work_period(self) -> float:
        return 2.0 * max(self.tuning.shimmer_pass, 0.05)

    def _flow_spacing(self) -> float:
        return FLOW_SPACING * self.tuning.processing_width

    def _flow_speed(self) -> float:
        return self._flow_spacing() / self._work_period()

    def _flow_turn_hz(self) -> float:
        return self._flow_speed() * self.tuning.helix_cycles / max(self.width.x, 1.0)

    def _pulse_speed(self) -> float:
        return (self.tuning.processing_width / 2.0 + 12.0) / (1.4 * self._work_period())

    def _working(self, time: float) -> _Working:
        if self.tuning.processing == "pulse":
            return _Working("pulse", time=time, period=self._work_period(), speed=self._pulse_speed())
        return _Working("flow", offset=self.flow_offset, spacing=self._flow_spacing())

    def _arm_done(self) -> None:
        self.speed_at_done = 1.5 * self._pulse_speed()
        self.done_from = self.elapsed if self.stage == PROCESSING else 0.0

    def _process_head(self, elapsed: float) -> float:
        pass_s = max(self.tuning.shimmer_pass, 0.05)
        return (
            (2.2 + abs(math.sin(math.pi * (elapsed / pass_s + 0.5))))
            * _smoothstep(0.0, 0.14, elapsed)
            * self.tuning.shimmer
        )

    def _process_front(self, elapsed: float, width: float) -> float:
        pass_s = max(self.tuning.shimmer_pass, 0.05)
        position = 0.5 - 0.5 * math.cos(math.pi * (elapsed / pass_s + 0.5))
        return -width / 2.0 + PASS_INSET + (width - 2.0 * PASS_INSET) * position

    def _scan(self, width: float) -> _Scan:
        e = self.elapsed

        def still(helix: float = 1.0) -> _Scan:
            return _Scan(helix, 1.0, 1.0, 1.0, "enter", reach=1e4, head=0.0, unfold=1.0)

        if self.stage == FAILED:
            return still(1.0)
        if self.reduce_motion:
            return still(1.0)
        if self.stage == RECORDING:
            if self.crisp_start:
                return still(1.0)
            return _Scan(
                1.0,
                1.0,
                1.0,
                min(e / 0.3, 1.0),
                "enter",
                reach=(width / 2.0 + 12.0) * _pass_position(e / ENTER),
                head=2.8 * (1.0 - _smoothstep(0.08, ENTER, e)),
                unfold=_smoothstep(0.0, 0.1, e),
            )
        if self.stage == DONE:
            target = width / 2.0 + 8.0
            front = _hermite(0.0, self.speed_at_done, target, e / WIPE)
            sweep = self.tuning.processing == "sweep"
            beam = (
                self._process_head(self.done_from + e) * (1.0 - _smoothstep(0.0, BEAM_FADE, e))
                if sweep and self.done_from > 0.0
                else 0.0
            )
            return _Scan(
                0.0 if sweep else WORK_HELIX,
                1.0 - 0.6 * _smoothstep(0.0, 0.12, e),
                1.0 - _smoothstep(0.0, 0.15, e),
                1.0 - _smoothstep(0.2, 0.4, e),
                "clear",
                front=front,
                head=2.8 * _smoothstep(0.0, 0.04, e) * (1.0 - _smoothstep(0.22, 0.32, e)),
                beam=beam,
                beam_at=self._process_front(self.done_from + e, width),
                field=0.0 if sweep else 1.0,
                working=self._working(self.done_from + e),
                glow=0.0 if sweep else 2.5 * self.tuning.shimmer * (1.0 - _smoothstep(0.0, 0.18, e)),
                swell=0.9,
                half_width=width / 2.0,
            )
        if self.tuning.processing != "sweep":
            enter = _smoothstep(0.0, 0.35, e)
            return _Scan(
                1.0 + (WORK_HELIX - 1.0) * enter,
                1.0,
                1.0,
                1.0,
                "work",
                working=self._working(e),
                head=2.5 * _smoothstep(0.05, 0.3, e) * self.tuning.shimmer,
                swell=0.9 * enter,
                half_width=width / 2.0,
            )
        iron = 1.0 - _smoothstep(0.0, 0.28, e)
        head = self._process_head(e)
        return _Scan(iron, 1.0, 1.0, 1.0, "process", iron=iron, front=self._process_front(e, width), head=head)

    def _beam(self, hb: float) -> None:
        columns, rows = self.columns, self.rows
        sub = SAMPLES_PER_COLUMN
        samples = (columns - 1) * sub + 1
        pitch = self.tuning.spacing
        width = max(self.width.x, self.tuning.height)
        scan = self._scan(width)
        self.grid = scan.grid
        mid = (rows - 1) / 2.0
        half = mid - 0.55
        breath = 0.5 if self.reduce_motion else 0.5 + 0.5 * math.sin(self.time * TAU / BREATH_PERIOD)
        rest = (0.55 + 0.35 * breath) * (0.4 + 0.6 * self.live) * scan.helix
        half_width = width / 2.0
        half_cycles = self.tuning.helix_cycles

        for k in range(2):
            trace = self.traces[k]
            sign = 1.0 if k == 0 else -1.0
            ys = self.ys[k]
            brightness = self.brightness[k]
            history_speed = self.tuning.history_speed
            for s in range(samples):
                x = (s / sub - (columns - 1) / 2.0) * pitch + self.shift
                if abs(x) > half_width:
                    ys[s] = mid
                    brightness[s] = 0.0
                    continue
                amplitude, bright, swell = scan.at(x)
                own = abs(x)
                xn = (x + half_width) / width
                ends = min(
                    _smoothstep(-half_width + 3.0, -half_width + 17.0, x),
                    _smoothstep(-half_width + 3.0, -half_width + 17.0, -x),
                )
                reach = 1.0 - 0.8 * _smoothstep(14.0, half_width, own) if half_width > 14.0 else 1.0
                delay = own / history_speed
                a = trace.past(delay, 0)
                spread = 0.0
                for c, (spatial, phase) in enumerate(zip(SPATIAL, trace.phases)):
                    spread += trace.past(delay, 1 + c) * math.sin(TAU * spatial * xn - phase)
                helix = (rest + swell + half * 0.55 * a * reach) * math.sin(TAU * half_cycles * xn - self.carrier)
                y = half * math.tanh((helix + half * 0.7 * spread * reach) / half) * ends * amplitude
                ys[s] = mid - sign * y
                spatial = (0.3 + 0.7 * min(a * 1.8, 1.0)) * (0.45 + 0.55 * ends)
                brightness[s] = spatial * amplitude + 0.36 * max(bright - amplitude, 0.0)
            for s in range(samples):
                prev_y = ys[s - 1] if s > 0 else ys[0]
                next_y = ys[s + 1] if s + 1 < samples else ys[samples - 1]
                slope = (next_y - prev_y) * sub / 2.0
                brightness[s] *= 1.0 - 0.55 + 0.55 / math.sqrt(1.0 + 0.22 * slope * slope)

        head_keep = math.exp(-hb / (PHOSPHOR_HEAD * scan.decay))
        tail_keep = math.exp(-hb / (max(self.tuning.phosphor, 0.01) * scan.decay))
        dx = 1.0 / sub
        dots_len = columns * rows
        for i in range(columns):
            s0 = max(i - 3, 0) * sub
            s1 = min((i + 3) * sub, samples - 1)
            for j in range(rows):
                n = j * columns + i
                if n >= dots_len:
                    continue
                now = 0.0
                total = 0.0
                lit0 = lit1 = 0.0
                for k in range(2):
                    ys = self.ys[k]
                    best = 1e30
                    nearest = i * sub
                    for s in range(s0, s1):
                        ay = ys[s]
                        dy = ys[s + 1] - ay
                        px = i - s * dx
                        py = j - ay
                        denom = dx * dx + dy * dy
                        t = _clamp((px * dx + py * dy) / denom, 0.0, 1.0) if denom > 1e-12 else 0.0
                        ex = px - t * dx
                        ey = py - t * dy
                        d2 = ex * ex + ey * ey
                        if d2 < best:
                            best = d2
                            nearest = s
                    bright_s = self.brightness[k][nearest]
                    on_beam = math.exp(-best / 0.25)
                    instant = min((on_beam + 0.5 * math.exp(-math.sqrt(best) / 0.8)) * bright_s, 1.2)
                    core = on_beam * bright_s
                    head_val = max(self.head[k][n] * head_keep, core)
                    self.head[k][n] = head_val
                    tail_val = max(self.tail[k][n] * tail_keep, core)
                    self.tail[k][n] = tail_val
                    light = max(instant, head_val, 0.55 * scan.tail * tail_val)
                    if k == 0:
                        lit0 = light
                    else:
                        lit1 = light
                    now += instant
                    total += light
                power = 1.0 - (1.0 - min(lit0, 1.0)) * (1.0 - min(lit1, 1.0))
                self.dots[n][0] = _clamp(power, 0.0, 1.0)
                self.dots[n][1] = min(now / max(total, 1e-4), 1.0)


def _mix3(a: tuple[float, float, float], b: tuple[float, float, float], t: float) -> tuple[float, float, float]:
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def _saturate(color: tuple[float, float, float], amount: float) -> tuple[float, float, float]:
    luma = 0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2]
    return tuple(_clamp(luma + (c - luma) * amount, 0.0, 1.0) for c in color)  # type: ignore[return-value]


def dot_palette(pose: DotPose, *, dark: bool = True, saturation: float = 1.0) -> DotPalette:
    """Warm pearl while recording, cooling to agent blue while processing, coral on failure."""
    if dark:
        you, you_core = (0.86, 0.83, 0.77), (0.98, 0.96, 0.92)
        agent, agent_core = (0.70, 0.78, 0.90), (0.92, 0.95, 1.0)
        coral, coral_core = (1.0, 0.38, 0.31), (1.0, 0.66, 0.6)
    else:
        you, you_core = (0.62, 0.53, 0.40), (0.47, 0.38, 0.26)
        agent, agent_core = (0.40, 0.47, 0.58), (0.24, 0.31, 0.43)
        coral, coral_core = (0.9, 0.27, 0.21), (0.7, 0.18, 0.13)
    base = _mix3(_mix3(you, agent, pose.cool), coral, pose.fail)
    core = _mix3(_mix3(you_core, agent_core, pose.cool), coral_core, pose.fail)
    if dark:
        plate = (17.0 / 255.0, 17.0 / 255.0, 20.0 / 255.0, 0.94)
        rim = (1.0, 1.0, 1.0, 0.11)
        shadow = (0.0, 0.0, 0.0, 0.5)
    else:
        plate = (252.0 / 255.0, 251.0 / 255.0, 249.0 / 255.0, 0.96)
        rim = (0.0, 0.0, 0.0, 0.09)
        shadow = (20.0 / 255.0, 24.0 / 255.0, 40.0 / 255.0, 0.2)
    return DotPalette(
        base=_saturate(base, saturation),
        core=_saturate(core, saturation),
        plate=plate,
        rim=rim,
        shadow=shadow,
    )


def demo_level(time: float) -> float:
    """HUD Lab's synthetic voice: phrases of syllables about 4.5 a second."""
    phrase_len = 2.4
    spoken = 1.7
    phrase = math.floor(time / phrase_len)
    t = time - phrase * phrase_len
    if t > spoken:
        return 0.04
    shape = math.sin(math.pi * t / spoken) ** 0.4
    rate = TAU * (4.3 + 0.6 * math.sin(phrase * 1.7))
    syllable = 0.5 + 0.5 * math.sin(rate * t + phrase)
    stress = 0.75 + 0.25 * math.sin(TAU * 1.1 * t + 2.0 * phrase)
    return _clamp(0.08 + 0.82 * shape * (syllable**1.6) * stress, 0.0, 1.0)


def demo_loudness(time: float) -> float:
    return -58.0 + 28.0 * demo_level(time)


# ---------------------------------------------------------------------------
# Rust backend (ctypes)
# ---------------------------------------------------------------------------

_NATIVE_LIB = None
_NATIVE_TRIED = False
_STAGE_IDS = {RECORDING: 0, PROCESSING: 1, DONE: 2, FAILED: 3}
_PROCESSING_IDS = {"sweep": 0, "flow": 1, "pulse": 2}


def _load_native():
    """Load the optional native ``dot_scope.dll`` built from Hex's Rust sim."""
    global _NATIVE_LIB, _NATIVE_TRIED
    if _NATIVE_TRIED:
        return _NATIVE_LIB
    _NATIVE_TRIED = True
    try:
        import ctypes
        import sys
        from pathlib import Path

        if sys.platform != "win32":
            return None
        dll = Path(__file__).with_name("dot_scope.dll")
        if not dll.exists():
            return None
        lib = ctypes.CDLL(str(dll))
        lib.freefall_scope_new.restype = ctypes.c_void_p
        lib.freefall_scope_new.argtypes = []
        lib.freefall_scope_free.restype = None
        lib.freefall_scope_free.argtypes = [ctypes.c_void_p]
        lib.freefall_scope_columns.restype = ctypes.c_int
        lib.freefall_scope_columns.argtypes = [ctypes.c_void_p]
        lib.freefall_scope_rows.restype = ctypes.c_int
        lib.freefall_scope_rows.argtypes = [ctypes.c_void_p]
        lib.freefall_scope_restart.restype = None
        lib.freefall_scope_restart.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.freefall_scope_set_processing.restype = None
        lib.freefall_scope_set_processing.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.freefall_scope_set_tuning.restype = None
        lib.freefall_scope_set_tuning.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
        ]
        lib.freefall_scope_advance.restype = None
        lib.freefall_scope_advance.argtypes = [
            ctypes.c_void_p,
            ctypes.c_float,
            ctypes.c_int,
            ctypes.c_float,
            ctypes.c_int,
            ctypes.c_int,
        ]
        lib.freefall_scope_dots.restype = ctypes.c_int
        lib.freefall_scope_dots.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float)]
        lib.freefall_scope_pose.restype = ctypes.c_int
        lib.freefall_scope_pose.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float)]
        _NATIVE_LIB = lib
    except Exception:
        _NATIVE_LIB = None
    return _NATIVE_LIB


class NativeDotScope:
    """Thin ctypes wrapper around Hex's Rust ``dot_scope::Scope``."""

    def __init__(self, tuning: DotScopeTuning | None = None):
        import ctypes

        self._lib = _load_native()
        if self._lib is None:
            raise RuntimeError("native dot scope unavailable")
        self.tuning = tuning or DotScopeTuning()
        self._handle = self._lib.freefall_scope_new()
        self._dots_buf = (ctypes.c_float * (1024 * 2))()
        self._pose_buf = (ctypes.c_float * 15)()
        self._apply_tuning()
        self._processing = self.tuning.processing
        self._lib.freefall_scope_set_processing(self._handle, _PROCESSING_IDS.get(self._processing, 1))
        self.columns = int(self._lib.freefall_scope_columns(self._handle))
        self.rows = int(self._lib.freefall_scope_rows(self._handle))

    def _apply_tuning(self) -> None:
        t = self.tuning
        self._lib.freefall_scope_set_tuning(
            self._handle,
            int(t.columns),
            int(t.rows),
            float(t.spacing),
            float(t.width),
            float(t.processing_width),
            float(t.height),
            float(t.braid_speed),
            float(t.helix_cycles),
            float(t.gain),
            float(t.response),
            float(t.release),
            float(t.history_speed),
            float(t.phosphor),
            float(t.glow),
            float(t.saturation),
            float(t.shimmer_pass),
            float(t.shimmer),
        )
        self.columns = int(self._lib.freefall_scope_columns(self._handle))
        self.rows = int(self._lib.freefall_scope_rows(self._handle))

    def set_tuning(self, tuning: DotScopeTuning) -> None:
        self.tuning = tuning
        self._apply_tuning()
        if tuning.processing != self._processing:
            self._processing = tuning.processing
            self._lib.freefall_scope_set_processing(self._handle, _PROCESSING_IDS.get(tuning.processing, 1))

    def restart(self, reduce_motion: bool = False) -> None:
        self._lib.freefall_scope_restart(self._handle, 1 if reduce_motion else 0)

    def advance(
        self, dt: float, *, stage: str, loudness: float = -60.0, visible: bool = True, reduce_motion: bool = False
    ) -> None:
        self._lib.freefall_scope_advance(
            self._handle,
            float(dt),
            _STAGE_IDS.get(stage, 0),
            float(loudness),
            1 if visible else 0,
            1 if reduce_motion else 0,
        )

    def dots(self) -> list[tuple[float, float]]:
        n = self._lib.freefall_scope_dots(self._handle, self._dots_buf)
        buf = self._dots_buf
        return [(buf[i * 2], buf[i * 2 + 1]) for i in range(n)]

    def pose(self) -> DotPose:
        self._lib.freefall_scope_pose(self._handle, self._pose_buf)
        b = self._pose_buf
        return DotPose(
            width=b[0],
            height=b[1],
            opacity=b[2],
            scale=b[3],
            softness=b[4],
            cool=b[5],
            fail=b[6],
            glow=b[7],
            grid=b[8],
            live=b[9],
            reveal=b[10],
            level=b[11],
            clock=b[12],
            done=b[13],
            shift=b[14],
        )

    def __del__(self):
        try:
            handle = getattr(self, "_handle", None)
            if handle and getattr(self, "_lib", None) is not None:
                self._lib.freefall_scope_free(handle)
                self._handle = None
        except Exception:
            pass


def create_dot_scope(tuning: DotScopeTuning | None = None) -> DotScope | NativeDotScope:
    """Return the fast Rust-backed scope when available, else the Python port."""
    if _load_native() is not None:
        try:
            return NativeDotScope(tuning)
        except Exception:
            pass
    return DotScope(tuning)


def dot_specs(
    scope: DotScope,
    *,
    dark: bool = True,
    saturation: float = 1.0,
) -> list[tuple[float, float, float, float, tuple[float, float, float], float]]:
    """Return the Hex shader's dot field in plate-local pt units.

    Each entry is ``(dx_pt, dy_pt, radius_pt, alpha, color_rgb, power)`` for
    one dot that survives the plate mask.  ``alpha`` already includes the
    unlit floor, power curve and mask; the renderer draws the halo from
    ``power`` and the dot's radius/colour.
    """
    pose = scope.pose()
    pal = dot_palette(pose, dark=dark, saturation=saturation)
    columns, rows = scope.columns, scope.rows
    pitch = scope.tuning.spacing
    half_w = pose.width / 2.0
    half_h = pose.height / 2.0
    radius_box = half_h
    cx_off = (columns - 1) / 2.0
    cy_off = (rows - 1) / 2.0
    unlit = 0.085 if dark else 0.07
    full = 0.96 if dark else 1.0
    curve = 0.9 if dark else 0.75
    presence = 0.5 + 0.5 * max(pose.live, pose.cool)
    specs: list[tuple[float, float, float, float, tuple[float, float, float], float]] = []
    dots_attr = scope.dots
    dots = dots_attr() if callable(dots_attr) else dots_attr
    for j in range(rows):
        for i in range(columns):
            power, fresh = dots[j * columns + i]
            x = (i - cx_off) * pitch + pose.shift
            y = (j - cy_off) * pitch
            # rounded_box signed distance at this dot's centre (pt)
            qx = abs(x) - half_w + radius_box
            qy = abs(y) - half_h + radius_box
            outside = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - radius_box
            cap = -outside
            mask = _smoothstep(1.4, 4.6, cap)
            if mask <= 0.001:
                continue
            power = max(power, 1e-5)
            row = abs(y) / half_h
            floor = unlit * (1.0 - 0.7 * _smoothstep(0.35, 0.95, row)) * presence * pose.grid
            alpha = floor + (full - floor) * (power ** (curve * _lerp(1.4, 1.0, fresh)))
            r = (
                (0.25 + 0.17 * (power**0.6))
                * _lerp(1.0, _lerp(0.82, 1.0, fresh), _smoothstep(0.03, 0.2, power))
                * pitch
            )
            core = _clamp(power * power * 1.1, 0.0, 0.9) * _lerp(0.3, 1.0, fresh)
            color = _mix3(pal.base, pal.core, core)
            specs.append((x, y, r, alpha * mask, color, power))
    return specs
