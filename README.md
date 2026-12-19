<div align="center">
  <img src="src/freefall/winapp/assets/opskiee.png" width="112" alt="OpenSkiee" />

  # OpenSkiee

  **Your computer, on voice. Windows-first. Hindi-first.**

  Talk to your PC in English, Hindi, or Hinglish — and watch it work.

  [![License: MIT](https://img.shields.io/badge/license-MIT-3da639?style=flat-square)](LICENSE)
  [![Windows 10/11](https://img.shields.io/badge/Windows-10%2F11-0078D4?style=flat-square&logo=windows11&logoColor=white)](#install)
  [![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#install)
  [![Hindi + Hinglish](https://img.shields.io/badge/voice-Hindi%20%2B%20Hinglish-FF9933?style=flat-square)](#instant-commands)
  [![Status: early development](https://img.shields.io/badge/status-early%20development-8A8A8A?style=flat-square)](#project-status)

  [Install](#install) · [Instant commands](#instant-commands) · [How it works](#how-it-works) · [Safety](#safety--privacy) · [Models](#bring-your-own-model)
</div>

---

OpenSkiee is a desktop agent that **sees your screen, hears your voice, and acts on your computer**. It keeps you in control: it shows where it is about to click, pauses the moment you touch the mouse or keyboard, and asks before doing anything risky.

Built for Windows from the ground up, with a floating voice pill, a full desktop app, and Hindi + Hinglish commands that run **locally in about a millisecond** — no model call, no API key.

<p align="center">
  <img src="assets/openskiee/home.png" alt="OpenSkiee Home: ready when you are, with quick commands, recent activity and the command bar" width="820">
</p>

## Highlights

| | |
|---|---|
| **Hindi + Hinglish, natively** | "neeche scroll karo", "Chrome kholo", "likho hello", "wapas jao" — instant commands in Devanagari and Roman script. |
| **Pill + App** | A floating voice bar that stays out of your way, plus a full window with Home, History, Commands, and Settings. |
| **Any model** | OpenAI, Anthropic, Google Gemini, OpenRouter, or local models through Ollama, LM Studio, or any OpenAI-compatible server. |
| **Voice or text** | Speak naturally and partial transcripts are checked as you talk; or type a request instead. |
| **Safety gate** | Dry-run by default. Confirmation before sending, deleting, paying, or entering credentials — in English, Hindi, or Hinglish. |
| **Background mode** | Works inside another app while your pointer stays put. |
| **History** | Every session is saved with transcript, steps, result, and duration. |
| **MCP server** | Other agents can watch the screen and send commands through the same safety gate. |

## A session, end to end

```text
┌──────────────────────────────────────────────────────────────────┐
│  ●  listening…                                                   │
│  "neeche scroll karo"                                            │
│  instant · no model call · safety gate passed                    │
└──────────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────────┐
│  ●  thinking…                                                    │
│  "Open the Downloads folder and find the latest invoice"         │
│  planning → highlighting the target → acting → done              │
└──────────────────────────────────────────────────────────────────┘
```

1. **Press** `Ctrl + Alt + Space` and speak.
2. **Watch** the pill show your live transcript and the current step.
3. **Stay in control** — touching the mouse or keyboard pauses OpenSkiee. Press **Esc twice** to stop everything.

The floating Dot Scope HUD pill, in its states:

<p align="center">
  <img src="assets/openskiee/pill-listening.png" alt="Listening: live transcript in the pill" height="78">
  <img src="assets/openskiee/pill-thinking.png" alt="Thinking: checking the action for safety" height="78">
  <img src="assets/openskiee/pill-working.png" alt="Working: showing the current step" height="78">
  <br>
  <img src="assets/openskiee/pill-done.png" alt="Done: result summary in the pill" height="78">
  <img src="assets/openskiee/pill-paused.png" alt="Paused: you have control, with a resume button" height="78">
  <img src="assets/openskiee/pill-error.png" alt="Error: plain message in the pill" height="78">
  <img src="assets/openskiee/pill-idle.png" alt="Idle: ready for the next command" height="78">
</p>

## Screenshots

| Home | History |
|---|---|
| ![Home](assets/openskiee/home.png) | ![History](assets/openskiee/history.png) |
| **Instant commands** | **Insights** |
| ![Instant commands](assets/openskiee/commands.png) | ![Insights](assets/openskiee/insights.png) |
| **Settings — General** | **Settings — Voice** |
| ![Settings General](assets/openskiee/settings-general.png) | ![Settings Voice](assets/openskiee/settings-voice.png) |
| **Settings — Models** | **Settings — Safety** |
| ![Settings Models](assets/openskiee/settings-models.png) | ![Settings Safety](assets/openskiee/settings-safety.png) |
| **Settings — About** | **Onboarding** |
| ![Settings About](assets/openskiee/settings-about.png) | ![Onboarding](assets/openskiee/onboarding.png) |

## Install

**Windows 10/11 (x64)** · Python 3.11+ · run from source

> OpenSkiee is in early development. A signed installer (`OpenSkiee-0.2.0-x64.msi`) is being prepared; until then, run from source.

```powershell
git clone https://github.com/shrikrishna-lab/OpenSkiee
cd OpenSkiee
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\pythonw.exe -m freefall.cli app
```

On first launch, onboarding walks you through:

- a microphone check,
- your hotkey (default **Ctrl + Alt + Space**),
- model and API key setup, and
- a first run of the voice pill.

API keys are stored with **Windows DPAPI** and are never shown in the UI.

**No key yet?** Choose the **Demo** provider in onboarding — a scripted model that needs no key and no network.

## Instant commands

These run locally with no model call, in English, Hindi (Devanagari), and Hinglish (Roman):

| Action | English | Hinglish / Hindi |
|---|---|---|
| Scroll | "scroll down" | "neeche scroll karo", "नीचे स्क्रॉल करो" |
| Open app | "open Chrome" | "Chrome kholo", "क्रोम खोलो" |
| Type | "type hello" | "likho hello", "लिखो hello" |
| Click | "click", "double click" | "click karo", "डबल क्लिक" |
| Tabs | "next tab", "close tab" | "agla tab", "tab band karo" |
| Undo | "undo" | "wapas karo", "पूर्ववत करो" |

Anything that is not an instant command goes to your chosen planner model — through the same safety gate. If an instant phrase is ambiguous, OpenSkiee falls back to the model instead of guessing.

## How it works

```mermaid
flowchart LR
    V["Voice / text"] --> D{"Instant command?"}
    D -- yes --> G["Safety gate"]
    D -- no --> P["Planner model"]
    P --> G
    S["Screen frames"] --> P
    G --> E["Executor<br/>mouse + keyboard"]
    E --> M["Your computer"]
    M -. "fresh frames" .-> S
```

OpenSkiee has two surfaces:

- **The Pill** — a floating voice bar that appears where you are working. It shows your live transcript, the current step, and a Stop button, and never steals focus from the app you are using.
- **The App** — a full desktop window with **Home**, **History**, **Commands**, and **Settings**. Closing the window keeps OpenSkiee running in the background; the pill and hotkey keep working.

Before it clicks, OpenSkiee highlights the target on screen. Grabbing the mouse or keyboard pauses the agent immediately, and **Esc twice** stops everything.

## Safety & privacy

- **Dry-run by default.** Live actions ask first.
- **Risky actions always confirm.** Sending, deleting, payments, and credentials require confirmation — including risky Hindi/Hinglish phrases like "bhej do" and "delete kar do".
- **You can always interrupt.** Move the mouse or press a key to pause; press **Esc twice** to stop everything.
- **Your keys stay on your machine.** Stored with Windows DPAPI, never displayed in the UI.
- **You choose where data goes.** Screen frames and transcripts are sent only to the model provider you select. Instant commands run locally with no model call.

More in [SECURITY.md](SECURITY.md).

## Bring your own model

OpenSkiee is model-agnostic. Pick a provider during onboarding or in Settings:

- **Cloud** — OpenAI, Anthropic, Google Gemini, OpenRouter
- **Local** — Ollama, LM Studio, or any OpenAI-compatible server
- **None** — Demo mode, a scripted provider that needs no key and no network

## Project status

OpenSkiee is in active, early development. The brain, Windows desktop app, voice pill, safety gate, and instant command engine are working; packaging and polish are in progress.

**Roadmap**

- [ ] Signed Windows installer (MSI)
- [ ] Sarvam speech-to-text for Hindi, Gujarati, and mixed speech
- [ ] Spoken replies (TTS) and voice confirmations
- [ ] More Indian language packs (Urdu, Tamil, Bangla)
- [ ] Animated cloud mascot in the pill

## Contributing

Found a bug or have an idea? Open an issue with clear reproduction steps or a short proposal. Keep changes focused, add tests, and never weaken the safety gate. See [CONTRIBUTING.md](CONTRIBUTING.md) for the development workflow and CI checks.

## Credits

OpenSkiee stands on the shoulders of **[Freefall](https://github.com/walidboulanouar/freefall)** by Walid Boulanouar and its contributors — the open-source voice + screen agent that showed what this category can feel like. Thank you for building in the open.

We took Freefall's core (planner, safety gate, instant-command engine, MCP server) under its MIT licence and modified it into OpenSkiee:

- **Windows-first desktop app** — full app window (Home, History, Commands, Settings) plus a Skydive-style floating voice pill, replacing the macOS menu-bar experience
- **Hindi + Hinglish instant commands** — local, no-model commands in Devanagari and Roman script
- **Animated cloud mascot** — the OpenSkiee identity across pill, app, tray, and installer
- **Windows packaging** — DPAPI key storage, autostart, single-instance, MSI installer work

Original copyright notices are preserved in [LICENSE](LICENSE), and upstream contributions continue separately — OpenSkiee's Hindi/Hinglish work was first proposed upstream as [freefall#1004](https://github.com/walidboulanouar/freefall/issues/1004).

## Licence

MIT — see [LICENSE](LICENSE).
