"""Памʼять бота. bot_state.json лише на цьому ноуті; history.jsonl потрібен для аналізу. У кожного акаунта свої."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEEP_DAYS = 30


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ago(**kw):
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="seconds")


class Store:
    def __init__(self, folder):
        self.file, self.hist = Path(folder) / "bot_state.json", Path(folder) / "history.jsonl"
        self.lock = threading.RLock()
        self.d = {"items": {}, "used": {}, "talked": {}, "last_ok": None, "last_check": 0, "offset": 0, "warned": "", "auto_block": "",
                  "prompts": {}, "drafts_mtime": 0, "follows": {}, "auto_on": False, "follow_on": False, "ai_block": "", "hello": 0}
        if self.file.exists():
            self.d.update(json.loads(self.file.read_text(encoding="utf-8")))
        self.d.pop("plan", None)

    def save(self):
        with self.lock:
            old = ago(days=KEEP_DAYS)
            self.d["items"] = {k: v for k, v in self.d["items"].items() if v["time"] >= old}
            self.d["used"] = {k: v for k, v in self.d["used"].items() if v >= old}
            self.d["prompts"] = dict(list(self.d["prompts"].items())[-200:])
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.d, ensure_ascii=False), encoding="utf-8")
            for n in range(5):                    # антивірус чи синхронізація можуть на мить тримати файл
                try:
                    tmp.replace(self.file)
                    return
                except PermissionError:
                    if n == 4:
                        raise
                    time.sleep(0.3)

    def item(self, code):
        return self.d["items"].get(code)

    def event(self, code, what, **kw):
        """Рядок у журнал для майбутнього аналізу."""
        it = self.item(code) or {}
        row = {"at": now_iso(), "event": what, "code": code, "user": it.get("user"), "url": it.get("url"), "cat": it.get("cat"),
               "sit": it.get("sit"), "lang": it.get("lang"), "comment": it.get("comment"), "post": it.get("parent"), **kw}
        with self.lock, open(self.hist, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def events(self, since):
        if not self.hist.exists():
            return []
        out = []
        for line in self.hist.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row["at"] >= since:
                out.append(row)
        return out
