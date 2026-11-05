#!/usr/bin/env python3
"""Opens the web site on THIS Mac only, wired to the SANDBOX Supabase project (the one named "live" in config/online.json).

    python3 tools/sandbox_site.py            # http://localhost:8675

Why: from Nov 2026 the project named "test" is the PLAYTEST SERVER (the published site and the nightly robot use it).
The empty project named "live" is the SANDBOX for trying changes. This serves web/ unchanged except that /config.js
is swapped for the sandbox's address, so nothing you click here can touch the playtesters' data. It does not edit
web/config.js and publishes nothing. See SERVER_ROLES.md.
"""
import json
import os
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
PORT = 8675


def sandbox_config():
    with open(os.path.join(ROOT, "config", "online.json")) as f:
        c = json.load(f)
    box = c["live"]  # the sandbox keeps its old name in the code; see SERVER_ROLES.md
    return ("// Served by tools/sandbox_site.py: SANDBOX project, never the playtest server.\n"
            "window.SS = %s;\n" % json.dumps({"url": box["url"], "key": box["publishable_key"],
                                              "season": c.get("season", "nfl-2026")}))


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def do_GET(self):
        if self.path.split("?")[0] == "/config.js":
            data = sandbox_config().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        return super().do_GET()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    print(f"SANDBOX site at http://localhost:{PORT}  (uses the sandbox project, not the playtest server; Ctrl+C to stop)")
    try:
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
