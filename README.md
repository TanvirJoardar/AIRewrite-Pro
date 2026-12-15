# AI Rewrite

Select text in any Windows app, press a hotkey, and it's replaced by the AI result in about a second.

| Hotkey | Mode |
|---|---|
| Alt+R | Fix grammar |
| Alt+B | Translate to Bangla |
| Alt+E | Translate to English |
| Alt+T | Translate to the language set in Settings > General |
| Alt+P | Make professional |

All hotkeys and modes are editable; you can add your own in **Settings > Modes & Hotkeys**.
Press **Alt+C** to choose a mode from a popup, or configure **After selecting text** (mouse selection) or **Auto Detect** (mouse and keyboard selection) in **Settings > General**. The popup follows your saved modes and can show each mode's hotkey.

## Run / build
- **Try it:** double-click `run_dev.bat` (needs Python 3.12 from python.org). The console shows startup progress and stays open while the app runs in the system tray; minimize it, and close the app from its tray menu when finished.
- **Build the installer:** install [Inno Setup 6 or 7](https://jrsoftware.org/isinfo.php), then double-click `build.bat`. On success, the installer is created at `installer\Output\AIRewrite-Setup.exe`. Or push a `v1.0.1` tag to GitHub and download the installer from Actions.

## Rebrand
`airewrite/branding.py` (name, company, links, version) and `installer/AIRewrite.iss` (first 5 lines). Replace `assets/icon.*` with your logo.

## Why you won't need to keep updating it
- No AI SDKs: plain HTTPS, three wire formats (Gemini, Anthropic, OpenAI-compatible = OpenAI, Groq, Cerebras, OpenRouter, Mistral, DeepSeek, xAI, Together, Ollama, LM Studio, custom).
- No hard-coded model names: models are fetched live; "Test connection" auto-picks a fast one.
- If a model rejects a parameter (temperature, max_tokens, thinking...), the app retries with a safer set and remembers it.

## Selling it
1. Buy a code-signing certificate and sign the exe/installer (otherwise Windows SmartScreen/antivirus warn on hotkey+paste apps).
2. Add licensing (e.g. Lemon Squeezy / Paddle / Gumroad license keys) - a check at startup in `main.py`.
3. Set `AppId` GUID in the .iss to your own (`[guid]::NewGuid()` in PowerShell).

## Windows test checklist (first run on a real PC)
Notepad, Chrome text box, Word, VS Code, Windows Terminal; Alt menus don't flash; clipboard restored; reboot -> tray icon appears; Task Manager > Startup shows it. Apps running **as administrator** ignore hotkey pastes unless AI Rewrite is also elevated.

Tests: `python -m pytest` (logic + headless UI). Logs: `%APPDATA%\AIRewrite\logs` (never contain your text or keys).
