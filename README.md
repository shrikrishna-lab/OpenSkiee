# OpenSkiee

![License: MIT](https://img.shields.io/badge/license-MIT-blue)
![Windows 11/10](https://img.shields.io/badge/Windows-11%2F10-blue)

**OpenSkiee — a Windows-first, Hindi-first voice desktop agent.**

Talk to your computer in English, Hindi, or Hinglish, and watch it work. Built for Windows with a floating voice pill, a full desktop app, and instant Hindi/Hinglish commands that run locally with no model call.

## How it works

OpenSkiee has two surfaces:

- **The Pill** — a floating voice bar that appears where you are working. Press the hotkey, speak, and the pill shows your live transcript, the current step, and a Stop button. It never steals focus from the app you are using.
- **The App** — a full desktop window with Home, History, Commands, and Settings. Closing it keeps OpenSkiee running in the background; the pill and hotkey keep working.

Before it clicks, OpenSkiee highlights the target on screen. Touching your mouse or keyboard pauses it — you always have control. Press **Esc twice** to stop everything.

## Features

- **Hindi + Hinglish instant commands** — "neeche scroll karo", "Chrome kholo", "likho hello", "wapas jao" and more run in about a millisecond, locally, with no API key. Ambiguous phrases fall back to the model instead of guessing.
- **Any model** — OpenAI, Anthropic, Google Gemini, OpenRouter, or local models (Ollama, LM Studio, any OpenAI-compatible server).
- **Voice + text** — speak or type; partial transcripts are checked while you talk.
- **Safety first** — dry-run by default, confirmation before sending, deleting, paying, or entering credentials. Risky Hindi/Hinglish phrases ("bhej do", "delete kar do") trigger the same confirmation gate.
- **Background mode** — works inside another app while your pointer stays put.
- **History** — every session logged with transcript, steps, result, and duration.
- **MCP server** — other agents can watch the screen and send commands through the same safety gate.

## Install

Windows 10/11 (x64).

> OpenSkiee is in early development. A signed installer (`OpenSkiee-0.2.0-x64.msi`) is being prepared; until then, run from source.

From source (Python 3.11+):

```powershell
git clone https://github.com/shrikrishna-lab/OpenSkiee
cd OpenSkiee
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\pythonw.exe -m freefall.cli app
```

First launch runs onboarding: microphone test, hotkey setup (default **Ctrl + Alt + Space**), model/API key, and a pill demo. API keys are stored with Windows DPAPI and never shown in the UI.

No key yet? Pick the **Demo** provider in onboarding — a scripted model that needs no key and no network.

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

Anything that is not an instant command goes to your chosen planner model, through the same safety gate.

## Safety

- Dry-run is the default. Live actions ask first.
- Sending, deleting, payments, and credentials always need confirmation.
- Esc twice stops everything. Grabbing the mouse or keyboard pauses the agent.
- Your keys stay on your machine (Windows DPAPI). Screen frames and transcripts go only to the model provider you choose.

## Roadmap

- Signed Windows installer (MSI)
- Sarvam speech-to-text for Hindi/Gujarati/mixed speech
- Spoken replies (TTS) and voice confirmations
- More Indian language packs (Urdu, Tamil, Bangla)
- Animated cloud mascot in the pill

## Contributing

Issues and pull requests are welcome. Please keep changes focused, add tests, and never weaken the safety gate.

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
