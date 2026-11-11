# The universal market, and fair-value net worth (8 Nov 2026)

Justin asked on 8 Nov for four changes, sandbox first:

1. A chart of each player's account value over time (Portfolio).
2. Net worth counted at **fair value**, with the "sell now" value shown separately.
3. On each athlete's page, next week's projected dividend and how his price would move.
4. Keep leagues, and add **one universal market** everyone can join: less starting cash, no end date. Once it is well
   populated, its prices become the price source everywhere instead of the formula.

Items 1 to 3, and the universal market itself, are built (migration `db/migrations/008_universal_fair_worth.sql` and
`web/`). Item 4's last part (prices from the universal market) is **not built**: it's the design question below.

## What 008 does

- **Net worth** = cash + shares × fair value, in `my_account`, `leaderboard` and the overnight report (which adds up the
  same `private.holdings`). `sell_now_cents` / `sell_cents` keep the old figure. This doesn't open a "pump" exploit,
  because fair value comes from stats, not trades: buying above fair value lowers your net worth.
- **Account value history**: `account_history(market)` rebuilds each Eastern day from final rows (trades, dividends,
  fair_values). Nothing new is stored, so old leagues have history from day one. Today's point equals net worth.
- **Universal market**: a `markets` row with `kind = 'universal'`, $10,000 to start (a league: $100,000), no player
  cap, `ends_on = 9999-12-31` (so every date check works unchanged), every real season (a trigger adds new uploads;
  the tests' pretend `TEST` season never joins). Joined with `join_universal(name)`; the Leagues screen reads
  `universal_market()` before you're in. The robot pays, sweeps and checks it like any league, with no code change.
- **Next 7 days** (web only): the projected dividend is fair value × weekly yield × weeks ÷ games per game. The price
  outcomes use the overnight blend `new = (old × (K + n) + points) ÷ (K + n + games)`: score your projection and the
  price holds; each point above or below moves it a set amount.

## Rollout

1. Sandbox: **done 8 Nov.** 008 applied (the sandbox already had 001-007 and the NFL season). Every money check passed
   on the real database with two fake users (`sandbox01/02@example.com`, "Sandbox A/B"), in the universal market and
   in a league (`check_league` clean). The site at `python3 tools/sandbox_site.py` showed Portfolio, an athlete's next 7
   days, Leagues and the standings with no console errors. Not yet seen: a history chart with more than one day (the
   sandbox's nightly update doesn't run) and the overnight report's net worth.
2. Playtest server (needs Justin's OK, per SERVER_ROLES.md): `tools/db.py test push`, then push `web/` to `main`.
   **The web change needs 008 on the server first**: the Portfolio calls `account_history` and reads
   `net_worth_cents` from `my_account`. Push the database first, then the site.
   **Branch:** this work sits uncommitted on `nba-nhl`, after migration 007 (kickoff record time). The playtest server
   already has 007 (checked 8 Nov), even though `main` doesn't have the file yet.
   Until 008 is on the playtest server, `test_online_market_list` skips with "held on this branch": a file only on a
   work branch is held on purpose. Once `main` has 008 the test fails until the server has it too: that is the tripwire.
   `web/app.js` also holds the earlier, uncommitted athlete price/dividend charts (7 Nov); they ship together.
3. The leaderboard order of the running playtest league changes the moment 008 lands (fair value instead of sell
   now). Tell the testers in a line.

## Open questions (decide before they bite)

- **Season rollover (before Feb 2027):** athletes belong to one season (`nfl-2026:…`). A market with no end will still
  hold NFL 2026 shares after the Super Bowl, valued at a fair value that no longer pays. Options: (a) at season end,
  pay holders out at the final fair value and delist; (b) carry each athlete into the next season's listing at his
  new start price. (b) fits "no end date" better. Needs a design pass (Opus high).
- **Prices from the universal market:** when to switch, and how. A suggested gate: on most days, at least ~50 active
  traders and trades in most listed athletes each week. Method: blend each athlete's formula fair value with a
  time-weighted average of universal trade prices (say 7 days), and raise the market's weight as volume grows, rather
  than a hard switch. Once prices come from trades, net worth at "fair value" could be pumped. So the pricing input has
  to be a slow average, and the market maker gets thinner (Milestone 6 in PROJECT_PLAN.md).
- **Several accounts per person:** a free $10,000 per sign-up invites farming the universal market. That's fine while
  it's friends; it's a Milestone 6 item before it opens to strangers.
- **Leaderboard size:** the universal leaderboard lists everyone. Show the top 100 plus you once it passes ~200.
