"""A stand-in for a small model's server (llama.cpp's, which answers the chat requests of OpenAI's API): it says what a test tells it to, and keeps what it was asked.

    server = ModelServer(["Up next, Glacier by Aurora Vale."])      # the replies, one for each ask (the last is said again)
    server.url                                                       # the address to put in [voice] model_url
    server.asked                                                     # the bodies it was sent, as they came
    server.headers                                                   # the headers of each ask (the names in lower case)
    ModelServer([...], status=500)                                   # every answer is that error
    ModelServer([...], delay=3)                                      # waits this long before it answers
    ModelServer(["{broken"], raw=True)                               # the replies are sent as they are (not wrapped as a chat answer)
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class ModelServer:
    def __init__(self, replies: list[str], *, status: int = 200, delay: float = 0.0, raw: bool = False) -> None:
        self.replies, self.status, self.delay, self.raw = list(replies), status, delay, raw
        self.asked: list[dict] = []
        self.paths: list[str] = []
        self.headers: list[dict[str, str]] = []  # (of each ask, with the names in lower case)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # (quiet)
                pass

            def do_GET(self) -> None:
                outer.paths.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(size)
                outer.paths.append(self.path)
                outer.headers.append({key.lower(): value for key, value in self.headers.items()})
                try:
                    outer.asked.append(json.loads(body))
                except ValueError:
                    outer.asked.append({"unreadable": body.decode("utf-8", "replace")})
                if outer.delay:
                    time.sleep(outer.delay)
                reply = outer.replies[min(len(outer.asked) - 1, len(outer.replies) - 1)] if outer.replies else ""
                payload = reply.encode("utf-8") if outer.raw else json.dumps({"choices": [{"message": {"role": "assistant", "content": reply}}]}).encode("utf-8")
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}/v1/chat/completions"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
