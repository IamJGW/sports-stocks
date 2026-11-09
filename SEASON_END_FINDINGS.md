# Season end: what happens to NFL prices when the games run out (9 Nov 2026)

Question from `MILESTONE_2_PLAN.md` ("needed before the beta starts"): should fair value fall as a season runs out?
A December-to-March league crosses the end of the NFL regular season. Also: recheck WR/TE after weeks 8 and 9.

Everything here comes from `python3 research/season_end.py`, which opens the solo NFL save (`save/game.sqlite`)
read-only on 9 Nov 2026 (weeks 1-9 paid except Monday night's week 9 game). The rules it uses are the save's copy
of the economy, which matches the workbook's Live Rules sheet (blend 4 games, re-check 8 weeks, promise by week
1.18 ... 0.64). Nothing in the engine, the save or any database was changed.

## Short answer

- **Yes, today's rule leaves holders with a stock that has no games left but keeps its full price.** After his
  team's last game an athlete pays $0, yet his fair value never moves again: the overnight blend only changes when
  his team plays, and the group re-check only runs after a week of games. Under migration 008 (on the sandbox; the playtest server waits
  for Justin's OK), net worth counts shares at fair value, so a dead NFL share looks exactly like a paying one on the leaderboard.
- **Do not make prices fall as games remaining shrink.** That breaks the economy's 2%-a-week design (numbers below).
- **Recommended rule: settle at season end.** After an athlete's team plays its last game of the season, the
  overnight run pays every holder his final fair value in cash and delists him. In-season prices stay as they are.
- **WR/TE needs no change.** Against the prior it is still paying about 115%, but today's prices have already
  caught up: against what each night's fair value promised, WR/TE paid 95.5% over weeks 6-9.

## What the current rule does as games run out

The price is a "keeps paying" price: fair value = expected weekly dividend / 2% weekly yield. It has no idea how many
games are left. Games left per listed athlete today (incl. tonight's): 61 have 8, 54 have 9, 5 have 10.

**How much a game moves the price** (the blend's weight on one game shrinks as the season goes): $1.07 per fantasy
point after game 1, $0.60 after game 5, $0.41 after game 9, $0.32 after game 13, $0.26 after game 17. So late-season
prices get steadier, but they never head toward zero.

**Price against what is still to be paid.** At the season start the dividends still to come are 36.0% of the price
(17 games). Today they are 18.1% (17.2% with the week-by-week promise). After the last game they are 0% and the
price is unchanged.

**The average listed athlete** (fair value $54.98 today), if he scores exactly what is expected:

| Week | Games left | Price, today's rule | Price, "remaining dividends only" | Dividend that week | Holder's return that week, today's rule | Same, "remaining dividends only" |
|---|---|---|---|---|---|---|
| 10 | 9 | $54.98 | $9.97 | $1.15 | 2.10% | 0.00% |
| 14 | 5 | $54.98 | $5.36 | $1.15 | 2.10% | 0.00% |
| 17 | 2 | $54.98 | $1.90 | $1.15 | 2.10% | 0.00% |
| 18 | 1 | $54.98 | $0.75 | $0.75 | 1.36% | 0.00% |
| after | 0 | **$54.98, pays $0** | $0.00 | $0 | 0% | - |

(Week 18's lower dividend is the Live Rules promise of 0.64 for that week: starters rest.)

**The schedule in the save.** Week 17 runs 31 Dec to 4 Jan; week 18 shows all 16 games on 10 Jan 2027 (the brief
said 3 Jan; ESPN may still be holding week 18 dates). No playoff games are in the save: the nightly job and robot
fetch weeks 1-18 only, so the 1.5x playoff boost exists in code but nothing schedules a playoff game yet. From 10 Jan
to a league ending 31 Mar 2027 is 11.4 weeks.

**What a dead share costs a holder.** Nothing in value: the market maker still buys at fair value less half the
spread. The cost is the yield. Money left in NFL after the last game earns 0%, where the same money in NBA or NHL
earns the designed 2% a week: 22.9% simple (25.4% compounded) over those 11.4 weeks. Active players will rotate out;
casual players, the ones pillar 3 is meant to protect, won't, and the leaderboard gives them no sign anything is
wrong. In the universal market (no end date) NFL 2026 shares would sit there at a frozen price forever.

## The options

| | Rule | Result |
|---|---|---|
| A | Today's rule | Dead shares at a frozen full price; 0% yield for 11.4 weeks of a Dec-Mar league; forever in the universal market |
| B | Price = dividends still expected this season | Holding earns 0% by construction in every week, so the 2%-a-week design is gone. Switching today would cut every NFL price by 83% ($6,597 to $1,133 for one share of each listed athlete). NBA and NHL would need the same, which reprices the whole game |
| C | Today's price, tapered down over the last few weeks | A late-season holder earns the dividend minus the taper, so the last weeks pay less than 2% or lose money: the trap moves earlier instead of going away |
| **D** | **Today's price, then settle at fair value after the last game** | **Every week of the season still pays 2.10% (1.36% in week 18); after the last game the holder has cash, not a dead share. Net worth doesn't move at settlement, because 008 already counts shares at fair value** |

Why D and not B or C: the price was designed as a "keeps paying" price, and the season total (dividends worth 36% of
the start price) only works because the price holds. The flaw isn't the price during the season; it's the share
outliving its games. D removes exactly that.

D also settles the universal-market question in `UNIVERSAL_MARKET.md` ("Season rollover") on the side of option (a):
each season's athletes are separate listings (`nfl-2026:...`), so cashing them out and listing next season's at
their new start prices needs no carry-over rule, and leaves no gap to game between a final price and a new start
price.

No new loophole: buying from the market maker always costs at least fair value x 1.02 (its middle price never goes
below fair value, `engine/market_maker.py`), so nobody can buy a share cheaply from it and have it settled at fair
value. Its quotes are already off from kickoff to the overnight update, and settlement happens in that same update.

## The exact rule change

Add to the Live Rules sheet, and to the game rules players see:

> **Season-end settlement.** When an athlete's team has played its last game of the season, the overnight update
> that pays that game also settles him: after that game's dividends and the fair-value update, every holder is paid
> shares x his final fair value in cash (whole cents, rounded down per holding, like a sale), his open orders are
> cancelled and anything they held back is released, and he is delisted in every market (no more quotes or trades).
> In-season fair value is unchanged: it does not depend on how many games are left.
>
> **A team's last game:** without playoffs (today: weeks 1-18 only), its week-18 game. With playoffs: for a team
> that misses them, the first overnight update after the playoff field is set; for a playoff team, the game it loses,
> or the Super Bowl.

Supporting changes (not money logic): the morning report says "N NFL athletes settled; you got $X back in cash", and
the athlete page shows "Settles after his team's last game" in the last weeks.

What it touches when built (not done here): the offline engine's overnight run (`engine/nightly.py`, after
`update_fair_values`) and the hand check; a new database migration with the same settlement for leagues and the
universal market, called by the robot. That is money logic: Opus medium, with Justin's OK before it goes on the
playtest server. It has to be live before the last week-18 game (10 Jan 2027 in the save's schedule).

Open, smaller: if playoffs are added, a playoff-team athlete still costs the same as a non-playoff one while paying
1.5x, so for up to four weeks he yields 3% a week instead of 2% (1.5 x 2%). That's a known, small edge in the
exciting weeks; worth leaving unless the beta shows everyone piling in.

## WR/TE after weeks 8 and 9

**The engine's re-check (paid vs promised by last season's prior, through each week):**

| After week | WR/TE through the week | That week alone | Multiplier after | QB through | RB through |
|---|---|---|---|---|---|
| 6 | 1.142 | 0.669 | 1.0610 | 1.066 | 0.955 |
| 7 | 1.144 | 1.155 | 1.0672 | 1.068 | 0.989 |
| 8 | 1.151 | 1.210 | 1.0757 | 1.075 | 0.995 |
| 9 (1 game left, not saved) | 1.150 | 1.134 | would be 1.0792 | 1.076 | 0.979 |

So the "114% two weeks running" (weeks 6-7) is now 115% four weeks running, steady. The multiplier is creeping up
slowly (1.0757, then 1.0792), because the re-check gives the old factor 8 weeks of weight and moves at most 5% a week.

**But that compares with last season's prior, which no longer sets the price.** By now the blend gives this
season's games two-thirds of the weight (8 games against the prior's 4). The better test is whether *today's* prices
are too low: dividends paid against what each athlete's fair value the night before promised for that game (every
listed athlete whose team played; a game he sat out counts as $0):

| Group | Weeks 1-9 | Weeks 6-9 |
|---|---|---|
| QB | 0.993 | 0.981 |
| RB | 0.942 | 0.954 |
| WR/TE | 1.009 | 0.955 |

WR/TE prices are not too low any more: over weeks 6-9 they paid 95.5% of what their prices promised, the same as RBs.
Week by week (w1 to w9): 1.05, 1.06, 1.09, 0.98, 1.05, 0.84, 0.99, 1.04, 0.95. **No change to WR/TE.** The
re-check will keep nudging its multiplier up a little; with the prior now a third of the price, that adds roughly a
third of the multiplier's move. Look again after week 12; act only if the price check runs above 1.05 for three
weeks.

Week 9's numbers become final after Monday night's game is paid (the 4:00 run on 10 Nov). Rerun
`python3 research/season_end.py` to refresh them.
