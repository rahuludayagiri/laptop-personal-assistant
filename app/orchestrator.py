"""Executes plans step by step, passes data between steps and enforces permission gates."""
import re, time, uuid, threading
from concurrent.futures import ThreadPoolExecutor
from . import memory
from .planner import make_plan
from .tools import REGISTRY

# One worker thread => Playwright (thread-bound) is always used from the same thread.
EXECUTOR = ThreadPoolExecutor(max_workers=1)
JOBS = {}
_lock = threading.Lock()


def new_job(command):
    job = {"id": uuid.uuid4().hex[:10], "command": command, "status": "planning", "source": "", "steps": [],
           "idx": 0, "approved": [], "pending": None, "reply": "", "started": time.time()}
    with _lock:
        JOBS[job["id"]] = job
        for old in sorted(JOBS, key=lambda k: JOBS[k]["started"])[:-50]:
            JOBS.pop(old, None)
    EXECUTOR.submit(_run, job)
    return job


def _subst(value, results):
    if not isinstance(value, str):
        return value
    prev = results[-1] if results else ""
    value = value.replace("{{prev}}", prev)
    return re.sub(r"\{\{s(\d+)\}\}", lambda m: results[int(m[1]) - 1] if 0 < int(m[1]) <= len(results) else "", value)


def _finish(job, status, reply):
    job["status"], job["reply"] = status, reply
    memory.add_history(job["command"], status, reply)


def _run(job):
    try:
        if not job["steps"]:
            plan = make_plan(job["command"])
            job["source"] = plan["source"]
            job["steps"] = [{"tool": s["tool"], "args": s["args"], "status": "pending", "output": ""} for s in plan["steps"]]
            if not job["steps"]:
                return _finish(job, "error", "I couldn't turn that into steps. Try rephrasing.")
        job["status"] = "running"
        results = [s["output"] for s in job["steps"][:job["idx"]]]
        while job["idx"] < len(job["steps"]):
            i, step = job["idx"], job["steps"][job["idx"]]
            spec = REGISTRY[step["tool"]]
            args = {k: _subst(v, results) for k, v in step["args"].items()}
            step["resolved"] = args
            if spec["sensitive"] and i not in job["approved"]:
                step["status"] = "needs_confirmation"
                job["status"] = "awaiting_confirmation"
                job["pending"] = f"{step['tool']} {args}"
                return
            step["status"] = "running"
            try:
                out = spec["fn"](**args)
                step["status"], step["output"] = "done", str(out)
            except Exception as e:  # report the failed step and stop safely
                step["status"], step["output"] = "error", f"{type(e).__name__}: {e}"
                return _finish(job, "error", f"Step {i + 1} ({step['tool']}) failed - {step['output']}")
            results.append(step["output"])
            job["idx"] += 1
        _finish(job, "done", results[-1] if results else "Done.")
    except Exception as e:
        _finish(job, "error", f"{type(e).__name__}: {e}")


def confirm(job_id, approve):
    job = JOBS.get(job_id)
    if not job or job["status"] != "awaiting_confirmation":
        return None
    i = job["idx"]
    job["pending"] = None
    if approve:
        job["approved"].append(i)
        job["status"] = "running"
        EXECUTOR.submit(_run, job)
    else:
        job["steps"][i]["status"] = "skipped"
        _finish(job, "cancelled", "Okay, I cancelled that action.")
    return job
