#!/usr/bin/env python3
"""Swarm Watch host: serves the page + the latest swarm.json the VM pushes.
POST /api/stop runs the emergency stop script (kills swarm workers on this Mac)."""
import os, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
HERE = os.path.dirname(os.path.abspath(__file__))
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, path, ctype):
        try:
            body = open(path, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            self.send_response(503); self.end_headers()
            self.wfile.write(b"feed not synced yet")
    def do_GET(self):
        if self.path.startswith("/api/swarm"):
            self._send(os.path.join(HERE, "swarm.json"), "application/json")
        elif self.path in ("/", "/index.html"):
            self._send(os.path.join(HERE, "index.html"), "text/html; charset=utf-8")
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        u = urlparse(self.path)
        if u.path in ("/api/stop", "/api/swarm/stop"):
            dry = parse_qs(u.query).get("dry", ["0"])[0] == "1"
            args = ["bash", os.path.join(HERE, "stop_swarm.sh")] + (["--dry"] if dry else [])
            try:
                out = subprocess.run(args, capture_output=True, text=True, timeout=60).stdout
            except Exception as e:
                out = f"stop script error: {e}"
            body = ('{"ok": true, "dry": %s, "log": %s}' % ("true" if dry else "false", _json(out))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()
def _json(s):
    import json
    return json.dumps(s)
ThreadingHTTPServer(("0.0.0.0", 8790), H).serve_forever()
