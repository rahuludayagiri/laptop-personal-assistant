# Nova - Laptop Personal Assistant

Local-first, tool-using AI assistant with a web interface and voice control.
Command -> Understand -> Plan -> Route -> Execute -> Transfer -> Confirm -> Report.

## Setup (Windows)
1. Install Python 3.12+ and [Ollama](https://ollama.com).
2. `ollama pull qwen3:4b`
3. Double-click `run.bat` (first run creates a venv, installs packages and Chromium for Playwright).
4. The browser opens at http://127.0.0.1:8000. Linux/macOS: `./run.sh`.

Without Ollama the assistant still works in **rule mode** (regex planner) for all built-in tools.

## Voice
Click the mic (or turn on *Hands-free* and say "Nova, open notepad"). Uses the browser's Web Speech API,
so use **Chrome or Edge**; allow microphone access. Languages: English (India/US/UK), Telugu, Hindi.
Replies can be spoken back (toggle "Speak replies").

## Example commands
- open notepad / open youtube.com / search for python tutorials
- create file notes.txt with buy milk | list files in documents | summarize file report.pdf
- remind me to stretch in 20 minutes | add task finish report | show my tasks
- what is 25*4+10 | show system status | take a screenshot
- delete file notes.txt  (asks for confirmation)
- Use ChatGPT to create a poster, take the research prompt from the result, open Gemini, enable research mode, paste the prompt and start the research

## ChatGPT / Gemini automation
First time, a Chromium window opens: **log in manually once**; the session is stored in `data/browser_profile`.
Website layouts change, so selectors live only in `app/browser.py` - update them there if a site changes.
Respect each service's terms and usage limits.

## Structure
- `app/planner.py` - Qwen3 JSON planner + rule-based fallback
- `app/orchestrator.py` - step execution, `{{prev}}` data transfer, confirmation gates, error reporting
- `app/tools.py` - deterministic tools (files, apps, reminders, tasks, docs, calc, system)
- `app/browser.py` - Playwright agent for ChatGPT/Gemini
- `app/memory.py` - SQLite history, tasks, reminders, preferences
- `app/server.py` + `app/static/` - FastAPI API and web UI

Add a tool: decorate a function with `@tool("name", "description", "args")` in `tools.py`; the planner discovers it automatically.
Safety: file access is limited to your home folder; delete/organize require confirmation.
