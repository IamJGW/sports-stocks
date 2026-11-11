# Offseason pricing: keep the stock and price it off next season (11 Nov 2026)

Justin turned down settlement (paying holders out when a team's season ends) and leans toward this instead:

> keeping it and moving their fair price to a "discounted" value of what their next season projection is based on
> the time to the next season. That way players could choose to hold players through the offseason at a cheaper
> price or pivot to other more active sports.

This note models that idea. All numbers come from `python3 research/offseason_pricing.py`. The script reads the
season CSVs that feed the workbook (`data/nfl_*.csv`, `nba_*.csv`, `nhl_*.csv`), the solo NFL save
(`save/game.sqlite`, opened read-only) and the cached 2026 box scores. Nothing in the engine, the save or any
database was changed.

## Short answer

- **The idea works and fits the game's design**, with one addition. Use a single growth rate: the price an athlete
  falls to at season end then grows at the game's 2% a week until it reaches next season's starting price on
  opening day. Holding through the offseason then earns the same 2% a week as an in-season sport, so holding or
  pivoting is a real choice and neither is a trap.
- **The drop at season end is large.** An NFL share keeps about **41-45%** of its last in-season price (34.6
  weeks to next kickoff). NBA and NHL shares keep about **53-60%** (about 25-27 weeks off).
- **As worded, it can be gamed badly, and casual players pay for it.** The drop happens on a known day by a known
  amount. Someone who sells to the market maker before the last game and buys back afterwards ends up **$6,738
  ahead per $10,000** of NFL by the end of a December-to-March league ($10,725 by next kickoff). In the bot model,
  a casual player who simply holds finishes at **$107,075** against **$127,938** for one who rotated out. That is
  the opposite of design pillar 3 (casual players shouldn't fall hopelessly behind).
- **Fix: pay holders the drop in cash at the moment it happens.** Each holder keeps every share. The share is now
  priced at the offseason value, and the holder gets (final in-season price - offseason price) per share in cash.
  Net worth doesn't move at the season end, so there's nothing to game: selling before and buying back now loses
  $404 per $10,000 (the spread). This is not settlement. The athlete stays listed, the holder keeps the shares,
  and only the part of the price that was paying for this season's games comes back as cash.
- **One guard:** the price may fall at season end but never rise. Injured stars have a low in-season price but a
  full projection, so uncapped their price would jump up to 4.6 times at season end, a free buy for anyone
  watching. In each past season 2 to 16 athletes per sport were in that position.

**Recommended rule: E+ ("drop plus payout", option F below).** One question for Justin is at the end.

## 1. Where next season's projection comes from

It's the **same starting-price rule that already prices every new season** (`pricing.starting_book`, the workbook's
"How a starting price is set"). Apply it to the season that just ended: points per game, leaned toward the group
average, times the group's repeat factor, at the new season's dividend rate (the rate that makes the average listed
athlete $50).

- It can be worked out **the night the season ends**, from that season's box scores. The robot already caches every
  box score (all players, not just listed ones), so the new top-120/150 list and every price come out of data we
  already hold. No new download is needed.
- **Fix it once, at season end, and use that same number as his starting price next season.** Then there's no
  second jump on opening day. Nothing in the rule looks at teams, injuries or the draft, so nothing in the offseason
  would change the number anyway. Run the yearly re-calibration (`tools/calibrate.py`) before fixing it, not after.
- **About 30% of listed athletes fall out of next season's list** (NFL 36-39 of 120; NBA 23-32; NHL 39-40 of 150).
  They stay listed through the offseason and are priced by the same formula. On opening day they are paid out at
  that day's price, which by then *is* their next-season price, so nobody gains or loses. The same applies to an
  athlete who has retired or has no team on the new season's roster.
- An athlete who **didn't play at all** this season (1-5 per sport-season) has no projection. He is paid out at
  his final price.
- On average next season's price is **0.88-1.00 times** the final in-season price: lower for the NFL, because the
  repeat factors fold in the usual fall-back.

## 2. The discount curve

**Offseason price = next-season price / 1.02 ^ (weeks until his sport's next opening day)**, worked out every night
and capped at his final in-season price.

- **Why compound 2% a week:** it's the game's one yield. Under this curve every week of the offseason earns exactly
  2%, the same as an in-season week. A simple-interest curve (next price / (1 + 0.02 x weeks)) gives a higher
  starting price (0.59 instead of 0.50 for the NFL), but it pays only about 1.2% a week early in the offseason and
  2% near the end. That's uneven, and the late weeks become the only ones worth holding.
- **Discount by sport** (last regular-season game to the next opening day; dates after 2026 are estimates):

| Sport | Season end -> next opening day | Weeks | Price kept |
|---|---|---|---|
| NFL 2026 | 10 Jan 2027 -> 9 Sep 2027 (est.) | 34.6 | 0.504 |
| NBA 2026-27 | 11 Apr 2027 (est.) -> 19 Oct 2027 (est.) | 27.3 | 0.583 |
| NHL 2026-27 | 15 Apr 2027 (est.) -> 5 Oct 2027 (est.) | 24.7 | 0.613 |

  One week's error in the opening date moves the price 2%. Keep the date in the economy table, update it when
  the league publishes its schedule (NFL in May, NHL in July, NBA in August), and say so in the report.

## 3. The price path from the last game to next kickoff

The average listed NFL athlete in today's save (118 with 2026 games; fair value $55.58 at his last game if he
scores as expected; next season's price $45.61, projected from weeks 1-9 so far):

| When | Price | Share of last in-season price |
|---|---|---|
| Before the last game (10 Jan 2027) | $55.58 | 100% |
| After the overnight update | $23.00 | 41% (with option F the holder also gets $32.58 a share in cash) |
| 1 Feb | $24.48 | 44% |
| 31 Mar (a Dec-Mar league ends) | $28.84 | 52% |
| 1 Jun | $34.37 | 62% |
| 1 Aug | $40.84 | 73% |
| Kickoff, 9 Sep 2027 | $45.61 | 82%, and from here the normal in-season rule takes over |

Today's five priciest (projection from weeks 1-9 only, so these will move): ALLEN $115.34 -> $42.32 offseason
($73.02 paid out), GIBBS $109.93 -> $42.26, BURRO $109.57 -> $42.11, PURDY $100.69 -> $36.49, SMITH $99.90 -> $32.99.

**The size of the drop, backtested on past seasons** (priced on one season, played the next, next-season price from
that season). "Kept" is offseason price / final in-season price; "per $" weights by money held, with the cap:

| Sport, season | Weeks off | Kept: mean (10th / 50th / 90th pct) | Kept per $ | Would rise without the cap (max) |
|---|---|---|---|---|
| NFL 2024 | 34.6 | 0.49 (0.35 / 0.45 / 0.74) | 0.44 | 2 (1.4x) |
| NFL 2025 | 35.4 | 0.51 (0.36 / 0.43 / 0.70) | 0.44 | 7 (1.5x) |
| NBA 2024-25 | 27.3 | 0.62 (0.42 / 0.52 / 0.91) | 0.53 | 10 (3.9x) |
| NBA 2025-26 | 27.3 | 0.73 (0.45 / 0.54 / 1.02) | 0.56 | 16 (4.6x) |
| NHL 2024-25 | 24.7 | 0.65 (0.52 / 0.58 / 0.86) | 0.59 | 10 (2.9x) |
| NHL 2025-26 | 24.7 | 0.63 (0.48 / 0.54 / 0.76) | 0.55 | 8 (3.7x) |
| NFL 2026 (today's save, weeks 1-9) | 34.6 | 0.43 (0.35 / 0.41 / 0.61) | 0.41 | 0 |

The cap works like this: when the offseason price would be above the final price, it is set to the final price, and
his next-season starting price is lowered to match (final price x 1.02 ^ weeks off). This affects only athletes who
missed much of the season. The in-season blend corrects a healthy return within a few games (4 games carry half the
weight).

## 4. Can the drop be gamed?

$10,000 of NFL at fair value just before the last game. "Sell before, buy back after" means: sell to the market
maker before the last kickoff (it pays fair value x 0.98, and you lose the last week's dividend), then buy the same
athletes back after the overnight update at x 1.02. Values are at the end of a Dec-Mar league (31 Mar) / next
kickoff:

| Rule | Hold through | Sell before, buy back after | Seller's edge |
|---|---|---|---|
| A. Today's rule (frozen price, pays nothing) | $10,122 / $10,122 | $9,600 / $9,600 | -$522 / -$522 |
| D. Settle (declined) | $10,122 / $10,122 | nothing to buy back | - |
| **E. Drop only (the idea as worded)** | **$5,310 / $8,327** | **$12,048 / $19,052** | **+$6,738 / +$10,725** |
| **F. Drop plus payout (recommended)** | **$11,172 / $14,189** | **$10,768 / $13,785** | **-$404 / -$404** |

- Under E the drop is a known-date, known-size fall, so the knowing player sells first. Whoever holds when the drop
  hits takes it, usually the casual player. If the market maker stopped buying before the drop to protect itself,
  that would just be a taper: the trap moves earlier, as `SEASON_END_FINDINGS.md` found for option C.
- Under F net worth is the same just before and just after the update (cash + shares at the new price = the old
  value), so timing the season end only costs the spread. Buying in just before the season end can't win either:
  you pay x 1.02 for a share that's worth its fair value plus one dividend, which is an ordinary week.
- **No other timing gaps under F.** In the offseason the price path is fixed in advance, and a round trip costs 4%
  (two weeks of growth), so in-and-out trading doesn't pay. The cap closes the injured-star jump. On opening day the
  price already equals the new starting price.
- **What stays open (small, also true in season):** the rule only sees stats. If a star is hurt in June, his price
  doesn't move. A player who reads the news can sell him to the market maker at the formula price, and the market
  maker takes the loss in play money. Next season's in-season blend then pulls his price down. Watch for it; a
  hand "out for the season" flag can come later.

## 5. Net worth, bots, the market maker and the robot

**Strategy bots** in a 1 Dec 2026 - 31 Mar 2027 league: $100,000 each, a third in each sport on day one (bought at
x 1.02), NFL weeks 13-18, NBA/NHL paying 95% of the 2% promise for 17.1 weeks, dividends kept as cash. Net worth on
31 Mar at fair value (migration 008):

| Rule | Casual (holds) | Rotator (moves NFL money to NBA/NHL at the best moment) | Seam gamer (sell before, buy NFL back after) | Stub parker (moves everything into offseason NFL) |
|---|---|---|---|---|
| A. Today | $122,799 | $128,335 | (holds) | (holds) |
| D. Settle | $122,799 | $129,115 | (holds) | (holds) |
| E. Drop only | **$107,075** | $127,938 | **$129,094** | $106,268 |
| **F. Drop plus payout** | **$126,233** | $128,792 | (no edge, holds) | $129,820 |

- **F gives the casual player the best result of any rule** ($126,233). His NFL shares grow 2% a week instead of
  sitting frozen (A) or turning into idle cash (D). The gap between the casual and the best active player shrinks
  from about $22,000 under E to about $3,600.
- **Net worth at the season end:** under E every NFL holder loses about 59% of his NFL value overnight, so in a
  league with a third in NFL that's roughly a 20% fall in net worth, and the leaderboard reshuffles by NFL exposure.
  Under F nothing moves on the night. After it, the remaining shares grow 2% a week and the cash stays where the
  player puts it.
- **"Stub parking":** offseason shares grow a certain 2% a week, while in-season shares pay 2% a week expected (about
  1.9% realised so far: the workbook backtests ran 79-94% of promise, and this season's price check about 98%). Over
  the 11.4 weeks after the NFL ends, parking earns 25.4% for certain against 24.0% expected in NBA/NHL with
  dividends reinvested, or 25.4% for both if in-season dividends pay in full. That's a small edge, but it is
  riskless, so a league leader can park and lock in his lead. Leave it as is for now. Two levers exist if the beta
  shows everyone parking: an offseason rate below 2% (say 1.5%), or the market maker's existing lean. Its step is
  fixed in shares, so at about 41% of the old price a dollar moves its price about 2.4 times as fast, which already
  makes a big parked position cost more to build.
- **The market maker:** under E it is left holding everything the knowing players sold it before the drop, a
  59% loss on those shares in play money. Under F nothing changes for it. It quotes offseason shares every day
  (there are no games to step out for) around the offseason price, with its usual spread and lean. It doesn't
  receive payouts, just as it doesn't receive dividends.
- **The robot** has to keep running for a season after its last game. Each night it writes every offseason
  athlete's new price into `fair_values`, even on days with no games. That also keeps the account-history chart
  (which is built from `fair_values`) smooth. It stops on next season's opening day, after the carry-over.

## 6. How it fits with NBA and NHL

- **In a Dec-Mar league** NBA and NHL never reach their season end. From 10 Jan, NFL offseason shares (2% a week,
  fixed path) sit alongside NBA/NHL shares (2% a week expected, moves with games). That is exactly the choice Justin
  described, and neither side is a trap. Today's rule leaves NFL holders earning 0% for 11.4 weeks (22.9% behind).
- **The same rule applies to NBA and NHL in mid-April** (each team's last game; with playoffs, the game that knocks
  it out). They keep more of their price (53-60%) because their offseason is shorter. A team that goes deep in the
  playoffs drops later and keeps more, since it has fewer weeks to wait. With the payout, when a team is knocked out
  no longer matters to anyone's net worth.
- **The universal market (no end date)** gets its season rollover answer: option (b) in `UNIVERSAL_MARKET.md`
  (carry each athlete into next season), with no gap to game. From the end of the NBA and NHL finals (June) to early September,
  everything in it would be offseason shares growing 2% a week. Nothing pays dividends until MLB is added; MLB's season runs through the summer.
- **Playoffs** don't change the rule. The 1.5x playoff boost still applies to a playoff game's dividend, and the drop
  waits for the team's last game.
- **Before-season listings** follow the same curve. A league that starts before a sport's opening day should list
  that sport's athletes at next-season price / 1.02 ^ weeks to opening day, not at the full starting price. The full
  price would leave holders earning 0% until the games start: the season-end problem in reverse.

## 7. Recommended rule

> **Offseason price.** When an athlete's team has played its last game of the season (the regular season's last
> game; with playoffs, the game that knocks it out or the final), the overnight update that pays that game works out
> his **next-season price**: next season's starting price by the usual rule, from the season just finished. Holders
> keep their shares. From then on his fair value each night is **next-season price / 1.02 ^ (weeks until his sport's
> next opening day)**, never above his final in-season fair value. If it would be, his next-season price is lowered
> to his final fair value x 1.02 ^ weeks off.
>
> **Season-end payout.** In that same update, every holder is paid, per share, his final in-season fair value minus
> his first offseason price, in cash (whole cents, rounded down per holding, like a dividend). Net worth doesn't
> change.
>
> **Opening day.** On his sport's next opening day his price equals his next-season price, and his shares carry
> one-for-one into next season's listing. If he isn't on next season's list, or has no team, holders are paid that
> day's price in cash instead.
>
> Athletes who didn't play at all this season are paid their final fair value in cash and delisted.

## 8. The exact change (not made here)

This is money logic: Opus medium to build, Justin's OK before it goes on the playtest server (SERVER_ROLES.md). It
should be live before the NFL's last regular-season game (10 Jan 2027 in the save). If it lands late it can still be
switched on any night with no jump, because the payout is worked out from the price on the night it starts. The only
cost of being late is the offseason growth missed until then.

| Where | Change |
|---|---|
| `config/economy.json` -> `live` | Add `"offseason_yield": 0.02` and `"next_opening_day": {"NFL": "2027-09-09", "NBA": "2027-10-19", "NHL": "2027-10-05"}`; mirror both on the workbook's Live Rules sheet (`tools/build_economy_workbook.py`) and the players' rules page (`web/rules.html`). |
| `engine/pricing.py` | New `offseason_value(next_price, final_fair_value, weeks_to_open, econ)` = min(next / (1 + y)^weeks, final). New `next_season_prices(rows, econ, sport, final_fv, weeks_off)`: `starting_book` plus the same formula for athletes who fall off the list, plus the cap (the study's `project()` is the model). |
| `engine/nightly.py` | New `season_end(conn, day, econ)`, called in `process_day` after `update_fair_values` for athletes whose team just played its last game: store next price, final price and opening day, and pay the payout. `update_fair_values` skips offseason athletes (the blend would reset them). New `offseason_values(conn, day, econ)`, run every day. `days_to_process` must return days with no games while any athlete is in the offseason. A report line: "N athletes' seasons ended; you were paid $X; they now grow 2% a week to $Y on <date>". |
| `engine/ledger.py` | Offline schema in `create_game`: athlete columns `next_price`, `final_fair_value`, `opens_on`; table `season_end_payouts(athlete_id, player, shares, cents, paid_at)`; `cash_cents` and `portfolio` add the payouts. |
| `tools/hand_check.py` | Check each payout = shares x (final - offseason price), rounded down. |
| New `db/migrations/009_offseason.sql` | The same columns on `public.athletes`. Table `season_end_payouts(market_id, athlete_id, member_id, shares, cents, paid_at)`. Redefine `private.cash` (004) and `account_history` (008) to count payouts. `robot_day` (007) takes the season-end rows. New `robot_offseason_day(season, day, values)` for the daily prices. Carry-over: table `carry_overs(market_id, member_id, from_athlete, to_athlete, shares, at)`, counted by `private.shares`, `private.held` and `private.holdings`, written by a new `robot_carry_over(from_season, to_season)` on opening day, with cash for athletes not carried. `check_league` must add up the new rows. Can't use the `dividends` table: its foreign key needs a game's stat line. |
| `engine/robot.py` | `run_all` keeps a season running after its last game: a daily offseason price, then the carry-over on opening day. `day_rows` sends the payouts. |
| `tools/seed_season.py` | Next season's starting prices come from the stored `next_price` (not re-derived from ESPN's season totals, which can differ by stat corrections), so opening day has no jump; tickers carry over. |
| `web/app.js` | Athlete page: "Season over. Grows 2% a week to $Y on <date>." Portfolio and report show the payout. |
| Tests | `test_pricing` (curve, cap), `test_nightly` (net worth the same before and after the season-end update; daily growth on game-free days), `test_hand_check`, `test_robot_three_sports` (fake project), and an online test for 009 on the TEST project by the usual process. |

## 9. What Claude decided (reversible) and how to undo

- Discount rate = the game's 2% a week, compounded. To undo: change `offseason_yield` (a lower rate makes parking
  less attractive).
- Projection fixed at the season end and used as next season's starting price. To undo: re-derive at seeding (that
  brings back an opening-day jump).
- Price may fall at season end, never rise (the cap). To undo: drop the `min()`. Not advised: that reopens the
  injured-star buy.
- Payout goes to whoever holds when the overnight update runs. The market maker is out from kickoff to that update,
  so only player-to-player trades during the last game are affected, and those players can see the rule.
- Opening dates are estimates until the leagues publish schedules.
- Kept out: making in-season prices themselves account for the offseason (a fully "present value" price). That is
  the textbook answer and has no seam at all, but it would cut NFL prices to about 0.47 of today's (NBA about 0.61,
  NHL 0.64) and reprice the whole game, the same objection as option B in `SEASON_END_FINDINGS.md`.

## Question for Justin (hard to reverse)

**When an athlete's season ends and his price drops to the offseason price, should holders be paid the drop in
cash?** Recommended: **yes**. The holder keeps every share at the cheaper price; only the part that was paying for
this season's games comes back as cash, and net worth doesn't move. Without it, an NFL holder loses about 59% of
that holding's value overnight, and anyone who sells the day before is $6,738 ahead per $10,000. It's hard to
reverse because once the first season ends (NFL, 10 Jan 2027) under one rule, the money in running leagues has
moved and can't fairly be moved back.
Options: "Yes, pay the drop" / "No, holders take the drop". If no answer by about 15 Dec, it isn't built in time
and today's rule (frozen price, pays nothing) carries on past 10 Jan. That loses nothing, and F can still be
switched on later with no jump.

## Untested and assumed

- 2026's next-season prices use weeks 1-9 only (minimum games scaled from 6 to 3), and 249 fringe players'
  positions were guessed from their stats. Final numbers will move.
- The backtest sets the group re-check multiplier to 1 and uses season totals, so a bad game isn't floored at zero.
  Both are small.
- The bot model uses expected values (no luck), a 95% in-season payout, the 4% spread and no market-maker lean.
  Dividends are kept as cash.
- Opening dates for 2027 and the NBA/NHL 2027 season-end dates are estimates.
- Nothing about the database side (009, carry-over) has been built or tested.

Rerun: `python3 research/offseason_pricing.py` (from `sports-exchange/`, under a second, read-only).
