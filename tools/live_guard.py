"""Which Supabase project friends play on, and the checks that keep tools and tests off it by default.

Since the 1 Dec 2026 switch the project named "live" in config/online.json is the friends' game: web/config.js points
at it and the nightly robot runs there (--target live in .github/workflows/nightly.yml). The project named "test" is
for trying things and for the tests. See SERVER_ROLES.md.

Every tool that could write to live refuses unless the command says so out loud: --yes-live (or, for the nightly
robot, --target live). The browser flows and the local test site never use live at all.
"""
import json
import os
import re
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLAG = "--yes-live"


def public():
    with open(os.path.join(ROOT, "config", "online.json")) as f:
        return json.load(f)


def host(target):
    """The project's host name, e.g. 'abcd.supabase.co'."""
    return urllib.parse.urlparse(public()[target]["url"]).hostname


def is_live(url):
    """True when url (or a bare host) is the live project."""
    url = str(url or "")
    h = urllib.parse.urlparse(url if "//" in url else "https://" + url).hostname or ""
    live = host("live")
    return h == live or live.split(".")[0] in url


def require(target, flagged, what):
    """Stop the tool before it touches live, unless the command said --yes-live."""
    if target == "live" and not flagged:
        sys.exit(f"Refused: {what} would write to the LIVE project, where friends play. Try it on test first; "
                 f"add {FLAG} only when you mean live and Justin has said so.")


def test_config_js(note="the TEST project, never live"):
    """web/config.js as it would be for the test project: what the local test site and the browser flows serve."""
    c = public()
    box = c["test"]
    if is_live(box["url"]):
        sys.exit("config/online.json's test project is the live one. Nothing served.")
    cfg = {"url": box["url"], "key": box["publishable_key"], "season": c.get("season", "nfl-2026"),
           "seasons": c.get("seasons") or [c.get("season", "nfl-2026")]}
    return f"// Served locally: {note}. web/config.js is not used.\nwindow.SS = {json.dumps(cfg)};\n"


def config_host(js):
    """The project host a config.js text points at (None if it names none)."""
    m = re.search(r'\burl"?\s*:\s*"([^"]+)"', js or "")
    return urllib.parse.urlparse(m.group(1)).hostname if m else None


def serve(web, port, bind="127.0.0.1"):
    """A local server for the web/ folder with /config.js swapped for the test project's. Returns the server; the
    caller runs serve_forever() (in a thread or not) and shuts it down."""
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    config = test_config_js().encode()

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path.split("?")[0] == "/config.js":
                self.send_response(200)
                self.send_header("Content-Type", "text/javascript")
                self.send_header("Content-Length", str(len(config)))
                self.end_headers()
                self.wfile.write(config)
                return
            return super().do_GET()

        def end_headers(self):
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, fmt, *args):
            pass

    return ThreadingHTTPServer((bind, port), partial(Handler, directory=web))
