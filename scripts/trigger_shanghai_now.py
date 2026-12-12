"""Render Cron client. The web process selects work and owns the SQLite disk."""
import hashlib
import hmac
import os
import secrets
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

PATH = "/internal/shanghai-now/tick"


def sign(secret, timestamp, nonce):
    message = f"POST\n{PATH}\n{timestamp}\n{nonce}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def main():
    url = os.environ["TRACEMATE_SERVICE_URL"].rstrip("/")
    secret = os.environ["SHANGHAI_NOW_CRON_SECRET"]
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or len(secret.encode()) < 32):
        raise SystemExit("Invalid service URL or secret")
    stamp, nonce = str(int(time.time())), secrets.token_hex(16)
    request = Request(url + PATH, data=b"", headers={"X-Time": stamp, "X-Nonce": nonce,
                      "X-Signature": sign(secret, stamp, nonce)})
    with build_opener(NoRedirect()).open(request, timeout=25) as response:
        print(response.read(2048).decode())


if __name__ == "__main__":
    main()
