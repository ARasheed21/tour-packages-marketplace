"""The services outside of the API, for the load tests: Cloudflare's two AI models, as quick as
they were when they were compared (docs/search), and a receiver of traces that throws them away."""

import json
import math
import random
import ssl
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DIMENSIONS = 768
# Median seconds, and how far the slow ones are away from it.
EMBEDDER, READER = (0.25, 0.5), (0.7, 0.35)


def numbers() -> list[float]:
    raw = [random.gauss(0, 1) for _ in range(DIMENSIONS)]
    length = math.sqrt(sum(n * n for n in raw))
    return [round(n / length, 6) for n in raw]


# Ready before the first question: this must not cost a CPU that the API's machine needs.
VECTORS = [numbers() for _ in range(50)]


class Outside(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if "/ai/run/" not in self.path:  # traces and log lines
            return self.answer({})
        if "embed" in self.path:
            texts = json.loads(body)["input"]
            self.wait(*EMBEDDER)
            return self.answer({"result": {"data": [random.choice(VECTORS) for _ in texts]}})
        self.wait(*READER)
        said = json.dumps({"words": "boat"})
        self.answer({"result": {"choices": [{"message": {"content": said}}]}})

    def wait(self, median: float, spread: float) -> None:
        time.sleep(min(random.lognormvariate(math.log(median), spread), 5))

    def answer(self, content: dict) -> None:
        body = json.dumps(content).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None: ...


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


server = Server(("", 443), Outside)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain("/tls/lab.crt", "/tls/lab.key")
server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
server.serve_forever()
