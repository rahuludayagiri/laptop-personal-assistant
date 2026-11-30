"""Playwright browser agent for ChatGPT / Gemini workflows.

Uses a persistent profile (data/browser_profile) so you log in ONCE in the
window that opens and the session is remembered. All Playwright calls must
happen on one thread - the orchestrator guarantees this.
"""
import re, time
from .config import BROWSER_PROFILE

_pw = None
_ctx = None


def _launch():
    global _pw, _ctx
    if _pw is None:
        from playwright.sync_api import sync_playwright
        _pw = sync_playwright().start()
    _ctx = _pw.chromium.launch_persistent_context(
        str(BROWSER_PROFILE), headless=False, viewport={"width": 1280, "height": 860},
        args=["--disable-blink-features=AutomationControlled"])


def _context():
    """Return a live browser context; reopen the window if the user closed it."""
    global _pw, _ctx
    if _ctx is not None:
        try:
            _ctx.cookies()          # raises if the window/browser was closed
        except Exception:
            _ctx = None
    if _ctx is None:
        try:
            _launch()
        except Exception:           # driver also dead -> restart everything
            try:
                if _pw: _pw.stop()
            except Exception:
                pass
            _pw = None
            _launch()
    return _ctx


def close():
    global _pw, _ctx
    try:
        if _ctx: _ctx.close()
        if _pw: _pw.stop()
    except Exception:
        pass
    _pw = _ctx = None


def _page(url_part, url):
    ctx = _context()
    for p in ctx.pages:
        if url_part in p.url:
            p.bring_to_front()
            return p
    p = ctx.new_page()
    p.goto(url, wait_until="domcontentloaded")
    p.wait_for_timeout(2500)
    return p


def _first(page, selectors, timeout=15000):
    """Return first visible locator among selectors."""
    end = time.time() + timeout / 1000
    while time.time() < end:
        for s in selectors:
            loc = page.locator(s).first
            try:
                if loc.is_visible():
                    return loc
            except Exception:
                pass
        page.wait_for_timeout(400)
    return None


def _stable_text(page, selector, busy_selector=None, timeout=180, quiet=5):
    """Wait until the last element matching selector stops changing."""
    end, last, same = time.time() + timeout, "", 0
    while time.time() < end:
        page.wait_for_timeout(1000)
        els = page.locator(selector)
        n = els.count()
        txt = els.nth(n - 1).inner_text() if n else ""
        busy = False
        if busy_selector:
            try: busy = page.locator(busy_selector).first.is_visible()
            except Exception: busy = False
        if txt and txt == last and not busy:
            same += 1
            if same >= quiet:
                return txt.strip()
        else:
            same = 0
        last = txt
    return last.strip()


def _need_login(page, kind):
    raise RuntimeError(f"Could not find the {kind} prompt box. If a login page is showing in the "
                       f"browser window, sign in there once, then repeat your command.")


def ask_chatgpt(prompt, timeout=180):
    page = _page("chatgpt.com", "https://chatgpt.com/")
    box = _first(page, ["#prompt-textarea", "div[contenteditable='true']", "textarea"])
    if not box: _need_login(page, "ChatGPT")
    msgs = "[data-message-author-role='assistant']"
    before = page.locator(msgs).count()
    box.click(); page.keyboard.insert_text(prompt); page.wait_for_timeout(400)
    page.keyboard.press("Enter")
    end = time.time() + 30
    while page.locator(msgs).count() <= before and time.time() < end:
        page.wait_for_timeout(500)
    return _stable_text(page, msgs, "[data-testid='stop-button']", timeout)


def ask_gemini(prompt, research=False, timeout=180):
    page = _page("gemini.google.com", "https://gemini.google.com/app")
    sel = ["div.ql-editor[contenteditable='true']", "rich-textarea div[contenteditable='true']",
           "div[contenteditable='true']"]
    box = _first(page, sel)
    if not box: _need_login(page, "Gemini")
    note = ""
    if research:
        for opener in (None, re.compile("tools", re.I)):
            if opener:
                try: page.get_by_role("button", name=opener).first.click(timeout=2000)
                except Exception: pass
            try:
                page.get_by_text(re.compile("deep research", re.I)).first.click(timeout=2500)
                note = "Deep Research mode enabled. "
                break
            except Exception:
                continue
        if not note:
            note = "Deep Research option was not found on your account/page, so a normal request was sent. "
    box = _first(page, sel) or box
    box.click(); page.keyboard.insert_text(prompt); page.wait_for_timeout(400)
    page.keyboard.press("Enter")
    resp = "model-response, .model-response-text, message-content"
    if research:
        try:
            page.get_by_role("button", name=re.compile("start research", re.I)).first.click(timeout=60000)
            return note + "Research started in Gemini. Check the browser window for the final report."
        except Exception:
            pass
    page.wait_for_timeout(3000)
    return note + _stable_text(page, resp, "button[aria-label*='Stop']", timeout)