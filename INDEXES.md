# Team and division indexes (design, 13 Nov 2026)

Justin asked on 13 Nov 2026 for indexes, for example a Cowboys index for all Cowboys players, or an NFC East index.
Status: **design only. Nothing is built yet.** Nothing ships before the friends' test ends on 30 Nov (SERVER_ROLES.md).

## What an index is in this game

An index is a single number that tracks how the listed athletes of a team, division or conference are doing. It also
comes with a **"Buy the index"** button that spreads a dollar amount evenly across those athletes in one go.

- **Members:** the listed athletes whose current team is in the group. In the 2026 NFL listing the Cowboys have 8
  (NFC East: 31). NBA and NHL teams have 2 to 7 each. A team index needs at least 4 members; a team with fewer gets
  only its division index.
- **Groups:** every team, plus every NFL division and conference, NBA division and conference, and NHL division and
  conference. These come from a small hand-written table (`config/divisions.json`). Ticker style: `DAL.X`, `NFCE.X`.
  One league holds several sports, so the Dallas Mavericks and Stars get their own (`DAL.NBA.X`, `DAL.NHL.X`, or
  short names chosen when it's built).
- **The number:** starts at 100 on the season's first day. Each day it moves by the average member's
  **total return** that day: (today's fair value + that day's dividend per share) ÷ yesterday's fair value. Each member
  counts equally. Dividends are included because they are most of the return in this game: the 2% weekly yield comes
  to about 36% over an NFL season. A price-only line is shown alongside it.
- **Trades and injuries:** an athlete who changes team leaves one index and joins the other from that day. Injured
  players stay in; their falling fair value pulls the index down, which is exactly what "how the Cowboys are doing"
  should show.

## Why it uses fair value and not trade prices

Fair value comes only from stats and is the same in every league. Trade prices move when someone buys. If the index
followed trade prices, a player could buy up the Cowboys to push the index up. With fair value nobody can push it,
and one index serves every league and the universal market.

## "Buy the index"

Enter an amount (e.g. $2,000). The game splits it equally across the members and places one ordinary market order for
each, in one go: all of them fill or none do. Shares are whole numbers, so each order rounds down. The confirm screen
shows each line, the total and the leftover cash before you agree. **Sell the index** does the reverse for the index's
members you hold.

You end up holding the actual athletes, so dividends, net worth, the soft cap and the order book all work as they do
now, with no new kind of holding to check. Your basket doesn't rebalance; the index does, every day. Over a season the
two drift apart a little. The index page says this in one line.

## What is not in it (and why)

**Index shares you hold as one line (like a real index fund).** This means a new kind of holding that pays the
members' weighted dividends, its own market maker and order book, and rules to stop anyone profiting from the gap
between the fund and its members. That's a large money change for little gain over the basket button. Revisit it only
if players say a portfolio of 30 lines is a pain. If so, the cheaper fix is grouping the Portfolio screen by index.

## How it would be built

1. `config/divisions.json`: team → division → conference, for the NFL, NBA and NHL.
2. Migration `009_indexes.sql`, read-only, storing nothing that isn't already there:
   - `public.index_groups`: id, sport, name, ticker, kind (team, division, conference), teams.
   - `index_list(p_season)`: each index with today's level, today's change and member count.
   - `index_history(p_index)`: one point a day, rebuilt from `fair_values` and `payouts` (like `account_history`).
   - Membership on a day: the athlete's team in his most recent `stat_lines` row up to that day, else
     `athletes.team`.
3. `buy_index(p_market, p_index, p_cents)` and `sell_index(p_market, p_index)`: call the existing order code once per
   member inside one transaction. This is the only part that touches money; it gets Opus medium and the same online
   tests as trading (cash adds up, buy-then-sell loses only the spread, a member in a game is skipped).
4. Screens: an **Indexes** tab on the Market screen (list with level and day change), an index page (chart, members,
   Buy/Sell the index).
5. Tests: index math against a hand calculation for one week of real Cowboys data, membership after a trade, the
   basket fills all or nothing.

Rollout follows SERVER_ROLES.md: sandbox first, then the playtest server with Justin's OK. Earliest is December,
once the 1 Dec reset is decided. It is a good fit for after Milestone 3 (NBA and NHL), since division indexes are most
interesting with three sports.

## Open choices (defaults in bold)

- Equal weight per athlete (**default**) or weight by fair value (stars count more, so the index mostly follows the QB).
- Team indexes for every team (**default, with at least 4 members**) or divisions and conferences only.
- A "Buy the index" minimum (**$500**) so the rounding leftover stays small.
