# Traded athletes: the market maker steps out at the new team's kickoff (27 Nov 2026)

Branch `mm-out-team-change` off GitHub's `main` (`ada58dc`). Built and tested offline only. **Nothing here has
touched a database.** It reaches the playtest server only when it is merged into `main` and pushed (the nightly robot
on GitHub runs `main`), and that needs Justin's OK (CEO Desk).

## The bug
The market maker is out of an athlete from his team's kickoff until the overnight update pays that game
(`private.mm_out` in `db/migrations/004_trading.sql`, `ledger.current_team_game` offline). Both read `athletes.team`.
That column changed only when a game was processed (`nightly.process_day` from the stat line; `robot_day` in 005/007
from the robot's copy). So during a traded athlete's **first** game for his new team the market maker stayed open at a
fair value that lagged the game, and anyone watching could buy or sell at the old price. 2026 NFL save:

| Athlete | Move | First game for new team | Market maker then (old rule / new rule) |
|---|---|---|---|
| Marvin Harrison Jr. | ARI to HOU | week 6, HOU at JAX | open / out |
| Kirk Cousins | LV to MIN | week 10, MIN at GB | open / out |
| Jacoby Brissett | ARI to BAL | week 10, LAC at BAL | open / out |

## The fix
Every overnight run, after the day's games are paid, read ESPN's 32 team rosters (injured reserve and suspended lists
included; 33 small downloads) and move each athlete to the team he is listed on (`nightly.sync_teams`). The robot makes
the same moves in the database (`robot.push_teams`: one update per moved athlete, only if the row is still on the old
team). **No SQL changes, no migration:** `mm_out` and `current_team_game` keep reading the one column, so online and
offline agree by construction (`tests/test_team_moves.py` fails if a later migration redefines `mm_out`).

Left as they are:
- **Anyone the market maker is out of right now.** Moving him would reopen him while a game he played in waits to be
  paid (a set-aside or stuck box score). He moves on the first run after that game is paid.
- Athletes on no roster (free agents, e.g. Daniel Jones and Aaron Rodgers today) or on two rosters (reported, never
  guessed).
- Replays (`--as-of`) and `--offline` runs: rosters are today's, not that day's. Teams follow the stat lines then.

A roster download that fails or looks wrong (wrong season, wrong team, under 40 players, not 32 teams) is reported and
skipped; it never stops a day's payouts.

## What it does not cover
- **A move between the last morning run and kickoff.** GitHub runs the robot at 4:30, 6:30, 9:30 and 12:30 Eastern;
  a same-day signing for a Sunday 1 p.m. game, or a Thursday-afternoon one for Thursday night, still gets the old
  rule. Rare in the NFL. The fuller answer is a robot run shortly before each kickoff window, which is a schedule
  change for later.
- **ESPN late to update a roster.** Same as today, no worse.
- **NBA/NHL** (branch `nba-nhl`, not on `main`): their adapters need a `team_rosters` too; until then the robot skips
  rosters for a feed without one.
- **Indexes** (branch `indexes`): if index membership is read live from `athletes.team`, a roster move now changes a
  team's index between updates. Today's index design closes the whole sport during games and re-weights at the
  update; the index build should read membership at the update, not live.

## Rollout (each step needs Justin's OK)
**Done 1 Dec 2026:** steps 1-3 shipped with the live switch (cherry-picked as `6c0547b` and `6a90d18`, so branch
`mm-out-team-change` is inside `main` under different hashes); the online check passed 2 of 2 on the test project.

1. Merge this branch's 7 files into the switch branch or `main` after the 1 Dec switch (no migration to number).
2. Database check: remove the skip line in `tests/test_online_team_moves.py` and run it. It uses the pretend season
   `zz-test`, and `tests/online.py` only reaches the **test** project (the playtest server until 30 Nov; the record
   after). After 1 Dec that is the safe place for it; before then it needs an explicit OK for the playtest server.
3. Then the robot on GitHub picks it up with the normal push to `main`.

Tests: `tests/test_team_moves.py` (12, offline). Offline suite with them: 70, all pass.
