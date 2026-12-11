"""Local server for blind.html.

Serves this folder as static files with HTTP Range support (Safari will not
play mp4 without it), accepts POST /vote and appends each vote to votes.jsonl,
and returns the file on GET /votes.

usage: python serve.py [port] [--votes FILE] [--host HOST]
"""
import argparse
import json
import os
import re
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_BODY = 1 << 20


class Handler(SimpleHTTPRequestHandler):
    votes_path = os.path.join(ROOT, "votes.jsonl")

    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        if self.path != "/vote":
            return self.send_error(404)
        try:
            n = int(self.headers.get("Content-Length", ""))
            if not 0 < n <= MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(n))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send_error(400)
        body["ts"] = time.time()
        with open(self.votes_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path == "/votes":
            data = b""
            if os.path.exists(self.votes_path):
                with open(self.votes_path, "rb") as f:
                    data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        m = re.match(r"bytes=(\d*)-(\d*)$", rng or "")
        if not m or not os.path.isfile(path) or not (m.group(1) or m.group(2)):
            return super().do_GET()
        size = os.path.getsize(path)
        if m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        else:
            start, end = max(0, size - int(m.group(2))), size - 1
        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("port", nargs="?", type=int, default=8780)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to share on the local network")
    ap.add_argument("--votes", default=Handler.votes_path, help="file that receives votes (jsonl)")
    a = ap.parse_args()
    Handler.votes_path = os.path.abspath(a.votes)
    print(f"http://localhost:{a.port}/blind.html  (votes -> {Handler.votes_path})")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
