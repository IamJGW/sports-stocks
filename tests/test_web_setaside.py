"""The site's banner when a game is set aside (web/app.js banner()). The real app.js runs on test_web_screen_race's stub
page and stub database in JavaScriptCore, which ships with macOS. Nothing is sent. screen() also draws the morning
report for tests/test_setaside_real_sql.py."""
import json
import os
import re
import subprocess
import tempfile
import unittest

from test_web_screen_race import APP, HARNESS, JSC

STUBS = HARNESS.split("const screens = {")[0]
RUN = r"""
(async () => {
  await settle();
  const given = JSON.parse(readFile(arguments[1]));
  Object.assign(rows, given.rows);
  user = { id: "u1", email: "friend@example.com" };
  league = given.rows.markets[0];
  const Real = Date, now = Real.parse(given.now);
  globalThis.Date = class extends Real { constructor(...a) { a.length ? super(...a) : super(now); } static now() { return now; } };
  sb.rpc = async fn => ({ data: (given.rpc || {})[fn] || null, error: null });
  await banner();
  if (given.report) await report();
  print(JSON.stringify({ banner: els["#banner"].innerHTML, view: els["#view"].innerHTML }));
})().catch(e => print(JSON.stringify({ error: String(e) + " " + e.stack })));
"""


def screen(rows, now="2026-12-24T17:00:00Z", rpc=None, report=False):
    """{banner, view} as drawn at that moment for a league trading the NBA and NFL, from these table rows."""
    rows = {"markets": [{"id": "m1", "name": "L", "seasons": ["nba-2027", "nfl-2026"]}], **rows}
    with tempfile.TemporaryDirectory() as tmp:
        js, data = os.path.join(tmp, "h.js"), os.path.join(tmp, "d.json")
        with open(js, "w", encoding="utf-8") as f:
            f.write(STUBS + RUN)
        with open(data, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "now": now, "rpc": rpc, "report": report}, f)
        run = subprocess.run([JSC, js, "--", APP, data], capture_output=True, text=True, timeout=60)
    if not run.stdout.strip():
        raise AssertionError(f"the harness printed nothing: {run.stderr}")
    out = json.loads(run.stdout.strip().splitlines()[-1])
    if "error" in out:
        raise AssertionError(out["error"])
    return {k: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", v)).strip() for k, v in out.items()}


def game(gid="a", aside=True, **kw):
    return {"id": gid, "status": "STATUS_FINAL", "season_id": "nba-2027", "day": "2026-12-23", "home": "NY",
            "away": "UTAH", "set_aside_at": "2026-12-24T15:00:00+00:00" if aside else None, **kw}


@unittest.skipUnless(os.path.exists(JSC), "needs JavaScriptCore (macOS)")
class SetAsideBanner(unittest.TestCase):
    def banner(self, games, reason=None, **kw):
        return screen({"games": games, "robot_status": [{"stop_reason": None}, {"stop_reason": reason}]}, **kw)["banner"]

    def test_only_a_set_aside_game_is_left(self):
        text = self.banner([game()])
        self.assertIn("One game hasn't paid yet: UTAH at NY (Dec 23).", text)
        self.assertIn("the market maker is out for those two teams and the NBA indexes", text)
        self.assertNotIn("hasn't run", text)

    def test_several(self):
        text = self.banner([game(), game("b", home="BKN", away="SA", day="2026-12-25"), game("c", home="X", away="Y",
                            season_id="nfl-2026")], now="2026-12-26T17:00:00Z")
        self.assertIn("3 games haven't paid yet: UTAH at NY (Dec 23), SA at BKN (Dec 25), Y at X (Dec 23).", text)
        self.assertIn("NBA and NFL indexes", text)

    def test_any_other_late_game_or_a_stop_still_says_delayed(self):
        self.assertIn("The overnight update hasn't run yet.", self.banner([game(), game("b", aside=False)]))
        self.assertIn("The overnight update hasn't run yet.", self.banner([game(aside=False)]))
        self.assertIn("Overnight update delayed. It broke.", self.banner([game()], reason="It broke."))
        self.assertIn("Overnight update delayed. It broke.", self.banner([game(aside=False)], reason="It broke."))

    def test_no_banner(self):
        self.assertEqual(self.banner([]), "")
        self.assertEqual(self.banner([game(status="STATUS_POSTPONED")]), "")
        self.assertEqual(self.banner([game()], now="2026-12-24T14:00:00Z"), "")    # 9 a.m. Eastern, as before


if __name__ == "__main__":
    unittest.main()
