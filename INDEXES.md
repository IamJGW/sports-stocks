# Team, division and conference indexes as index funds (design, 27 Nov 2026)

On 27 Nov 2026 Justin asked for this: "When buying an index I don't want players to actually be buying each individual
share included just in a basket way. I want them to buy the index which moves with the underlying players."

This replaces the 13 Nov basket design. **Decided 27 Nov: Justin said yes to all four recommendations below**
(close a sport's indexes during any of its games; 4% spread; dividends in cash per game; equal weight, reset nightly).
**Built 1 Dec 2026** (Justin, 1 Dec: "Can we also add the indexes that we had worked on?"): see "As built" below.
Simulation: `research/index_fund_sim.py`. Its 27 Nov output is in `research/INDEX_FUND_SIM_RESULTS.md`.

## Weighting changed the same evening: fair value, capped at 25% (013, 1 Dec 2026)

Justin, 1 Dec, after asking whether stars should count more like the S&P: "Let's do that middle option you laid out
similar to QQQ and add just those flags for if an index is drifting outside of the usual range." Replaces decision 4
(equal weight) before anyone held a unit.

- **Rule:** at every update each member's share of a unit's value follows his fair value; nobody is above 25%
  (`config/divisions.json` `max_weight`); a capped member's excess goes to the others in proportion, until nobody is
  over. Fewer than 4 members: equal. Listing still starts equal; the first update reweights. `engine/indexes.shares`;
  `013_index_weights_capped.sql` replaces only the robot's SQL check (four conditions that admit exactly these weights).
- **Farm check rerun** (`research/index_fund_sim.py`, now `--weighting capped` by default; NFL save to 30 Nov, 4%):
  every strategy possible under the rules beats fair by $0.00 or less, as with equal weight. Hold all season: -$6,309
  (the spread), same as equal. Only "stale price if units stayed open during games" makes money (+$19,789), and the
  closing rule prevents it. News before kickoff: 35 index-days worth $5,180 (equal: 45, $5,893).
- **What it changes:** on the Mac save (4-5 athletes a team) team indexes stay near equal, with stars at the 25% cap
  (Stroud and Collins in the Texans). Divisions and conferences lean to stars: Mahomes is 12% of the AFC West (equal
  6.2%). Texans example: $97.17 and $1.344 on 18 Oct as before; from Harrison's arrival $95.54 (equal $95.33).
- **Reweighted at once on live (1 Dec, ~21:45 UTC, Justin: "Can we just go ahead and update them now?"):**
  `tools/index_reweight.py` wrote one index_updates row per index with day null (a reweight between updates, NAV
  unchanged, all 109 still $100) and capped weights from that evening's fair values, after the database's own check
  accepted them, in one transaction under the robot's lock. Otherwise the NFL indexes would have kept listing weights
  until Friday 4 Dec. `tools/index_check.py` treats a day-null update as a reweight (NAV must not move).
- **Tickers end in the sport (014, same evening):** HOU.X was both the Texans and the Rockets, and the site opened the
  first it found (Justin: clicking the Texans opened the Rockets). Now HOU.NFL, HOU.NBA, EAST.NHL. Renamed in place;
  trades and weights use ids. Still open: next season's indexes (nfl-2027) will reuse HOU.NFL, and the universal
  market trades every season, so a season-end plan must retire or rename the old ones (the same holds for athletes).
- **Drift flags:** a unit value outside $25-$400 (`watch_nav`) is flagged, never changed: a line in the robot's log
  and a warning on the GitHub run (`engine/robot.index_watch`), `outside_usual_range` in the report's index lines, and
  `tools/index_check.py live --watch`, which the daily games cycle runs and posts to the CEO Desk as a flag. Splits
  were not built: each season's indexes start fresh at $100, and on the save 12 weeks ranged $65.92-$164.96.

## As built (1 Dec 2026)

- **Migration `012_index_units.sql`** (not 009: the basket 009 never shipped, 010 and 011 were taken, and a new name
  means no database can mistake it for the old file). Each index is a row in `athletes` with `index_group` set,
  ticker `CODE.SPORT` (HOU.NFL; `.X` until 014, the same evening), team `INDEX`, start $100, `step_shares` = $5,000 x members at listing / $100. `index_updates`
  (one row per index per update: NAV, members) and `index_weights` (shares per unit) are final rows.
  `payouts` may now point at an index row instead of a stat line (a trigger keeps the rule for athletes).
- **Which indexes:** NFL, NBA and NHL, every conference and division with members and every team with 4+ listed
  athletes (`robot_list_indexes`, run by the migration and at the start of every robot run). NBA and NHL Atlantic
  division code is `ATC` so no ticker equals a team's.
- **Closed:** `private.mm_out` for an index row = any kicked-off, unprocessed game of its season (set-aside games
  count, postponed and cancelled don't).
- **Robot:** `engine/indexes.py` does the update in Python; `robot_index_day` runs 010's `robot_day` unchanged, then
  rechecks every index's NAV, unit payouts and new weights in SQL and refuses the whole day on any mismatch. Each
  update uses the weights held since the last one, for its NAV and its dividends (a set-aside game paid late uses the
  current weights). An athlete moved by the roster check changes index at the next update.
- **Checks:** `tests/test_index_units.py` (hand cases; every NFL index of the Mac save against the sim, NAV gap 0,
  dividends within 1e-15; the Texans example), `tests/test_online_index_units.py` (TEST project: one holding, closed
  during any game of the sport, overnight fill at the new NAV, a member joining, unit dividends to the cent, refusals),
  browser flow B18, and `tools/index_check.py test|live` (read-only recheck of every update and unit dividend).
- **Site:** Market has Athletes / Indexes; an index page shows NAV, what a unit holds, its dividends and the usual
  buy/sell box in units; Portfolio, the League holdings and the Report show units; rules section `#indexes`.
- **Not done:** the offline Mac engine (`nightly.py`) has no indexes (the save is only the sim's reference now).
  Index units count as holdings for badges like Spread the Risk and Big Bet.

## Short answer

- **A player buys index units, like shares of VOO or QQQ.** Each unit is one holding on its own line, with its own
  price. That price is the index level in dollars: it starts at $100 and moves with the members' fair values. Units
  pay their members' dividends in cash, game by game, to whoever held them at kickoff.
- **The market maker sells units the same way it sells athletes**, using the same price formula (fair value, lean,
  spread). The unit's "fair value" is its NAV, and it has its own holdings count. Buying units does not move any
  member's price. The game has no fixed share count, so there is nothing that has to "back" a unit. The market maker
  already sells athlete shares it doesn't own.
- **Units trade only between games.** Every index of a sport closes at the first kickoff of any game in that sport.
  It reopens at the overnight update that processes that game. A unit's price therefore never lags a result.
- **The simulation could not farm it.** Ten strategies were run on the 2026 NFL season so far (36 overnight updates,
  30 indexes). Each one beat fair value by $0.00 or less. The only things that make money are a stale price (which
  needs the unit open during games, and the closing rule prevents that) and knowing the group re-check in advance
  (which needs the narrower closing rule).

## Worked example: 10 units of the Texans index (real numbers from the 2026 save)

The spread is 4%, the same as on athletes. The market maker starts with no Texans units sold.

| When | What happens | Unit price (NAV) | Your cash |
|---|---|---:|---:|
| Thu 15 Oct, morning | Buy 10 units at NAV + 2% (half the spread) | $100.91 | −$1,029.54 |
| Sun 18 Oct, kickoff | You hold 10 units when the Texans kick off | | |
| Mon 19 Oct, overnight | That game's dividends: $1.344 per unit. Members' fair values fall. | $97.17 | +$13.44 |
| Mon 19 Oct, overnight | Marvin Harrison Jr. played his first game for Houston, so he joins. Each of the 5 members is reset to $19.43 of the unit. | $97.17 (no change) | |
| Tue 20 Oct, overnight | Weekly group re-check (the index was closed for Monday night) | $95.33 | |
| Sun 25 Oct game, paid overnight | Dividends: $1.066 per unit | $91.24 | +$10.66 |
| Thu 29 Oct, morning | Sell 10 units at NAV − 2% | $91.52 | +$897.12 |

Net: −$108.32 on $1,029.54. The Texans' fair values fell 9.3%. Dividends returned 2.3%, and the spread cost about 4%.
Harrison's arrival changed what each unit holds, not what it is worth. On 19 Oct a unit held 0.48 Montgomery,
1.13 Mills, 0.36 Collins, 0.24 Stroud and 0.70 Harrison shares. That is $19.43 of each, $97.17 in all.

## Four decisions for Justin

1. **When units trade.** *Recommended:* every index of a sport closes at the first kickoff of any game in that sport,
   until that game is processed overnight. For the NFL, that means indexes trade Tuesday to Thursday evening, Friday
   to Sunday kickoff, and Monday daytime. For the NBA and NHL, they trade most days until the first evening game.
   *Alternative:* close an index only while its own members' teams play. It is open more often. The catch: someone
   who works out the Monday night group re-check from Sunday's box scores could make up to $3,740 at a 1% spread
   (at 4%, $0). That is with perfect knowledge, and partly from athletes whose listed team was out of date in
   week 1. The recommended rule makes that $0 at any spread, and it is one sentence to explain.
2. **Spread on units.** *Recommended:* 4%, the same as athletes. Then a unit costs the same to trade as its basket,
   and there is no new edge to watch. *Alternative:* 2%, which is closer to a real ETF (cheaper than its stocks). The
   one cost is news known before kickoff. If a member is ruled out, selling the unit early saves money. In this data
   that is worth $5,893 at 4% and $23,638 at 2%, over all 30 indexes, at $10,000 each time. The same news on the
   athletes themselves is already worth $165,689 (see "Found in passing"). The spread can be changed later without
   a jump.
3. **Dividends.** *Recommended:* paid in cash game by game, to whoever held the unit at that game's kickoff. That is
   the athletes' rule, and the dividend per unit is the member's shares per unit times his per-share dividend.
   *Alternative:* roll dividends into the unit's price, the way an accumulating fund does. The build is simpler,
   but players never see "you were paid", and the unit's chart jumps on game nights.
4. **Weighting.** *Recommended:* equal weight, reset at every overnight update. Every member counts the same. This
   is what today's index numbers already do, so the charts stay as they are. *Alternative:* weight by fair value
   (one share of each member per unit, like the Dow). That needs no resets, but the star counts most: Stroud would
   be over a third of the Texans index (37% on 19 Oct).

**Answered 27 Nov: yes to all four.** The basket version on the sandbox stays unshipped.

## How real index funds work (sources at the end)

1. **NAV, shares and price.** An index is a number: the members' total value divided by a *divisor*. A fund is a
   pool. Its NAV per share is (assets − liabilities) ÷ shares outstanding, worked out once a day at the close. The
   fund's share price trades all day on an exchange, and it can sit slightly above NAV (a premium) or below it (a
   discount). Under Rule 6c-11, an ETF posts every day: its holdings, the previous day's NAV, market price and
   premium or discount, a history of premiums and discounts, and the median bid-ask spread over 30 days. If the
   premium or discount stays above 2% for more than seven trading days in a row, it must say so and say why.
2. **Creation and redemption.** Only *authorized participants* (large broker-dealers) can create or redeem shares,
   and only in big blocks (creation units), usually in kind: a basket of the stocks plus a little cash. If shares
   trade above NAV, an AP buys the stocks, turns them into new shares and sells those. If shares trade below NAV, the
   AP buys shares and redeems them for stocks. This arbitrage keeps the price near NAV. Ordinary investors only buy
   and sell shares on the exchange. Vanguard's own wording: ETF shares can't be redeemed with the fund "other than in
   very large aggregations". The old requirement to publish an intraday indicative value was dropped by Rule 6c-11.
3. **Weighting.** VOO tracks the S&P 500, which is weighted by float-adjusted market cap (price × shares the public
   can trade). It mostly adjusts itself as prices move. QQQ tracks the Nasdaq-100, which uses *modified* market cap.
   At the quarterly rebalance (March, June, September) and the annual December reconstitution: if any company is
   over 24%, every company is cut to 20% or less. Then, if the companies over 4.5% add up to 48% or more, that group
   is cut to 40% (Nasdaq methodology, the version in force from 1 May 2026).
4. **Changing members.** When a stock joins or leaves, the divisor is changed so that the index level is the same
   just before and just after. The level moves only with prices, never because of the change itself.
5. **Dividends.** The fund collects its stocks' dividends, holds them as cash and pays them out on a schedule (VOO:
   quarterly). On the ex-dividend date the price drops by about the payout, so buying just before that date gains
   nothing. QQQ was a unit investment trust from 1999. A UIT can't reinvest the dividends it holds, which left cash
   sitting idle. Shareholders voted in December 2025 to make it an ordinary open-end ETF, and it started trading as
   one on 22 Dec 2025, with its fee cut from 0.20% to 0.18%.
6. **Fees and tracking.** The expense ratio comes out of NAV a little each day (VOO 0.03%). Tracking error is how far
   the fund drifts from its index, because of fees, cash and trading costs.
7. **Closed or stale members.** If a member's market is shut, the ETF keeps trading and its price runs ahead of a
   stale NAV. Mutual funds use *forward pricing*: an order fills at the next NAV calculated, never the last one.
   Late trading (orders after 4 pm filled at that day's NAV) is illegal. Time-zone arbitrage (buying US funds of
   Asian stocks at prices that closed hours earlier) is why funds must use fair-value pricing.

## The game version: keep, adapt or drop

| ETF idea | Game rule | Why |
|---|---|---|
| NAV | **Adapt.** NAV = sum of (member shares per unit × member fair value). It is set only by the overnight update. | Fair value can't be pushed by trading, and it is the same in every league. Market prices can be pumped: anyone can lean a member's price up by buying. |
| Index level vs fund price | **Keep, merged.** The unit's NAV *is* the index level in dollars ($100 at the start). The chart shows NAV and NAV with dividends. | No fees and no cash mean tracking error is zero, by construction. |
| Premium, discount, spread | **Adapt.** The market maker's unit price = NAV × lean × (1 ± spread/2), like an athlete's. The lean is the premium or discount, shown as for athletes. | The same formula and code, already tested to the cent. |
| Creation and redemption, APs | **Drop.** Nobody can swap units for member shares. The market maker is the only maker of units. | With no swap, there is no arbitrage between a unit and its basket. The sim's pump tests below show it. |
| Backing (the fund owns its stocks) | **Drop.** Units are not backed by member shares, and unit trades never change any member's holdings count. | The market maker already sells shares it doesn't own, with no fixed supply. Backing would add fractional holdings to member prices and let index buying lean those prices. |
| Soft cap | **Adapt.** Units have their own lean: 1% per (dollars per step × members at the start). The Texans index (4 members at the start) is $20,000 per step; the NFC (62) is $310,000. | $X of units leans the unit price as much as $X spread over the members leans theirs. The basket and the unit cost the same to build. |
| Cap weighting / Nasdaq caps | **Adapt** to equal weight, reset at every update (decision 4). | The game has no share count, so "size" could only mean price. Price weighting is the Dow's method, and it would make the star dominate. |
| Divisor on member changes | **Keep, as the reset.** Members change only at an overnight update, and the reset keeps NAV the same. | Sim: the largest NAV change caused by a reset is $1.6e-13 per unit. |
| Dividends held and paid quarterly | **Drop** for game-by-game pass-through (decision 3). | A quarterly date would be a known payday, and someone could buy just before it. Paying per game at kickoff is the athletes' tested rule. Game prices don't drop at a payout, so there is no ex-date to copy. |
| Expense ratio | **Drop.** | The market maker needs no income. A fee would be a hidden tax. |
| Intraday indicative value | **Drop.** | NAV only changes overnight. The page shows "as of this morning's update". |
| Stale prices, forward pricing | **Keep the idea.** Closed from the first kickoff of the sport until the update (decision 1). A limit order placed while closed waits and can fill after the update, at the new price, as athletes' orders do today. | It is forward pricing using the order book's existing sleep and sweep. The update writes fair values and marks games processed in one transaction, so a unit can never fill at a price that lags a final whistle. |

## The rules in full

**Members.** An index's members for a day are the listed athletes whose team, as the last overnight update left it,
is in the group. A traded athlete moves at the update after his first game for his new team. That first game still
counts for his old index (he was in it at kickoff). He then joins the new index at a reset. Injured athletes stay
in; their falling fair value pulls the index down. A newly listed athlete joins at the next update. A delisted one
leaves at his last fair value. A team index still needs at least 4 members when it is first listed. A three-member
team gets only its division and conference. If a team index later falls below 4 through trades, it keeps going. At
0 members its NAV stops moving, and it can still be sold.

**Shares per unit (equal weight).** At the start, each of n members gets $100 ÷ n of the unit. At every update,
after fair values are set: NAV = sum of (old shares per unit × new fair value). Then each member's shares per unit
= NAV ÷ (members × his fair value). The sim checks every update: NAV + that day's dividends per unit = yesterday's
NAV × the members' average total return. The biggest gap is $1.4e-13. That is the same number migration 009 already
computes, so `index_history` can show the unit's price directly.

**Dividends.** For each game, dividend per unit = sum over members who played of (shares per unit × per-share
payout). It is paid to unit holders at that game's kickoff, rounded once per holder the way athletes' dividends are.
Capture is impossible: after a kickoff the market maker won't sell units until the update, so nobody can buy a
dividend that has already been earned. Someone who buys before kickoff and sells after is just holding through the
game. The sim shows that loses exactly the spread compared with holding.

**Trading.** Units trade in whole numbers. They trade with the market maker and in the player order book, like
athletes. Players go first at the same price, and players can trade with each other while the market maker is out,
as they can for athletes now. That trading is zero-sum between players. Each league and the universal market keep
their own unit holdings count. Starting price $100. Spread: decision 2.

**Season end and offseason.** The unit follows its members' fair values, so whatever the season-end rule is for
athletes (Justin, 11 Nov: prices ease toward the offseason value, no payout) applies to units automatically.

**The rest of the game.** Net worth counts units × NAV. "Sell now" counts the market maker's bid. The leaderboard,
`account_history` (from a daily NAV row), portfolio (one line per index), other players' holdings, the morning
report (one dividend line per index) and league end all work as they do for athletes. `check_league` gains the
unit's holdings count and two new checks: each day's NAV = sum of (shares per unit × fair value), and each unit
dividend = sum of (shares per unit × member payout).

## Can it be farmed? (`research/index_fund_sim.py`, NFL 2026, 9 Sep to 26 Nov, 30 indexes)

$10,000 per bet unless named. "Beat fair" = money made minus what the same holdings earned at fair value with no
trading costs. Anything above zero, beyond a few cents of rounding, would be a farm. Results at a 4% spread:

| Strategy (summed over all 30 indexes) | Made | Beat fair |
|---|---:|---:|
| Hold all season | $60,728 | −$6,309 (the spread) |
| Buy then sell, 100 times in a row | −$1,166,733 | −$1,166,733 |
| Buy before each dividend day, sell straight after | −$98,589 | −$155,952 |
| Hold the basket, switch to units and back every day | −$133,704 | −$169,619 |
| Pump members $50k each, then sell units | −$656,430 | −$656,430 |
| Pump units $200k, then sell the basket | −$246,674 | −$246,674 |
| Two players: B pumps units, A sells into it (A+B together) | −$246,920 | −$246,920 |
| Buy before updates that change members, sell after (15 index-days) | −$5,828 | −$5,820 |
| Stale price: buy after the final whistle, under the recommended rule | $0, no window | $0 |
| Stale price *if* units stayed open during games | **+$17,989** | +$17,989 |
| Knowing the group re-check, closed only for members' games | $0 (at 2%: +$839; 1%: +$3,740) | negative |
| Knowing the group re-check, closed for any game in the sport | $0 at every spread | $0 |

At 2% and 1% every strategy still trails fair, by roughly half and a quarter of the 4% amounts. The only rows
that make money are the two "knowing" rows shown, and neither is possible under the recommended rule. The best single index never beat fair in any strategy.

**What the simulation does not cover:** the NBA and NHL (no games yet); the last NFL weeks and the offseason (the
data ends 26 Nov); timing within an open window; player-to-player unit trades (zero-sum); the universal market's
smaller cash; and news known before kickoff, which is measured separately in decision 2, not prevented.

## Found in passing (athletes, not indexes)

- **A traded athlete's first game for his new team doesn't close his market maker.** `private.mm_out` looks at
  `athletes.team`, and the overnight update changes that only after the game. During that game his price lags, and
  anyone watching can buy or sell at the old fair value. In 2026 this happened 3 times (Cousins, Brissett, Harrison
  Jr.). The index rule above closes the whole sport, so units are safe from it.
- **News before kickoff on athletes is worth far more than on units.** An athlete with no stat line in his team's
  game loses fair value at the update, because the team game counts. Selling beforehand beat the 4% spread
  245 times, worth $165,689 on $10,000 each time. That is a design question for the whole game, not for indexes.

## How it will be built (answers in; Opus, medium; not before 2 Dec)

1. **009 rewritten in place** (it has never shipped). Each index becomes a row in `athletes`, marked as an index,
   with ticker `HOU.X`, `step_shares` = $5,000 × members ÷ $100, and `fair_value` = NAV. Orders, trades, holdings,
   the order book, `held`, net worth, the leaderboard, `account_history` and `check_league` then work unchanged.
   Lists of athletes skip index rows.
2. **A new table, `index_weights`** (index, day, athlete, shares per unit), written by the overnight update.
3. **`mm_out` for an index row:** any unprocessed, kicked-off game of its sport (decision 1).
4. **The robot** (`engine/robot.py`, Python, checked to the cent by `robot_day`): after fair values, it works out
   each index's dividends per unit per game, its NAV and its new weights. It sends them as `payouts` and
   `fair_values` rows for the index row. `robot_day`'s dividend recount then covers unit holders, because it already
   recounts holdings at kickoff for every row in `athletes`. The offline engine (`nightly.py`) does the same for the
   Mac save.
5. **Out:** `trade_index`, the basket buy/sell panel, its rules text and tests. **In:** an ordinary buy/sell panel on
   the index page, "closed while NFL games are on" in plain words, and the unit's holdings on the Portfolio screen.
6. **Tests:** NAV and dividends against the sim's numbers to the cent; one buy makes one unit holding and no athlete
   holdings; buying is refused from the first kickoff of the sport until the update; a waiting order fills at the
   new NAV; `check_league` is clean after random unit trades; a member change keeps NAV. Then sandbox testing, with
   Justin's new OK. Then a playtest survey.

Also fix the cosmetic problems found on 27 Nov: the preview table headers don't line up with their numbers, and NBA
indexes list above NFL.

## History

- 1 Dec: index units built (012), passing on the TEST project, then shipped to main and live with Justin's go-ahead the same evening. See "As built".
- 13 Nov: indexes built as numbers plus a "Buy the index" basket button (migration 009, the Indexes view, the
  index page).
- 27 Nov: 009 applied to the sandbox and tested with Justin's OK, all writes rolled back. NFL levels matched a
  separate recalculation (94 checks, 0 mismatches). Basket cash matched to the cent and `check_league` was clean.
  With full made-up seasons, `index_list` took 2.1 s and `index_history` 1.2 s. Problems found: whole-share
  rounding in big groups, an unclear refusal, and an unnamed waiting order. All three go away with units. The
  sandbox still has the old 009 until the 1 Dec reset. 009 must not go into the 1 Dec switch.
- 27 Nov: Justin changed direction to held units. This document.

## Sources

- SEC, Exchange-Traded Funds: A Small Entity Compliance Guide (Rule 6c-11; read 27 Nov 2026):
  https://www.sec.gov/investment/exchange-traded-funds-small-entity-compliance-guide
- SEC adopting release for Rule 6c-11, Federal Register 84 FR 57162 (24 Oct 2019):
  https://www.govinfo.gov/content/pkg/FR-2019-10-24/html/2019-21515.htm
- SEC investor bulletin on ETFs (not readable by the fetch tool; listed for reference):
  https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-24
- Nasdaq-100 Index Methodology (the version in force from 1 May 2026; weights and caps read from the PDF):
  https://indexes.nasdaqomx.com/docs/methodology_NDX.pdf
- S&P Dow Jones Indices, Index Mathematics Methodology (divisor):
  https://www.spglobal.com/spdji/en/methodology/article/index-mathematics-methodology
- Vanguard, VOO profile and fact sheet (0.03%, quarterly dividends, creation units):
  https://investor.vanguard.com/investment-products/etfs/profile/VOO and https://fund-docs.vanguard.com/F0968.pdf
- QQQ conversion from a UIT to an open-end ETF: Invesco's announcement via Barchart,
  https://www.barchart.com/story/news/36713248/invesco-qqq-shareholders-vote-to-approve-modernization ; Bloomberg,
  19 Dec 2025, https://www.bloomberg.com/news/articles/2025-12-19/invesco-unlocks-180-million-windfall-after-qqq-vote-passes ;
  proxy filings, https://www.sec.gov/Archives/edgar/data/1067839/000119312525297507/d82096ddefa14a.htm
- SEC on late trading and market timing: https://www.sec.gov/answers/latetrading.htm and
  https://www.sec.gov/news/press/2003-168.htm

Taken from general knowledge, not re-read on 27 Nov: NAV struck at 4 pm, the ex-dividend price drop, how a total
return index reinvests dividends, the Dow's price weighting, and QQQ's start as a UIT in 1999.
