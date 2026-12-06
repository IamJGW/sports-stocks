# Server roles: live is the friends' game, test is for trying things (since 1 Dec 2026)

Two Supabase projects. Since the 1 Dec 2026 switch:

| Name in code | Role now | Used by |
|---|---|---|
| `live` (snhxzlesvfaovchrmgse) | **FRIENDS' GAME.** Real players, real accounts, running leagues. Production. | published site (`web/config.js`), the nightly robot (`--target live` in `.github/workflows/nightly.yml`) |
| `test` (kxoeilcofkauqbwpoans) | **TEST.** Try changes here first. Keeps the friends' old test league as a record. | `tests/run.py` online tests (`tests/online.py`), `tests/browser/flows.py`, `tools/sandbox_site.py` |

## Rules
1. Nothing reaches live until it has worked on test first (migrations, new adapters, new screens).
2. Pushing a change under `web/` to `main` republishes the site friends use. Only push web changes that already worked
   on the local test site.
3. `tests/test_web_static.py` fails if `web/config.js` stops pointing at live.
4. Database changes: apply the migration to test, check it, then to live, in that order, with Justin's OK for the
   second step. Keep the two schemas identical.
5. Secret keys stay in `~/.config/sports-stocks/`; never in chat.

## What keeps tools off live (tools/live_guard.py, checked offline by tests/test_live_guard.py)
- Writing tools refuse live without `--yes-live`: `tools/db.py live push`, `tools/upload_season.py live` (not with
  `--check`), `tools/index_reweight.py live` (not with `--dry-run`), `tools/auth_setup.py live`.
- `tools/nightly.py --online` refuses unless `--target test` or `--target live` is given. The GitHub robot already says
  `--target live`, so it runs as before. The Mac's morning job (`tools/morning.sh`) runs the offline save only.
- `tests/browser/flows.py` serves `web/` with `/config.js` swapped for the test project, refuses to start if the page
  would use live, and blocks live's address inside Chrome. `--target live` (the public site) is refused.
- `tests/online.py` only uses keys whose project matches the test address, and holds every online test while a
  protected league ends soon.
- Read-only tools may read live: `tools/index_check.py live`, `tools/db.py live status`, `tools/hand_check.py --target live`.

## Trying a change locally
```
python3 tools/sandbox_site.py        # site on http://localhost:8675, wired to the test project only
```
(The file keeps its old name.) Sign-ups there are test-project accounts, separate from the friends'.

## History
From 5 to 30 Nov the roles were the other way round: `test` was the playtest server friends used and `live` was an
empty sandbox. On 1 Dec the site and the robot switched to `live` (commit 3796fba).
