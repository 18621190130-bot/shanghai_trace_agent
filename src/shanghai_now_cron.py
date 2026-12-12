"""Single-flight background dispatch for the disk-owning web service."""
import hmac
import os
import re
import threading
import time
from fastapi import HTTPException, Request

from scripts.trigger_shanghai_now import PATH, sign
from .shanghai_now_schedule import Schedule
from .account_store import Database
from .shanghai_now import ShanghaiNow


class Cron:
    def __init__(self, catalogue):
        self.schedule = Schedule(catalogue, os.getenv("SHANGHAI_NOW_AUTO_PUBLISH") == "true")
        self.lock = threading.Lock()
        self.worker = None

    def dispatch(self, action):
        # Web shutdown must not close the worker connection mid-checkpoint.
        database = Database(self.schedule.db.path)
        try:
            Schedule(ShanghaiNow(database, seed=None), self.schedule.publish).tick(action)
        finally:
            database.conn.close()

    def start(self, action="tick"):
        with self.lock:
            if self.worker and self.worker.is_alive():
                return "busy"
            self.worker = threading.Thread(target=self.dispatch, args=(action,), daemon=True)
            self.worker.start()
            return "accepted"

    def verify(self, headers):
        secret = os.getenv("SHANGHAI_NOW_CRON_SECRET", "")
        stamp, nonce, signature = (headers.get(name, "") for name in ("x-time", "x-nonce", "x-signature"))
        now = int(time.time())
        if (len(secret.encode()) < 32 or not re.fullmatch("[0-9]{10}", stamp) or abs(now-int(stamp)) > 300
                or not re.fullmatch("[a-f0-9]{32}", nonce) or not re.fullmatch("[a-f0-9]{64}", signature)
                or not hmac.compare_digest(sign(secret, stamp, nonce), signature)):
            raise HTTPException(403, "invalid_signature")
        with self.schedule.db.transaction() as conn:
            conn.execute("DELETE FROM shanghai_now_nonce WHERE expires<?", (now,))
            if not conn.execute("INSERT OR IGNORE INTO shanghai_now_nonce VALUES(?,?)", (nonce, int(stamp)+300)).rowcount:
                raise HTTPException(409, "duplicate_request")


def mount_cron(app):
    @app.post(PATH, include_in_schema=False, status_code=202)
    def trigger(request: Request):
        cron = getattr(app.state, "now_cron", None)
        if not cron:
            raise HTTPException(404, "not_found")
        if request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers:
            raise HTTPException(400, "empty_body_required")
        cron.verify(request.headers)
        return {"status": cron.start()}
