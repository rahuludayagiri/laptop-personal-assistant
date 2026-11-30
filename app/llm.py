"""Thin client for the local Ollama runtime (Qwen3 4B by default)."""
import re, time, requests
from .config import OLLAMA_URL, MODEL

_cache = {"t": 0.0, "ok": False}


def available() -> bool:
    if time.time() - _cache["t"] < 8:
        return _cache["ok"]
    try:
        r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=1.5)
        names = [m.get("name", "") for m in r.json().get("models", [])]
        ok = r.ok and any(n.split(":")[0] == MODEL.split(":")[0] for n in names)
    except Exception:
        ok = False
    _cache.update(t=time.time(), ok=ok)
    return ok


def chat(prompt, system=None, json_mode=False, timeout=120):
    msgs = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    body = {"model": MODEL, "messages": msgs, "stream": False, "think": False,
            "options": {"temperature": 0.2, "num_ctx": 4096}}
    if json_mode:
        body["format"] = "json"
    r = requests.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
    r.raise_for_status()
    text = r.json()["message"]["content"]
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
