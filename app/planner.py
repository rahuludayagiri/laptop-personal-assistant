"""Turns a natural-language command into an ordered plan of tool calls.

1. Local Qwen3 (via Ollama) produces a JSON plan.
2. If the model is offline or returns something invalid, a rule-based planner takes over,
   so the assistant keeps working even without the LLM.
Plans look like: {"steps":[{"tool":"web.open","args":{"url":"youtube.com"}}], "reply": null}
Arguments may reference earlier output with {{prev}} or {{s1}}, {{s2}} ...
"""
import json, re
from . import llm, memory
from .tools import REGISTRY

SYSTEM = """You are the planner of a laptop personal assistant. Convert the user's command into a JSON plan.
Respond with ONLY JSON: {"steps":[{"tool":"<name>","args":{...}}],"reply":null}
Rules:
- Use only these tools:
%s
- Follow the user's explicit choice of service and order (e.g. 'use ChatGPT then Gemini').
- To pass one step's output to the next, use "{{prev}}" inside an argument string.
- For plain conversation or questions that need no action, return {"steps":[{"tool":"ai.local","args":{"prompt":"<the user's question>"}}],"reply":null}.
- Never invent tools. Keep plans short."""


def _tool_list():
    return "\n".join(f"  {n}({v['args']}) - {v['desc']}" for n, v in REGISTRY.items())


def _validate(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list) or not plan["steps"]:
        return None
    clean = []
    for s in plan["steps"][:8]:
        if not isinstance(s, dict) or s.get("tool") not in REGISTRY:
            return None
        args = s.get("args") or {}
        if not isinstance(args, dict):
            return None
        clean.append({"tool": s["tool"], "args": {k: v for k, v in args.items()}})
    return {"steps": clean, "reply": plan.get("reply")}


def _llm_plan(command):
    prefs = memory.all_prefs()
    ctx = f"\nKnown user preferences: {prefs}" if prefs else ""
    raw = llm.chat(command, system=SYSTEM % _tool_list() + ctx, json_mode=True)
    m = re.search(r"\{.*\}", raw, re.S)
    return _validate(json.loads(m.group(0))) if m else None


# ---------------- rule-based fallback ----------------
def _segment(seg):
    s = seg.strip().strip(".,")
    l = s.lower()
    if not s:
        return None
    if "gemini" in l or "chatgpt" in l or "chat gpt" in l:
        svc = "gemini" if "gemini" in l else "chatgpt"
        research = "research" in l and svc == "gemini"
        uses_prev = bool(re.search(r"\b(prompt|result|output|response|that|it)\b", l)) and svc == "gemini"
        prompt = "{{prev}}" if uses_prev else re.sub(r"^(?:please\s+)?(?:use|ask|open|tell|go to)\s+(?:the\s+)?(?:chat\s?gpt|gemini)\s*(?:to|and|that|:)?\s*", "", s, flags=re.I) or s
        return {"tool": "ai.ask", "args": {"service": svc, "prompt": prompt, "research": research}}
    m = re.match(r"remind me (?:to |about )?(.+?)\s+((?:in|at|on|tomorrow|today|tonight|next)\b.*)$", s, re.I)
    if m: return {"tool": "reminder.add", "args": {"text": m[1], "when": m[2]}}
    m = re.match(r"remind me (?:to |about )?(.+)$", s, re.I)
    if m: return {"tool": "reminder.add", "args": {"text": m[1], "when": "in 10 minutes"}}
    if re.search(r"\b(show|list|what are)\b.*\breminders\b", l): return {"tool": "reminder.list", "args": {}}
    m = re.match(r"(?:add|create|new)\s+(?:a\s+)?(?:task|todo|to-do)(?: to| that| called| for)?\s+(.+)$", s, re.I)
    if m: return {"tool": "task.add", "args": {"text": m[1]}}
    if re.search(r"\b(show|list|what are|view)\b.*\b(tasks|todos|to-dos)\b", l): return {"tool": "task.list", "args": {}}
    m = re.match(r"(?:complete|finish|mark)\s+(?:task\s+)?#?(\d+)", s, re.I)
    if m: return {"tool": "task.done", "args": {"id": m[1]}}
    m = re.match(r"remember (?:that )?my (.+?) is (.+)$", s, re.I)
    if m: return {"tool": "memory.remember", "args": {"key": m[1], "value": m[2]}}
    if re.search(r"what do you (?:know|remember)", l): return {"tool": "memory.recall", "args": {}}
    m = re.match(r"(?:delete|remove)\s+(?:the\s+)?(?:file|folder)?\s*(.+)$", s, re.I)
    if m and not re.search(r"task|reminder", l): return {"tool": "file.delete", "args": {"path": m[1]}}
    m = re.match(r"organi[sz]e\s+(?:my\s+|the\s+)?(.+?)(?:\s+folder)?$", s, re.I)
    if m: return {"tool": "file.organize", "args": {"path": m[1]}}
    m = re.match(r"(?:create|make|write)\s+(?:a\s+|new\s+)?(?:file|note)\s+(?:named\s+|called\s+)?(\S+)(?:\s+(?:with|containing|saying)\s+(.+))?$", s, re.I)
    if m: return {"tool": "file.create", "args": {"path": m[1], "content": m[2] or ""}}
    m = re.match(r"(?:find|search for|locate)\s+(?:the\s+)?file\s+(.+)$", s, re.I)
    if m: return {"tool": "file.search", "args": {"name": m[1]}}
    m = re.match(r"(?:list|show)\s+(?:the\s+)?(?:files|folders|contents)(?:\s+(?:in|of|from)\s+(?:my\s+)?(.+))?$", s, re.I)
    if m: return {"tool": "file.list", "args": {"path": m[1] or ""}}
    m = re.match(r"(?:summari[sz]e|summary of)\s+(?:the\s+)?(?:file\s+|document\s+)?(.+)$", s, re.I)
    if m: return {"tool": "doc.summarize", "args": {"path": m[1]}}
    m = re.match(r"read\s+(?:the\s+)?(?:file\s+)?(\S+\.\w+)$", s, re.I)
    if m: return {"tool": "file.read", "args": {"path": m[1]}}
    if "screenshot" in l: return {"tool": "system.screenshot", "args": {}}
    if re.search(r"\b(battery|cpu|ram|memory usage|system status|disk)\b", l): return {"tool": "system.info", "args": {}}
    if re.search(r"\b(time|date|day)\b", l) and len(l.split()) <= 7: return {"tool": "system.time", "args": {}}
    m = re.match(r"(?:calculate|compute|what is|what's|solve)\s+([\d\s+\-*/().%^x×÷]+)\??$", s, re.I)
    if m: return {"tool": "calc.eval", "args": {"expression": m[1]}}
    m = re.match(r"(?:search|google|look up)\s+(?:for\s+)?(.+)$", s, re.I)
    if m: return {"tool": "web.search", "args": {"query": m[1]}}
    m = re.match(r"(?:open|go to|visit)\s+((?:https?://)?[\w.-]+\.(?:com|org|in|net|io|edu|ai|co)\S*)$", s, re.I)
    if m: return {"tool": "web.open", "args": {"url": m[1]}}
    m = re.match(r"(?:open|launch|start|run)\s+(?:the\s+)?(.+?)(?:\s+app(?:lication)?)?$", s, re.I)
    if m: return {"tool": "app.open", "args": {"name": m[1]}}
    return {"tool": "ai.local", "args": {"prompt": s}}


def _chain_plan(command):
    """Handles 'ask ChatGPT ..., then open Gemini (research) and paste the result'."""
    l = command.lower()
    if not (re.search(r"chat\s?gpt", l) and "gemini" in l):
        return None
    first = re.split(r",|\bthen\b|\band then\b", command, maxsplit=1, flags=re.I)[0]
    prompt = re.sub(r"^\s*(?:please\s+)?(?:use|ask)\s+chat\s?gpt\s*(?:to|for|:)?\s*", "", first, flags=re.I).strip() or first
    if "prompt" in l and "research" in l:
        prompt = f"Write a detailed research prompt for this task (output only the prompt): {prompt}"
    steps = [{"tool": "ai.ask", "args": {"service": "chatgpt", "prompt": prompt}},
             {"tool": "ai.ask", "args": {"service": "gemini", "prompt": "{{prev}}", "research": "research" in l}}]
    return {"steps": steps, "reply": None}


def _rules_plan(command):
    chain = _chain_plan(command)
    if chain:
        return chain
    parts = re.split(r"\s*(?:,\s*then|;|\band then\b|\bthen\b|\bafter that\b|\bnext\b)\s*", command, flags=re.I)
    if len(parts) == 1 and re.search(r"chatgpt|gemini", command, re.I):
        parts = [p for p in re.split(r",\s*(?=(?:take|open|paste|enable|use|copy|submit))", command, flags=re.I) if p]
    steps = [x for x in (_segment(p) for p in parts) if x]
    return {"steps": steps, "reply": None}


def make_plan(command):
    from .extras import priority_plan
    quick = priority_plan(command)
    if quick:
           return quick
    if llm.available():
        try:
            plan = _llm_plan(command)
            if plan:
                plan["source"] = "Qwen3 (local)"
                return plan
        except Exception:
            pass
    plan = _rules_plan(command)
    plan["source"] = "rule engine"
    return plan
