import threading, time, webbrowser
import uvicorn
from app.config import HOST, PORT

if __name__ == "__main__":
    threading.Timer(1.5, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    uvicorn.run("app.server:app", host=HOST, port=PORT, log_level="warning")
