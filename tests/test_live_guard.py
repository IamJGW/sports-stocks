"""Since 1 Dec 2026 friends play on the project named "live". Every tool or test that could write there refuses unless
the command says so out loud, and the browser flows and the local test site never use it. These tests run offline:
the tools are started with no Supabase keys, a home folder with no key files, and a proxy that goes nowhere, so even a
broken guard could not reach the internet. A refusal must happen before any of that matters."""
import http.server
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from functools import partial

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import live_guard  # noqa: E402

PUBLIC = json.load(open(os.path.join(ROOT, "config", "online.json")))
LIVE_HOST = live_guard.host("live")
TEST_HOST = live_guard.host("test")


def offline_run(*cmd):
    """Run a tool with no way to reach any project: no keys in the environment, an empty home, a dead proxy."""
    home = tempfile.mkdtemp()
    env = {k: v for k, v in os.environ.items() if "SUPABASE" not in k and not k.lower().endswith("_proxy")}
    env.update(HOME=home, https_proxy="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
               http_proxy="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9")
    return subprocess.run([sys.executable, *cmd], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


def fetch(url):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=10) as r:
        return r.read().decode()


def background(server):
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}/"


class TheGuard(unittest.TestCase):
    def test_knows_the_two_projects_apart(self):
        self.assertNotEqual(LIVE_HOST, TEST_HOST)
        self.assertTrue(live_guard.is_live(PUBLIC["live"]["url"]))
        self.assertTrue(live_guard.is_live(LIVE_HOST))
        self.assertTrue(live_guard.is_live(PUBLIC["live"]["url"] + "/rest/v1/markets"))
        self.assertFalse(live_guard.is_live(PUBLIC["test"]["url"]))
        self.assertFalse(live_guard.is_live("http://127.0.0.1:8671/"))

    def test_published_config_is_live_so_it_is_never_served_by_tests(self):
        with open(os.path.join(ROOT, "web", "config.js")) as f:
            self.assertEqual(live_guard.config_host(f.read()), LIVE_HOST)

    def test_test_config_points_at_test(self):
        js = live_guard.test_config_js()
        self.assertEqual(live_guard.config_host(js), TEST_HOST)
        self.assertNotIn(LIVE_HOST, js)
        self.assertIn(PUBLIC["test"]["publishable_key"], js)
        self.assertNotIn(PUBLIC["live"]["publishable_key"], js)
        self.assertNotRegex(js, r"sb_secret_|service_role")

    def test_require_stops_live_without_the_flag(self):
        with self.assertRaises(SystemExit) as e:
            live_guard.require("live", False, "a tool")
        self.assertIn("--yes-live", str(e.exception))
        live_guard.require("live", True, "a tool")
        live_guard.require("test", False, "a tool")


class LocalSites(unittest.TestCase):
    def test_served_site_swaps_config_for_test(self):
        server = live_guard.serve(os.path.join(ROOT, "web"), 0)
        try:
            base = background(server)
            js = fetch(base + "config.js?v=1")
            self.assertEqual(live_guard.config_host(js), TEST_HOST)
            self.assertIn("<", fetch(base + "index.html"))   # the rest of web/ as it is
        finally:
            server.shutdown()
            server.server_close()

    def test_sandbox_site_uses_test(self):
        from tools import sandbox_site
        self.assertEqual(live_guard.config_host(sandbox_site.sandbox_config()), TEST_HOST)


def load_flows():
    spec = importlib.util.spec_from_file_location("flows_under_test", os.path.join(ROOT, "tests", "browser", "flows.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BrowserFlows(unittest.TestCase):
    def test_refuses_the_public_site(self):
        r = offline_run("tests/browser/flows.py", "--target", "live")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Refused", r.stderr)
        self.assertNotIn("flows passed", r.stdout)

    def test_refuses_a_page_wired_to_live(self):
        flows = load_flows()
        raw = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(http.server.SimpleHTTPRequestHandler,
                                                                        directory=os.path.join(ROOT, "web")))
        old = urllib.request.urlopen
        urllib.request.urlopen = lambda url, timeout=None: urllib.request.build_opener(
            urllib.request.ProxyHandler({})).open(url, timeout=timeout)
        try:
            base = background(raw)   # web/ as published: config.js points at live
            with self.assertRaises(SystemExit) as e:
                flows.check_served(base)
            self.assertIn("Refused", str(e.exception))
            guarded = live_guard.serve(os.path.join(ROOT, "web"), 0)
            try:
                self.assertEqual(flows.check_served(background(guarded)), TEST_HOST)
            finally:
                guarded.shutdown()
                guarded.server_close()
        finally:
            urllib.request.urlopen = old
            raw.shutdown()
            raw.server_close()

    def test_blocks_live_inside_chrome(self):
        with open(os.path.join(ROOT, "tests", "browser", "flows.py")) as f:
            self.assertIn("Network.setBlockedURLs", f.read())


class ToolsRefuseLive(unittest.TestCase):
    def refused(self, *cmd, word="--yes-live"):
        r = offline_run(*cmd)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("Refused", r.stderr)
        self.assertIn(word, r.stderr)
        self.assertNotIn("Supabase said", r.stdout + r.stderr)   # it stopped before trying to connect

    def test_nightly_online_needs_a_target(self):
        self.refused("tools/nightly.py", "--online", "--quiet", word="--target")
        self.refused("tools/nightly.py", "--online", "--set-aside", "123", "--reason", "x", word="--target")

    def test_db_push_on_live(self):
        self.refused("tools/db.py", "live", "push")

    def test_db_reset_on_live(self):
        r = offline_run("tools/db.py", "live", "reset", "--yes-live")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("test project", r.stderr)

    def test_upload_season_on_live(self):
        self.refused("tools/upload_season.py", "live")
        self.refused("tools/upload_season.py", "live", "--refresh")

    def test_index_reweight_on_live(self):
        self.refused("tools/index_reweight.py", "live")

    def test_auth_setup_on_live(self):
        r = offline_run("tools/auth_setup.py", "live")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("--yes-live", r.stderr)

    def test_scheduled_robot_line_unchanged(self):
        """The GitHub robot keeps running on live, exactly as before: it names its target."""
        with open(os.path.join(ROOT, ".github", "workflows", "nightly.yml")) as f:
            self.assertIn("python3 tools/nightly.py --online --target live --quiet", f.read())


if __name__ == "__main__":
    unittest.main()
