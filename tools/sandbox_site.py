#!/usr/bin/env python3
"""Opens the web site on THIS Mac only, wired to the TEST Supabase project (the one named "test" in config/online.json).

    python3 tools/sandbox_site.py            # http://localhost:8675

Why: since the 1 Dec 2026 switch the project named "live" is where friends play (web/config.js and the nightly robot
use it). The project named "test" is for trying changes. This serves web/ unchanged except that /config.js is swapped
for the test project's address, so nothing you click here can touch the friends' game. It refuses to start if that
address is ever the live project's. It does not edit web/config.js and publishes nothing. See SERVER_ROLES.md.
(The file keeps its old name so older notes still work.)
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import live_guard  # noqa: E402

WEB = os.path.join(ROOT, "web")
PORT = 8675


def sandbox_config():
    """The /config.js this site serves: the test project's (stops if it would be live's)."""
    return live_guard.test_config_js("tools/sandbox_site.py, the TEST project, never live")


if __name__ == "__main__":
    server = live_guard.serve(WEB, PORT)
    print(f"TEST site at http://localhost:{PORT}  (uses the test project, never the live one; Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)
