"""Extra tools: AI image generation (ChatGPT/Gemini), Word files, File Explorer reveal."""
import base64, platform, re, subprocess, time
from .tools import tool, resolve, WORKSPACE
from . import browser


@tool("file.reveal", "Show a file or folder in Windows File Explorer", "path")
def file_reveal(path=""):
    path = re.sub(r"^(?:Created|Image saved to)\s+", "", str(path).strip())
    p = resolve(path)
    if not p.exists():
        raise FileNotFoundError(f"{p} does not exist")
    if platform.system() == "Windows":
        subprocess.Popen(["explorer", f"/select,{p}"] if p.is_file() else ["explorer", str(p)])
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", "-R", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p if p.is_dir() else p.parent)])
    return f"Showing {p.name} in File Explorer"


@tool("file.create_docx", "Create a Microsoft Word (.docx) document with text", "path, content")
def file_create_docx(path, content=""):
    import docx
    p = resolve(path)
    if p.suffix.lower() != ".docx":
        p = p.with_suffix(".docx")
    p.parent.mkdir(parents=True, exist_ok=True)
    d = docx.Document()
    for line in (content or "").split("\n"):
        d.add_paragraph(line)
    d.save(str(p))
    return f"Created {p}"


def _big_imgs(page):
    """List large image URLs; retries because ChatGPT navigates to /c/<id> after sending."""
    for _ in range(6):
        try:
            return page.evaluate("() => [...document.images].filter(i => i.naturalWidth >= 300 && "
                                 "i.naturalHeight >= 300 && i.src).map(i => i.src)")
        except Exception:
            page.wait_for_timeout(1500)
    return []


def _generate(service, prompt, dest, timeout=240):
    gem = "gemini" in service.lower()
    page = browser._page(*(("gemini.google.com", "https://gemini.google.com/app") if gem
                           else ("chatgpt.com", "https://chatgpt.com/")))
    sels = (["div.ql-editor[contenteditable='true']", "rich-textarea div[contenteditable='true']",
             "div[contenteditable='true']"] if gem else ["#prompt-textarea", "div[contenteditable='true']", "textarea"])
    box = browser._first(page, sels)
    if not box:
        browser._need_login(page, "Gemini" if gem else "ChatGPT")
    try:
        page.wait_for_load_state("domcontentloaded", timeout=10000)
    except Exception:
        pass
    before = set(_big_imgs(page))
    box.click(); page.keyboard.insert_text(f"Generate an image: {prompt}"); page.wait_for_timeout(400)
    page.keyboard.press("Enter")
    end, src = time.time() + timeout, None
    while time.time() < end and not src:
        page.wait_for_timeout(2000)
        if [s for s in _big_imgs(page) if s not in before]:
            for _ in range(45):  # wait for generation to finish (progressive previews)
                page.wait_for_timeout(2000)
                try:
                    if not page.locator("[data-testid='stop-button'], button[aria-label*='Stop']").first.is_visible():
                        break
                except Exception:
                    break
            found = [s for s in _big_imgs(page) if s not in before]
            src = found[-1] if found else None
    if not src:
        raise RuntimeError("No image appeared. The account may not allow image generation right now, "
                           "or you need to log in. Check the browser window.")
    data = None
    try:
        if src.startswith("data:"):
            data = base64.b64decode(src.split(",", 1)[1])
        else:
            r = page.context.request.get(src)
            data = r.body() if r.ok else None
    except Exception:
        data = None
    if data is None:
        data = page.locator("img[src='%s']" % src.replace("'", "\\'")).first.screenshot()
    ext = ".png" if data[:4] == b"\x89PNG" else ".webp" if data[8:12] == b"WEBP" else ".jpg"
    dest = dest.with_suffix(ext)
    dest.write_bytes(data)
    return dest


@tool("image.generate", "Generate an image using the ChatGPT or Gemini website and save it to the computer",
      "prompt, service (chatgpt|gemini), folder (optional: desktop|downloads|documents)")
def image_generate(prompt, service="chatgpt", filename="", folder=""):
    name = re.sub(r"[^\w\-]+", "_", filename or prompt)[:30] + f"_{int(time.time())}"
    base = resolve(folder) if folder else WORKSPACE
    return f"Image saved to {_generate(service, prompt, base / name)}"


# ---------- PowerPoint maker (content from ChatGPT or local Qwen3, file built locally) ----------
import json


def _outline(topic, n, source):
    ask = (f"Create content for a PowerPoint presentation about: {topic}. Use exactly {n} content slides. "
           'Reply ONLY with JSON like {"title":"...","subtitle":"...","slides":[{"title":"...","bullets":["...","..."]}]}. '
           "Each slide has 3 to 4 short bullets (max 12 words each). No markdown, no extra text.")
    if "chat" in source.lower() or "gpt" in source.lower():
        raw = browser.ask_chatgpt(ask, timeout=240)
    else:
        from . import llm
        if not llm.available():
            raise RuntimeError("The local model is offline. Start Ollama, or say 'using ChatGPT'.")
        raw = llm.chat(ask, json_mode=True)
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:
        data = {}
    slides = [x for x in data.get("slides", []) if isinstance(x, dict) and x.get("title")]
    if not slides:  # fallback: build slides from plain text lines
        lines = [l.strip(" -*#\t") for l in raw.splitlines() if l.strip()]
        slides = [{"title": l[:60], "bullets": []} for l in lines[:n]] or [{"title": topic, "bullets": []}]
    return {"title": data.get("title") or topic.title(), "subtitle": data.get("subtitle", ""), "slides": slides}


def _build_pptx(data, dest):
    from pptx import Presentation
    from pptx.util import Inches, Pt
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    NAVY, TEAL, INK, PAPER = RGBColor(0x10, 0x14, 0x26), RGBColor(0x4F, 0xD1, 0xC5), RGBColor(0x1B, 0x22, 0x3A), RGBColor(0xF6, 0xF8, 0xFC)
    prs = Presentation(); prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    blank = prs.slide_layouts[6]

    def text(slide, x, y, w, h, t, size, color, bold=False):
        tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h)); tf = tb.text_frame; tf.word_wrap = True
        r = tf.paragraphs[0].add_run(); r.text = t; r.font.size = Pt(size); r.font.bold = bold; r.font.color.rgb = color
        return tf

    s = prs.slides.add_slide(blank); s.background.fill.solid(); s.background.fill.fore_color.rgb = NAVY
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.9), Inches(2.6), Inches(0.12), Inches(1.9)); bar.fill.solid(); bar.fill.fore_color.rgb = TEAL; bar.line.fill.background()
    text(s, 1.3, 2.4, 11, 1.6, data["title"], 44, RGBColor(255, 255, 255), True)
    text(s, 1.3, 4.0, 11, 1, data.get("subtitle", ""), 22, TEAL)
    for i, sl in enumerate(data["slides"], 1):
        s = prs.slides.add_slide(blank); s.background.fill.solid(); s.background.fill.fore_color.rgb = PAPER
        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, Inches(0.35), prs.slide_height); bar.fill.solid(); bar.fill.fore_color.rgb = TEAL; bar.line.fill.background()
        text(s, 0.9, 0.5, 11.5, 1.2, sl["title"], 34, INK, True)
        tf = text(s, 0.9, 1.9, 11.5, 4.8, "", 22, INK); first = True
        for b in sl.get("bullets", [])[:6]:
            para = tf.paragraphs[0] if first else tf.add_paragraph(); first = False
            r = para.add_run(); r.text = "\u2022  " + str(b); r.font.size = Pt(24); r.font.color.rgb = INK; para.space_after = Pt(14)
        text(s, 12.2, 6.9, 1, 0.4, str(i), 12, RGBColor(0x8F, 0x99, 0xB8))
    dest.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(dest))
    return dest


@tool("ppt.create", "Create a PowerPoint (.pptx) presentation on a topic. Content written by ChatGPT or the local model; file saved on the computer",
      "topic, source (chatgpt|local), slides (number, default 6), folder (optional: desktop|documents|downloads)")
def ppt_create(topic, source="local", slides=6, folder=""):
    n = max(3, min(int(slides or 6), 12))
    data = _outline(topic, n, source)
    name = re.sub(r"[^\w\-]+", "_", topic)[:35] + f"_{int(time.time())}.pptx"
    base = resolve(folder) if folder else WORKSPACE
    return f"Created {_build_pptx(data, base / name)}"


@tool("youtube.play", "Search YouTube and play the first matching song or video in the default browser", "query")
def youtube_play(query):
    import urllib.parse, webbrowser, requests
    q = urllib.parse.quote_plus(query)
    vid = None
    try:
        html = requests.get(f"https://www.youtube.com/results?search_query={q}", timeout=10,
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
                                     "Accept-Language": "en-US,en;q=0.9"}, cookies={"CONSENT": "YES+1"}).text
        ids = re.findall(r'"videoRenderer":\{"videoId":"([\w-]{11})"', html) or re.findall(r'"videoId":"([\w-]{11})"', html)
        vid = ids[0] if ids else None
    except Exception:
        vid = None
    if vid:
        webbrowser.open(f"https://www.youtube.com/watch?v={vid}&autoplay=1")
        return f"Playing '{query}' on YouTube"
    webbrowser.open(f"https://www.youtube.com/results?search_query={q}")
    return f"I couldn't pick a video automatically, so I opened YouTube results for '{query}'."


@tool("youtube.search", "Search YouTube and show the list of results in the default browser", "query")
def youtube_search(query):
    import urllib.parse, webbrowser
    webbrowser.open("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query))
    return f"Showing YouTube results for '{query}'"


_WA_BOX = ["footer div[contenteditable='true']", "div[contenteditable='true'][data-tab='10']",
           "div[role='textbox'][aria-label*='Type a message']", "#main div[contenteditable='true']"]
_WA_SEARCH = ["div[contenteditable='true'][data-tab='3']", "div[role='textbox'][aria-label*='Search']",
              "[aria-label*='Search input textbox']", "#side div[contenteditable='true']"]
_WA_LOGGED_IN = _WA_BOX + _WA_SEARCH + ["#side", "#pane-side"]


def _any_visible(page, selectors):
    for sel in selectors:
        try:
            if page.locator(sel).first.is_visible():
                return sel
        except Exception:
            pass
    return None


@tool("whatsapp.send", "Send a WhatsApp message through WhatsApp Web. Asks the user to confirm first",
      "contact (saved contact name or phone number with country code), message", sensitive=True)
def whatsapp_send(contact, message):
    import urllib.parse
    from . import memory
    contact, message = str(contact).strip(), str(message).strip()
    if not message:
        raise ValueError("The message is empty.")
    num = re.sub(r"\D", "", contact) if re.fullmatch(r"[+\d\s\-()]{7,}", contact) else None
    if not num:
        saved = memory.get_pref("contact " + contact.lower())
        num = re.sub(r"\D", "", saved) if saved else None
    ctx = browser._context()
    page = next((p for p in ctx.pages if "web.whatsapp.com" in p.url), None) or ctx.new_page()
    page.bring_to_front()
    if num:
        page.goto(f"https://web.whatsapp.com/send?phone={num}&text={urllib.parse.quote(message)}", wait_until="domcontentloaded")
    elif "web.whatsapp.com" not in page.url:
        page.goto("https://web.whatsapp.com/", wait_until="domcontentloaded")
    # wait until WhatsApp Web shows the chat list (logged in) - or detect the QR login screen
    end, qr_seen = time.time() + 120, 0
    while time.time() < end and not _any_visible(page, _WA_LOGGED_IN):
        page.wait_for_timeout(1500)
        try:
            if page.locator("canvas").first.is_visible():
                qr_seen += 1
        except Exception:
            pass
        if qr_seen >= 6:
            raise RuntimeError("WhatsApp Web is asking for a QR code. In Nova's browser window, scan it with your phone "
                               "(WhatsApp > Settings > Linked devices > Link a device). Your normal browser login is NOT shared "
                               "with Nova's window. After scanning, repeat the command.")
    if not _any_visible(page, _WA_LOGGED_IN):
        raise RuntimeError("WhatsApp Web did not finish loading in Nova's window (page: %s). Check the window, wait for "
                           "your chats to appear, then repeat." % page.title())
    if not num:
        sel = _any_visible(page, _WA_SEARCH)
        if not sel:
            raise RuntimeError("WhatsApp Web loaded, but I couldn't find its search box. Its layout may have changed - "
                               "use a phone number instead: 'save contact %s as +91...'." % contact)
        page.locator(sel).first.click(); page.keyboard.insert_text(contact); page.wait_for_timeout(2000)
        page.keyboard.press("Enter"); page.wait_for_timeout(1500)
        if not _any_visible(page, _WA_BOX):
            try:
                page.locator("#pane-side [role='listitem'], #pane-side [role='row']").first.click(timeout=3000)
            except Exception:
                pass
    end = time.time() + 30
    box = None
    while time.time() < end and not box:
        box = _any_visible(page, _WA_BOX)
        page.wait_for_timeout(700)
    if not box:
        raise RuntimeError(f"I couldn't open a chat with '{contact}'. Use the exact name saved in WhatsApp, or save the "
                           f"number with: save contact {contact} as +91XXXXXXXXXX")
    if not num:
        page.locator(box).first.click(); page.keyboard.insert_text(message); page.wait_for_timeout(400)
    page.locator(box).first.click()
    page.keyboard.press("Enter")
    page.wait_for_timeout(2500)
    return f"WhatsApp message sent to {contact}: {message}"


@tool("history.clear", "Delete the saved command history (tasks, reminders and saved contacts are kept)", sensitive=True)
def history_clear():
    from . import memory
    n = len(memory.rows("SELECT id FROM history"))
    memory._q("DELETE FROM history", (), True)
    return f"Deleted {n} history entries."


# ---------- rules that run BEFORE the LLM planner (deterministic = reliable) ----------
IMG = re.compile(r"\b(image|picture|photo|wallpaper|illustration|poster|artwork)\b", re.I)


def priority_plan(command):
    s, l = command.strip(), command.lower()
    if re.search(r"\bplay\b", l) and ("youtube" in l or re.search(r"\b(song|music|video|track)\b", l)):
        m = re.search(r"\bplay\s+(?:me\s+)?(?:a\s+|the\s+|some\s+)?(?:song|music|video|track)?\s*(?:called|named|titled)?\s*(.+?)(?:\s+(?:on|in|from|at)\s+youtube)?\s*$", s, re.I)
        q = (m[1] if m else s).strip(" .,")
        if q and not q.lower().startswith("youtube"):
            if re.search(r"\bsong\b", l) and "song" not in q.lower(): q += " song"
            return {"steps": [{"tool": "youtube.play", "args": {"query": q}}], "reply": None, "source": "music rule"}
    if "youtube" in l and re.search(r"\b(search|find|look\s*up|show)\b", l) and not re.search(r"\bplay\b", l):
        t = re.sub(r"^\s*(?:please\s+)?(?:open|go to|launch)\s+youtube\s*(?:and|then|,)?\s*", "", s, flags=re.I)
        m = re.match(r"(?:search|find|look\s*up|show(?:\s+me)?)\s+(?:youtube\s+)?(?:for\s+)?(?:an?\s+|the\s+)?(?:called\s+|named\s+|like\s+)?(.+)$", t, re.I)
        q = re.sub(r"\s+(?:on|in|from)\s+youtube\s*$", "", (m[1] if m else t), flags=re.I).strip(" .,")
        q = re.sub(r"^(?:youtube\s+)?(?:for\s+)?(?:an?\s+)?(?:video\s+)?(?:called\s+|named\s+|like\s+)", "", q, flags=re.I).strip()
        if q and q.lower() != "youtube":
            return {"steps": [{"tool": "youtube.search", "args": {"query": q}}], "reply": None, "source": "youtube rule"}
    m = re.match(r"save\s+contact\s+(.+?)\s+(?:as|is|number|:)\s*(\+?[\d\s\-]{8,})$", s, re.I)
    if m:
        return {"steps": [{"tool": "memory.remember", "args": {"key": "contact " + m[1].strip().lower(), "value": m[2].strip()}}],
                "reply": None, "source": "contact rule"}
    if "whatsapp" in l and re.search(r"\b(send|text|message|msg)\b", l):
        pm = re.search(r"(\+?\d[\d\s\-+]{8,}\d)", s)
        km = re.search(r"\b(?:saying|that\s+says|with\s+(?:the\s+)?message)\b|:", s, re.I)
        if pm and not (km and pm.start() > km.start()):      # number given as the recipient
            digits = re.sub(r"\D", "", pm[1])
            if len(digits) == 10:
                digits = "91" + digits                       # default country code: India
            if 11 <= len(digits) <= 15:
                rest = (s[:pm.start()] + " " + s[pm.end():])
                rest = re.sub(r"\bon\s+whatsapp\b|\bwhatsapp\b", " ", rest, flags=re.I)
                rest = re.sub(r"\s+", " ", rest).strip(" .,")
                k2 = re.search(r"\b(?:saying(?:\s+that)?|that\s+says|with\s+(?:the\s+)?message)\b[\s:]*(.+)$|:\s*(.+)$", rest, re.I)
                if k2:
                    msg = (k2[1] or k2[2] or "").strip()
                else:
                    msg = re.sub(r"^(?:please\s+)?(?:send|text|message|msg)\s+(?:a\s+|an\s+)?(?:message\s+|msg\s+|text\s+)?(?:to\s+)?", "", rest, flags=re.I)
                    msg = re.sub(r"^(?:that\s+)+", "", msg, flags=re.I)
                    msg = re.sub(r"\s+(?:to|for)(?:\s+(?:you|him|her|them))?\s*$", "", msg, flags=re.I).strip(" .,")
                if msg:
                    msg = msg[0].upper() + msg[1:]
                    return {"steps": [{"tool": "whatsapp.send", "args": {"contact": "+" + digits, "message": msg}}],
                            "reply": None, "source": "whatsapp rule"}
        m = re.search(r"\b(?:send|text|message|msg)\s+(?:a\s+|an\s+)?(?:whatsapp\s+)?(?:message\s+|msg\s+)?(?:on\s+whatsapp\s+)?(?:to\s+)?(.+?)\s+(?:on\s+whatsapp\s+)?"
                      r"(?:saying|that\s+says|saying\s+that|with\s+(?:the\s+)?message|that|:)\s*(.+)$", s, re.I)
        if m:
            who = re.sub(r"\s+on\s+whatsapp$", "", m[1].strip(), flags=re.I)
            return {"steps": [{"tool": "whatsapp.send", "args": {"contact": who, "message": m[2].strip()}}],
                    "reply": None, "source": "whatsapp rule"}
    if re.fullmatch(r"(?:please\s+)?(?:clear|delete|erase|remove|reset)\s+(?:all\s+)?(?:my\s+|the\s+|nova\s+)*(?:command\s+)?history\.?", l.strip()):
        return {"steps": [{"tool": "history.clear", "args": {}}], "reply": None, "source": "rule engine"}
    both = "chatgpt" in l.replace(" ", "") and "gemini" in l
    if re.search(r"\b(ppt|pptx|powerpoint|presentation|slides?|slideshow)\b", l) and re.search(r"\b(create|make|generate|build|prepare)\b", l) \
            and not ("chatgpt" in l.replace(" ", "") and "gemini" in l):
        m = re.search(r"\b(?:on|about|for|regarding)\s+(.+?)(?=\s+(?:and|then)\s+(?:save|show|put|open|download)\b|\s+(?:using|with|via|in|on|into|to)\s+(?:chat\s?gpt|gemini|my\s+(?:desktop|documents|downloads)|the\s+(?:desktop|documents|downloads))|$)", s, re.I)
        topic = (m[1] if m else re.sub(r"^.*?\b(?:ppt|pptx|powerpoint|presentation|slides?)\b", "", s, flags=re.I)).strip(" .,") or "my topic"
        topic = re.sub(r"\s+(?:and|then)\s+(?:save|show|put|open|download)\b.*$", "", topic, flags=re.I)
        n = re.search(r"\b(\d{1,2})\s*(?:-\s*)?(?:slides?|pages?)\b", l)
        fm = re.search(r"\b(?:into|in|to|on)\s+(?:my\s+|the\s+)?(desktop|documents|downloads)\b", l)
        src = "chatgpt" if re.search(r"chat\s?gpt", l) else "local"
        steps = [{"tool": "ppt.create", "args": {"topic": topic, "source": src, "slides": int(n[1]) if n else 6, "folder": fm[1] if fm else ""}},
                 {"tool": "file.reveal", "args": {"path": "{{prev}}"}}]
        return {"steps": steps, "reply": None, "source": "presentation rule"}
    if IMG.search(l) and re.search(r"\b(create|generate|make|draw|design|download|get)\b", l) and not both \
            and "research" not in l and not re.search(r"\b(summari|read|delete)\b", l):
        svc = "gemini" if "gemini" in l else "chatgpt"
        prompt = re.sub(r"^.*?\b(?:create|generate|make|draw|design|download|get)\s+(?:me\s+)?(?:an?\s+|the\s+)?", "", s, flags=re.I)
        prompt = re.sub(r"\s+(?:for me|using|with|in|on)\s+(?:chat\s?gpt|gemini)\b.*$", "", prompt, flags=re.I)
        prompt = re.sub(r"\s+(?:into|to|in|on)\s+(?:my\s+|the\s+)?(?:\w+\s+)?(?:folder|explorer|workspace|desktop|downloads|documents)\b.*$", "", prompt, flags=re.I)
        prompt = re.sub(r"\s+(?:and|then)\s+(?:download|save|show|open|put)\b.*$", "", prompt, flags=re.I)
        prompt = re.sub(r"\s+for me$", "", prompt, flags=re.I).strip() or s
        dest = re.search(r"\b(desktop|downloads|documents)\b", l)
        steps = [{"tool": "image.generate", "args": {"prompt": prompt, "service": svc, "folder": dest[1] if dest else ""}},
                 {"tool": "file.reveal", "args": {"path": "{{prev}}"}}]
        return {"steps": steps, "reply": None, "source": "image rule"}
    m = re.match(r"^(?:please\s+)?(?:open|launch|go to)\s+(chat\s?gpt|gemini)\s*$", s, re.I)
    if m:
        url = "https://gemini.google.com/app" if "gemini" in m[1].lower() else "https://chatgpt.com/"
        return {"steps": [{"tool": "web.open", "args": {"url": url}}], "reply": None, "source": "rule engine"}
    m = re.match(r"(?:create|make|write)\s+(?:a\s+|an\s+)?(?:word|docx)\s*(?:file|document|doc)?\s*"
                 r"(?:named\s+|called\s+)?(\S+?)(?:\s+(?:with|containing|saying)\s+(.+?))?"
                 r"(\s+(?:and|then)\s+(?:show|open|reveal)\s+(?:it\s+)?in\s+(?:file\s+)?explorer)?$", s, re.I)
    if m:
        steps = [{"tool": "file.create_docx", "args": {"path": m[1], "content": m[2] or ""}}]
        if m[3]: steps.append({"tool": "file.reveal", "args": {"path": "{{prev}}"}})
        return {"steps": steps, "reply": None, "source": "rule engine"}
    m = re.match(r"(?:create|make|write)\s+(?:a\s+)?(?:file|note)\s+(?:named\s+|called\s+)?(\S+?)"
                 r"(?:\s+(?:with|containing|saying)\s+(.+?))?\s+(?:and|then)\s+(?:show|open|reveal)\s+(?:it\s+)?in\s+(?:file\s+)?explorer$", s, re.I)
    if m:
        return {"steps": [{"tool": "file.create", "args": {"path": m[1], "content": m[2] or ""}},
                          {"tool": "file.reveal", "args": {"path": "{{prev}}"}}], "reply": None, "source": "rule engine"}
    m = re.match(r"(?:show|reveal|open)\s+(.+?)\s+in\s+(?:file\s+)?explorer$", s, re.I)
    if m:
        return {"steps": [{"tool": "file.reveal", "args": {"path": m[1]}}], "reply": None, "source": "rule engine"}
    return None