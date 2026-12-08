"""A slow screen must not draw over a newer one. A friend opens a join link and signs in: the Market screen's league read
answers after the Leagues screen has drawn, and "Join or create a league first" replaced the join form.

The real web/app.js runs on a stub page and stub database in JavaScriptCore, which ships with macOS. Nothing is sent."""
import json
import os
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "web", "app.js")
JSC = "/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"

HARNESS = r"""
const els = {};
const el = () => ({ innerHTML: "", textContent: "", value: "", dataset: {}, classList: { add() {}, remove() {}, toggle() {} } });
globalThis.document = { querySelector: s => els[s] || (els[s] = el()), querySelectorAll: () => [], body: el(), addEventListener() {} };
globalThis.window = { addEventListener() {}, scrollTo() {} };
globalThis.location = { hash: "", search: "?join=ABC123", origin: "", pathname: "/" };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.URLSearchParams = class { constructor(s) { this.s = s; } get(k) { const m = this.s.match(new RegExp(k + "=([^&]*)")); return m && m[1]; } };
globalThis.clearInterval = () => {};
globalThis.applyTheme = () => {};
globalThis.SS = { url: "", key: "", season: "nfl-2026" };

// Reads of a held table wait until the test answers them; everything else answers at once with no rows.
const rows = {}, held = {};
const from = table => {
  const req = { then(ok, bad) {
    const answer = () => ({ data: rows[table] || [], error: null });
    const p = held[table] ? new Promise(done => held[table].push(() => done(answer()))) : Promise.resolve(answer());
    return p.then(ok, bad);
  } };
  for (const m of ["select", "eq", "in", "order", "lt", "is", "limit"]) req[m] = () => req;
  return req;
};
globalThis.supabase = { createClient: () => ({ from, rpc: async () => ({ data: null, error: null }),
  auth: { getSession: async () => ({ data: { session: null } }) } }) };

load(arguments[0]);

const settle = async () => { for (let i = 0; i < 50; i++) await null; };
const screens = {
  market: () => market(), athlete: () => athlete("XYZ"), portfolio: () => portfolio(),
  leaguePage: () => leaguePage(), report: () => report(),
};

(async () => {
  await settle();
  user = { id: "u1", email: "friend@example.com" };
  const view = els["#view"], out = {};
  for (const [name, screen] of Object.entries(screens)) {
    // The older screen asks for the leagues and waits; the Leagues screen asks later and is answered first.
    held.markets = [];
    const older = screen(); await settle();
    const newer = leagues(); await settle();
    held.markets[1](); await newer;
    const drawn = view.innerHTML;
    held.markets[0](); await older;
    out[name] = { joinFormDrawn: drawn.includes('id="jc"'), kept: view.innerHTML === drawn };
    // With nothing newer, a player in no league is still told to join one.
    delete held.markets;
    view.innerHTML = "";
    await screen();
    out[name].alone = view.innerHTML.includes("Join or create a league first");
  }
  // The athlete screen waits a second time, for the athlete list.
  rows.markets = [{ id: "m1", name: "L", seasons: ["nfl-2026"] }];
  held.athletes = [];
  const older = athlete("XYZ"); await settle();
  view.innerHTML = "newer screen"; token++;
  held.athletes[0](); await older;
  out.athleteList = { kept: view.innerHTML === "newer screen" };
  print(JSON.stringify(out));
})().catch(e => print(JSON.stringify({ error: String(e) + " " + e.stack })));
"""

SCREENS = ("market", "athlete", "portfolio", "leaguePage", "report")


@unittest.skipUnless(os.path.exists(JSC), "needs JavaScriptCore (macOS)")
class ScreenRace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "harness.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(HARNESS)
            run = subprocess.run([JSC, path, "--", APP], capture_output=True, text=True, timeout=60)
        if not run.stdout.strip():
            raise AssertionError(f"the harness printed nothing: {run.stderr}")
        cls.out = json.loads(run.stdout.strip().splitlines()[-1])
        if "error" in cls.out:
            raise AssertionError(cls.out["error"])

    def test_a_slow_screen_leaves_the_join_form_alone(self):
        for name in SCREENS:
            with self.subTest(screen=name):
                self.assertTrue(self.out[name]["joinFormDrawn"])
                self.assertTrue(self.out[name]["kept"], f"{name} drew over the join form")

    def test_with_no_league_each_screen_still_says_so(self):
        for name in SCREENS:
            with self.subTest(screen=name):
                self.assertTrue(self.out[name]["alone"])

    def test_a_slow_athlete_list_leaves_the_newer_screen_alone(self):
        self.assertTrue(self.out["athleteList"]["kept"])


if __name__ == "__main__":
    unittest.main()
