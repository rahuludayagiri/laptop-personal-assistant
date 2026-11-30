"""Deterministic tool layer (tool-first execution). Every tool returns text."""
import ast, operator, os, platform, re, shutil, subprocess, time, webbrowser, urllib.parse
import datetime as dt
from pathlib import Path
from . import memory, llm
from .config import WORKSPACE

REGISTRY = {}


def tool(name, desc, args="", sensitive=False):
    def deco(fn):
        REGISTRY[name] = {"fn": fn, "desc": desc, "args": args, "sensitive": sensitive}
        return fn
    return deco


# ---------- path safety ----------
HOME = Path.home().resolve()
ALIASES = {"desktop": HOME / "Desktop", "documents": HOME / "Documents",
           "downloads": HOME / "Downloads", "home": HOME, "workspace": WORKSPACE}


def resolve(p):
    p = (p or "").strip().strip("\"'")
    if not p:
        return WORKSPACE
    parts = p.replace("\\", "/").split("/", 1)
    if parts[0].lower() in ALIASES:
        q = ALIASES[parts[0].lower()] / (parts[1] if len(parts) > 1 else "")
    else:
        q = Path(p).expanduser()
        if not q.is_absolute():
            q = WORKSPACE / q
    q = q.resolve()
    if not q.is_relative_to(HOME):
        raise PermissionError("Paths outside your home folder are blocked for safety.")
    return q


def read_text(path: Path, limit=20000):
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    elif ext == ".docx":
        import docx
        text = "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    else:
        text = path.read_text(encoding="utf-8", errors="ignore")
    return text[:limit]


# ---------- files ----------
@tool("file.list", "List files in a folder", "path")
def file_list(path=""):
    d = resolve(path)
    items = sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))[:60]
    if not items:
        return f"{d} is empty."
    return f"{d}\n" + "\n".join(("[folder] " if i.is_dir() else "[file]   ") + i.name for i in items)


@tool("file.read", "Read a text/pdf/docx file", "path")
def file_read(path):
    return read_text(resolve(path), 4000)


@tool("file.create", "Create or overwrite a file with content", "path, content")
def file_create(path, content=""):
    p = resolve(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content or "", encoding="utf-8")
    return f"Created {p}"


@tool("file.search", "Search files by name under a folder", "name, path")
def file_search(name, path=""):
    root, hits = resolve(path) if path else HOME, []
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if not d.startswith(".") and d not in ("node_modules", "AppData", "__pycache__")]
        for f in fn:
            if name.lower() in f.lower():
                hits.append(str(Path(dp) / f))
        if len(hits) >= 15:
            break
    return "\n".join(hits) if hits else f"No files matching '{name}'."


@tool("file.open", "Open a file with its default app", "path")
def file_open(path):
    p = resolve(path)
    if not p.exists():
        raise FileNotFoundError(f"{p} does not exist")
    if platform.system() == "Windows": os.startfile(str(p))
    elif platform.system() == "Darwin": subprocess.Popen(["open", str(p)])
    else: subprocess.Popen(["xdg-open", str(p)])
    return f"Opened {p.name}"


@tool("file.delete", "Delete a file or folder", "path", sensitive=True)
def file_delete(path):
    p = resolve(path)
    if p in (HOME, WORKSPACE) or p.parent == HOME and p.is_dir() and p.name in ("Desktop", "Documents", "Downloads"):
        raise PermissionError("Refusing to delete a protected folder.")
    shutil.rmtree(p) if p.is_dir() else p.unlink()
    return f"Deleted {p}"


@tool("file.organize", "Sort files in a folder into sub-folders by type", "path", sensitive=True)
def file_organize(path="downloads"):
    d, groups, moved = resolve(path), {
        "Images": {".jpg", ".jpeg", ".png", ".gif", ".webp"}, "Documents": {".pdf", ".docx", ".txt", ".pptx", ".xlsx", ".csv"},
        "Videos": {".mp4", ".mkv", ".mov"}, "Audio": {".mp3", ".wav"}, "Archives": {".zip", ".rar", ".7z"},
        "Code": {".py", ".js", ".html", ".css", ".java", ".cpp"}}, 0
    for f in list(d.iterdir()):
        if f.is_file():
            for g, exts in groups.items():
                if f.suffix.lower() in exts:
                    (d / g).mkdir(exist_ok=True)
                    shutil.move(str(f), str(d / g / f.name)); moved += 1; break
    return f"Organized {moved} files in {d}"


@tool("doc.summarize", "Summarize a local document", "path")
def doc_summarize(path):
    text = read_text(resolve(path), 6000)
    if not text.strip():
        return "The document has no readable text."
    if llm.available():
        return llm.chat("Summarize this document in 5 short bullet points:\n\n" + text)
    sents = re.split(r"(?<=[.!?])\s+", text.strip())
    return "(Local model offline - extract)\n" + " ".join(sents[:6])


# ---------- utilities ----------
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.FloorDiv: operator.floordiv}


def _ev(n):
    if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)): return n.value
    if isinstance(n, ast.BinOp): return _OPS[type(n.op)](_ev(n.left), _ev(n.right))
    if isinstance(n, ast.UnaryOp): return _OPS[type(n.op)](_ev(n.operand))
    raise ValueError("Unsupported expression")


@tool("calc.eval", "Evaluate a math expression", "expression")
def calc_eval(expression):
    expr = expression.replace("^", "**").replace("x", "*").replace("×", "*").replace("÷", "/")
    v = _ev(ast.parse(expr.strip(), mode="eval").body)
    return f"{expression.strip()} = {round(v, 10) if isinstance(v, float) else v}"


@tool("system.time", "Current date and time")
def system_time():
    return dt.datetime.now().strftime("It is %A, %d %B %Y, %I:%M %p")


@tool("system.info", "Battery, CPU, memory and disk status")
def system_info():
    import psutil
    b, out = psutil.sensors_battery(), []
    out.append(f"CPU {psutil.cpu_percent(interval=0.4)}%")
    out.append(f"RAM {psutil.virtual_memory().percent}%")
    out.append(f"Disk {psutil.disk_usage(str(HOME.anchor or '/')).percent}% used")
    if b: out.append(f"Battery {int(b.percent)}%" + (" (charging)" if b.power_plugged else ""))
    return " | ".join(out)


@tool("system.screenshot", "Take a screenshot into the workspace")
def system_screenshot():
    from PIL import ImageGrab
    p = WORKSPACE / f"screenshot_{int(time.time())}.png"
    ImageGrab.grab().save(p)
    return f"Screenshot saved to {p}"


APPS_WIN = {"notepad": "notepad", "calculator": "calc", "calc": "calc", "paint": "mspaint", "chrome": "chrome",
            "edge": "msedge", "firefox": "firefox", "vscode": "code", "vs code": "code", "visual studio code": "code",
            "explorer": "explorer", "file explorer": "explorer", "cmd": "cmd", "terminal": "wt", "word": "winword",
            "excel": "excel", "powerpoint": "powerpnt", "settings": "ms-settings:", "task manager": "taskmgr",
            "spotify": "spotify", "whatsapp": "whatsapp:", "camera": "microsoft.windows.camera:"}


@tool("app.open", "Launch a desktop application by name", "name")
def app_open(name):
    key = name.lower().strip()
    if not re.fullmatch(r"[\w\-. ]+", key):
        raise ValueError("Invalid application name")
    s = platform.system()
    if s == "Windows":
        subprocess.Popen(["cmd", "/c", "start", "", APPS_WIN.get(key, key)])
    elif s == "Darwin":
        subprocess.Popen(["open", "-a", name.strip()])
    else:
        cmd = {"calculator": "gnome-calculator", "notepad": "gedit", "vscode": "code"}.get(key, key)
        if not shutil.which(cmd): raise FileNotFoundError(f"Application '{name}' was not found")
        subprocess.Popen([cmd])
    return f"Opening {name}"


@tool("web.open", "Open a URL in the default browser", "url")
def web_open(url):
    url = url.strip()
    if not re.match(r"https?://", url): url = "https://" + url
    webbrowser.open(url)
    return f"Opened {url}"


@tool("web.search", "Search Google in the default browser", "query")
def web_search(query):
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote_plus(query))
    return f"Searching the web for '{query}'"


# ---------- reminders / tasks / memory ----------
def parse_when(when):
    import dateparser
    d = dateparser.parse(when, settings={"PREFER_DATES_FROM": "future"})
    if not d: raise ValueError(f"I couldn't understand the time '{when}'. Try 'in 10 minutes' or 'at 6 pm'.")
    return d


@tool("reminder.add", "Set a reminder", "text, when (e.g. 'in 10 minutes', 'at 6pm tomorrow')")
def reminder_add(text, when="in 10 minutes"):
    d = parse_when(when)
    memory.add_reminder(text, d.timestamp())
    return f"Reminder set for {d.strftime('%a %d %b, %I:%M %p')}: {text}"


@tool("reminder.list", "List upcoming reminders")
def reminder_list():
    r = memory.reminders()
    return "\n".join(f"{dt.datetime.fromtimestamp(x['due']).strftime('%d %b %I:%M %p')} - {x['text']}" for x in r) or "No upcoming reminders."


@tool("task.add", "Add a to-do task", "text")
def task_add(text):
    return f"Task #{memory.add_task(text)} added: {text}"


@tool("task.list", "List to-do tasks")
def task_list():
    t = memory.tasks()
    return "\n".join(f"#{x['id']} [{'x' if x['done'] else ' '}] {x['text']}" for x in t) or "No tasks yet."


@tool("task.done", "Mark a task as completed", "id")
def task_done(id):
    memory.set_task_done(int(re.sub(r"\D", "", str(id)))); return f"Task {id} marked done."


@tool("memory.remember", "Remember a user preference or fact", "key, value")
def memory_remember(key, value):
    memory.set_pref(key, value); return f"I'll remember: {key} = {value}"


@tool("memory.recall", "Recall everything remembered about the user")
def memory_recall():
    p = memory.all_prefs()
    return "\n".join(f"{k}: {v}" for k, v in p.items()) or "I don't have any saved preferences yet."


# ---------- AI ----------
@tool("ai.local", "Ask the local Qwen3 model (chat, writing, simple reasoning)", "prompt")
def ai_local(prompt):
    if not llm.available():
        return "The local model is offline. Start Ollama and run: ollama pull qwen3:4b"
    return llm.chat(prompt, system="You are a concise, friendly laptop personal assistant.")


@tool("ai.ask", "Send a prompt to an external AI website (chatgpt or gemini) and return the reply",
      "service (chatgpt|gemini), prompt, research (true|false, gemini only)")
def ai_ask(service, prompt, research=False):
    from . import browser
    research = str(research).lower() in ("true", "1", "yes")
    s = service.lower()
    if "gemini" in s: return browser.ask_gemini(prompt, research)
    if "chat" in s or "gpt" in s: return browser.ask_chatgpt(prompt)
    raise ValueError(f"Unknown AI service '{service}'. Use chatgpt or gemini.")
