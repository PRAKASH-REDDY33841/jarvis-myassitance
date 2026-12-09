# J.A.R.V.I.S. — Offline-First Windows AI Voice Assistant

A hands-free, offline-first Windows desktop AI assistant built with **Python**, **PySide6**, **Faster-Whisper + Vosk + Google Speech (`en-IN`/`te-IN`)**, **Windows SAPI5 TTS**, and **Windows UI Automation**.

## Key Features

- **Hands-Free Wake Word & Voice Barge-In:** Listens continuously for *"Hey Jarvis"*, supports follow-up windows without repeating the wake word, and stops talking immediately when interrupted (*"Stop"* or voice barge-in).
- **Resilient Confirmation Recognition:** Uses a constrained offline **Vosk** confirmation grammar (`yes`, `yeah`, `ok`, `cancel`, `stop`) alongside hybrid speech recognition for reliable yes/cancel confirmations.
- **Windows App Control:** Launches and closes installed Start Menu, Registry, and Microsoft Store (UWP) apps by voice; keeps apps open until you explicitly tell JARVIS to close them.
- **Chrome Profiles, Incognito & Voice Scrolling:** Launches Chrome profiles by name or email, opens Incognito tabs, searches Google or YouTube, and scrolls pages quickly via voice (*"scroll"*, *"go down"*, *"go up"*, *"scroll to top"*).
- **Safety-Gated WhatsApp Automation:** Opens WhatsApp Desktop, finds contacts, sends messages, places voice/video calls, and cuts active calls via **UI Automation**—requiring confirmation before sending or dialing.
- **Notepad & MS Paint Automation:** Opens Notepad and dictates text, or launches MS Paint (`mspaint.exe`), sketches vector drawings on the canvas (*"open paint and draw a house"*), and dismisses the *"Don't save"* dialog when closing.
- **System Utilities & Power Controls:** Reports time, date, battery, CPU, RAM, and disk usage; controls Windows volume (`pycaw`); locks workstation; and runs confirmation-gated shutdown/restart.
- **English + Telugu/Tenglish & Personalized Replies:** Understands mixed Telugu/Tenglish commands, addresses you by name, and responds gently when thanked.
- **Local AI + Offline Fallback:** Connects to **Ollama** when running locally, with a deterministic offline developer Q&A and summarization fallback.

## Project Structure

```text
jarvis-myassistance/
├── main.py                  # Application entrypoint
├── ai/                      # Ollama client & offline fallback AI
├── commands/                # App, browser, WhatsApp, and system handlers
├── config/                  # Local config (settings.example.json tracked)
├── core/                    # State machine, router, safety guard, conversation
├── docs/                    # GitHub Pages showcase & download site
├── scripts/                 # Model downloader & Windows PyInstaller builder
├── tests/                   # Pytest unit & integration test suites
├── ui/                      # PySide6 dark Arc Reactor desktop UI
├── utils/                   # Path config, Win32/UIA GUI helpers, Paint artist
└── voice/                   # Audio AGC, wake-word, STT worker, SAPI5 TTS
```

## Quick Start (From Source)

1. **Create and activate a virtual environment (Python 3.9+ on Windows 10/11):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
2. **Download offline Vosk speech models:**
   ```powershell
   python scripts\download_vosk_model.py
   ```
3. **Configure optional personal settings:**
   ```powershell
   Copy-Item config\settings.example.json config\settings.json
   ```
4. **Run JARVIS:**
   ```powershell
   python main.py
   ```

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v tests/
```

## Build Standalone Windows `.exe`

```powershell
pip install pyinstaller
python scripts\build_windows.py
```

Outputs a portable Windows bundle at `dist\JARVIS\JARVIS.exe` and `dist\JARVIS-Windows-x64.zip`.

## GitHub Actions Deployment

- **CI (`.github/workflows/ci.yml`):** Runs `pytest` on Windows for every push and pull request.
- **GitHub Pages (`.github/workflows/pages.yml`):** Deploys `docs/` as the public showcase & download page.
- **Windows Release (`.github/workflows/release.yml`):** Builds `JARVIS-Windows-x64.zip` with PyInstaller and attaches it to a GitHub Release whenever a `v*` tag (e.g., `v1.0.0`) is pushed or dispatched manually.
