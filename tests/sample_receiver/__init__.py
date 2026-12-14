"""A receiver shaped like the one that made the Python adapter 80x slower (``dev07-1-3-nfr1``).

plumb-ops' support receiver files case after case over HTTP through one declared door,
`Handler._dispatch`, until a bound refuses. Every request is served on a thread the server starts,
so a test driving it exercises the per-call cost, the thread hand-off and the door at once. Kept as
corpus, not as a benchmark: tests drive it at a size that runs in well under a second, and
`drive(n)` measures it at any size by hand.
"""

import json
import threading
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

#: How many cases the receiver holds before it refuses, as the real one is bounded.
BOUND = 25


class Store:
    def __init__(self):
        self.cases = []

    def file(self, body):
        if len(self.cases) >= BOUND:
            return 429, {"kind": "bound"}
        self.cases.append(_normalised(body))
        return 201, {"filed": len(self.cases)}


def _normalised(body):
    return {_key(k): str(v) for k, v in body.items()}


def _key(k):
    return k.strip().lower()


class Handler(BaseHTTPRequestHandler):
    store = None

    def log_message(self, *args):
        pass

    def do_POST(self):
        self._dispatch()

    def _dispatch(self):
        """The declared entry point."""
        length = int(self.headers.get("Content-Length", 0))
        code, out = self.store.file(json.loads(self.rfile.read(length)))
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def drive(n):
    """Serve `n` filings on a fresh server and return the status codes, in order."""
    store = Store()
    handler = type("Bound", (Handler,), {"store": store})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    serving = threading.Thread(target=server.serve_forever)
    serving.start()
    codes = []
    try:
        for i in range(n):
            body = json.dumps({"Case": i, "Detail": "x" * 40})
            client = HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
            client.request("POST", "/", body, {"Content-Length": str(len(body))})
            response = client.getresponse()
            response.read()
            codes.append(response.status)
            client.close()
    finally:
        server.shutdown()
        server.server_close()
        serving.join()
    return codes
