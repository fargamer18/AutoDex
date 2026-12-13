#!/usr/bin/env python3
"""Mock AutoDex API for Android work without the Rust server, a model or a database. Standard library only.

Serves the recorded examples in contracts/examples/ (checked against the real server by server/tests/contract.rs), so the
answers have exactly the real field names and types. It keeps no state: every call gets the same canned answer.

    python3 dev/mock_server.py                 # 127.0.0.1:8421; the emulator reaches it at http://10.0.2.2:8421
    DEV_SERVER=http://10.0.2.2:8421 android/build.sh

Pick a different example for one call with the header `X-Mock-Example: <file name without .json>`, for instance
`identify_unknown`, `register_taken`, `login_wrong_password` or `claim_again`. `X-Mock-Example: unauthorized` simulates an
expired session. A request without a bearer token on a route that needs one gets the `unauthorized` example.
"""
import json, pathlib, re, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

EXAMPLES = pathlib.Path(__file__).resolve().parents[1] / "contracts" / "examples"
OPEN = {"/health", "/v1/about", "/v1/auth/register", "/v1/auth/login"}


def load():
    ex, routes = {}, {}
    for f in sorted(EXAMPLES.glob("*.json")):
        d = json.loads(f.read_text())
        ex[f.stem] = d
        key = (d["method"], d["route"])
        # Default per route: the first successful example, by file name.
        if key not in routes or (routes[key]["status"] >= 400 and d["status"] < 400):
            routes[key] = d | {"name": f.stem}
    pats = [(m, re.compile("^" + re.sub(r"\\\{[a-z_]+\\\}", "[^/]+", re.escape(r)) + "$"), d) for (m, r), d in routes.items()]
    return ex, pats


EX, PATS = load()


class Handler(BaseHTTPRequestHandler):
    def answer(self, status, body):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        if data:
            self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_any(self):
        n = int(self.headers.get("content-length") or 0)
        if n:
            self.rfile.read(n)
        path = urlsplit(self.path).path
        if path == "/health":
            data = b"ok"
            self.send_response(200); self.send_header("content-length", "2"); self.end_headers(); self.wfile.write(data)
            return
        want = self.headers.get("x-mock-example")
        if want:
            d = EX.get(want)
            return self.answer(*(d["status"], d["response"]) if d else (400, {"error": f"no example named {want}"}))
        for m, rx, d in PATS:
            if m == self.command and rx.match(path):
                if path not in OPEN and not (self.headers.get("authorization") or "").startswith("Bearer "):
                    u = EX["unauthorized"]
                    return self.answer(u["status"], u["response"])
                return self.answer(d["status"], d["response"])
        self.answer(404, {"error": "not found"})

    do_GET = do_POST = do_PUT = do_DELETE = handle_any

    def log_message(self, fmt, *args):
        sys.stderr.write("mock: " + fmt % args + "\n")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8421
    print(f"mock AutoDex API on http://127.0.0.1:{port} ({len(EX)} examples from {EXAMPLES})", file=sys.stderr)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
