"""SQLite-backed local memory: history, tasks, reminders, preferences."""
import sqlite3, threading, time
from .config import DB_PATH

_lock = threading.Lock()
_db = sqlite3.connect(DB_PATH, check_same_thread=False)
_db.row_factory = sqlite3.Row
_db.executescript("""
CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY, ts REAL, command TEXT, status TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, text TEXT, done INTEGER DEFAULT 0, created REAL);
CREATE TABLE IF NOT EXISTS reminders(id INTEGER PRIMARY KEY, text TEXT, due REAL, fired INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY, value TEXT);
""")
_db.commit()


def _q(sql, args=(), commit=False):
    with _lock:
        cur = _db.execute(sql, args)
        if commit:
            _db.commit()
        return cur


def rows(sql, args=()):
    with _lock:
        return [dict(r) for r in _db.execute(sql, args).fetchall()]


def add_history(command, status, summary):
    _q("INSERT INTO history(ts,command,status,summary) VALUES(?,?,?,?)",
       (time.time(), command, status, (summary or "")[:500]), True)


def history(limit=30):
    return rows("SELECT * FROM history ORDER BY id DESC LIMIT ?", (limit,))


def add_task(text):
    return _q("INSERT INTO tasks(text,created) VALUES(?,?)", (text, time.time()), True).lastrowid


def tasks():
    return rows("SELECT * FROM tasks ORDER BY done, id DESC")


def set_task_done(task_id, done=True):
    _q("UPDATE tasks SET done=? WHERE id=?", (1 if done else 0, task_id), True)


def delete_task(task_id):
    _q("DELETE FROM tasks WHERE id=?", (task_id,), True)


def add_reminder(text, due_ts):
    return _q("INSERT INTO reminders(text,due) VALUES(?,?)", (text, due_ts), True).lastrowid


def reminders():
    return rows("SELECT * FROM reminders WHERE fired=0 ORDER BY due")


def delete_reminder(rid):
    _q("DELETE FROM reminders WHERE id=?", (rid,), True)


def due_reminders():
    due = rows("SELECT * FROM reminders WHERE fired=0 AND due<=?", (time.time(),))
    for r in due:
        _q("UPDATE reminders SET fired=1 WHERE id=?", (r["id"],), True)
    return due


def set_pref(key, value):
    _q("INSERT OR REPLACE INTO prefs(key,value) VALUES(?,?)", (key, value), True)


def get_pref(key):
    r = rows("SELECT value FROM prefs WHERE key=?", (key,))
    return r[0]["value"] if r else None


def all_prefs():
    return {r["key"]: r["value"] for r in rows("SELECT * FROM prefs")}
