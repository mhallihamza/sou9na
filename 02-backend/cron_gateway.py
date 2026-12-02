"""Loopback gateway for exposing only the authenticated daily cron via ngrok."""
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from app.config import CRON_SECRET


class CronGateway(BaseHTTPRequestHandler):
    def reply(self, status: int, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self) -> None:
        target = urlsplit(self.path)
        if target.path not in {"/cron/check", "/cron/run"}:
            return self.reply(404, b'{"status":"not_found"}')
        if not CRON_SECRET:
            return self.reply(503, b'{"status":"cron_disabled"}')
        if not compare_digest(self.headers.get("X-Cron-Secret", "").encode(), CRON_SECRET.encode()):
            return self.reply(403, b'{"status":"forbidden"}')
        if target.path == "/cron/check":
            return self.reply(200, b'{"status":"authenticated","queued":false}')
        query = "?" + target.query if target.query else ""
        request = Request("http://127.0.0.1:8000/cron/run" + query, data=b"",
                          headers={"X-Cron-Secret": CRON_SECRET}, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                self.reply(response.status, response.read())
        except HTTPError as exc:
            self.reply(exc.code, exc.read())
        except (URLError, TimeoutError):
            self.reply(502, b'{"status":"backend_unavailable"}')


if __name__ == "__main__":
    if not CRON_SECRET:
        raise SystemExit("CRON_SECRET non configuré")
    ThreadingHTTPServer(("127.0.0.1", 8027), CronGateway).serve_forever()
