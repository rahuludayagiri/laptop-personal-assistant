import threading, time
from collections import deque
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import memory, llm, orchestrator
from .config import MODEL, WORKSPACE
from .tools import REGISTRY

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Laptop Personal Assistant")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
NOTES = deque(maxlen=50)


def _reminder_watcher():
    while True:
        for r in memory.due_reminders():
            NOTES.append({"title": "Reminder", "text": r["text"]})
        time.sleep(4)


@app.on_event("startup")
def _startup():
    threading.Thread(target=_reminder_watcher, daemon=True).start()


class Cmd(BaseModel):
    text: str


class Confirm(BaseModel):
    job_id: str
    approve: bool


class TaskIn(BaseModel):
    text: str


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status():
    return {"llm": llm.available(), "model": MODEL, "workspace": str(WORKSPACE), "tools": len(REGISTRY)}


@app.get("/api/tools")
def tools():
    return [{"name": n, "desc": v["desc"], "args": v["args"], "sensitive": v["sensitive"]} for n, v in REGISTRY.items()]


@app.post("/api/command")
def command(c: Cmd):
    text = c.text.strip()
    if not text:
        raise HTTPException(400, "Empty command")
    return {"job_id": orchestrator.new_job(text)["id"]}


@app.get("/api/job/{job_id}")
def job(job_id: str):
    j = orchestrator.JOBS.get(job_id)
    if not j:
        raise HTTPException(404, "Unknown job")
    return j


@app.post("/api/confirm")
def confirm(c: Confirm):
    j = orchestrator.confirm(c.job_id, c.approve)
    if not j:
        raise HTTPException(409, "Nothing to confirm")
    return {"ok": True}


@app.get("/api/tasks")
def get_tasks():
    return memory.tasks()


@app.post("/api/tasks")
def add_task(t: TaskIn):
    return {"id": memory.add_task(t.text)}


@app.post("/api/tasks/{tid}/toggle")
def toggle_task(tid: int):
    t = next((x for x in memory.tasks() if x["id"] == tid), None)
    if t:
        memory.set_task_done(tid, not t["done"])
    return {"ok": True}


@app.delete("/api/tasks/{tid}")
def del_task(tid: int):
    memory.delete_task(tid)
    return {"ok": True}


@app.get("/api/reminders")
def get_reminders():
    return memory.reminders()


@app.delete("/api/reminders/{rid}")
def del_reminder(rid: int):
    memory.delete_reminder(rid)
    return {"ok": True}


@app.get("/api/history")
def get_history():
    return memory.history()


@app.get("/api/notifications")
def notifications():
    out = list(NOTES)
    NOTES.clear()
    return out
