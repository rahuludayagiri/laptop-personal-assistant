import os
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
DB_PATH = DATA / "assistant.db"
BROWSER_PROFILE = DATA / "browser_profile"

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
MODEL = os.getenv("LPA_MODEL", "qwen3:4b")
HOST = os.getenv("LPA_HOST", "127.0.0.1")
PORT = int(os.getenv("LPA_PORT", "8000"))

WORKSPACE = Path(os.getenv("LPA_WORKSPACE", Path.home() / "LPA_Workspace"))
WORKSPACE.mkdir(parents=True, exist_ok=True)
