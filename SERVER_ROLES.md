# Server roles: playtest server vs sandbox (from 5 Nov 2026 to 30 Nov)

Two Supabase projects. The names in the code did not change (renaming would touch the tests and the robot); only
what they are *for* did.

| Name in code | Role now | Used by |
|---|---|---|
| `test` (kxoeilcofkauqbwpoans) | **PLAYTEST SERVER.** Real testers, real accounts, a running league. Treat as production. | published site (`web/config.js`), the nightly robot (`--target test` in `.github/workflows/nightly.yml`) |
| `live` (snhxzlesvfaovchrmgse) | **SANDBOX.** Empty. Try anything here first. | `tools/sandbox_site.py`, and `tools/nightly.py --target live` run by hand |

## Rules until 30 Nov
1. Nothing reaches the playtest server until it has worked on the sandbox first (migrations, new adapters, new screens).
2. Pushing a change under `web/` to `main` republishes the site that testers use. Only push web changes that already
   worked on the sandbox site.
3. Don't change `web/config.js`, the nightly workflow's `--target`, or `config/online.json` in this period.
   `tests/test_web_static.py` already fails if `config.js` stops pointing at the playtest server.
4. Database changes: apply the migration to the sandbox, check it, then to the playtest server, in that order, with
   Justin's OK for the second step. Keep the two schemas identical.
5. Secret keys stay in `~/.config/sports-stocks/`; never in chat.

## Trying a change on the sandbox
```
python3 tools/sandbox_site.py        # site on http://localhost:8675, wired to the sandbox only
```
Sign-ups there are separate accounts from the playtest server's. The sandbox needs the same migrations, season upload
and auth/email settings as the playtest server to behave like it; set those up there before relying on it.

## 1 Dec decision
Justin is fine wiping data in December (leagues reset, players register once more). So there is no migration to plan:
- **Default:** keep the playtest server for ongoing use, reset its leagues and data, and keep the sandbox as the sandbox.
- **Or** switch `config.js` and the robot to the other project (clean start, no wipe needed). Either way it is a
  config change plus a reset, and testers re-register.
- Before real ads or paid features: licensed stats first (see the monetization note in `PROJECT_PLAN.md`).
