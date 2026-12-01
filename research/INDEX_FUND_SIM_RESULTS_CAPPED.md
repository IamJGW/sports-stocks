<!-- python3 research/index_fund_sim.py --spreads 0.04 --weighting capped, 1 Dec 2026 (fair-value weights capped at 25%, as built since 013). The 27 Nov equal-weight run is INDEX_FUND_SIM_RESULTS.md. -->
# Index unit simulation: NFL, 39 overnight updates from 2026-09-09 to 2026-11-30
30 indexes (teams with at least 4 listed athletes, divisions, conferences). $10,000 per bet unless named. 'Beat fair' is money made minus what the same holdings earned at fair value with no trading costs; above zero (beyond a few cents of rounding) would be a farm.

## The fund's own arithmetic
- NAV after each update + that day's per-unit dividends = what the unit's holdings were worth with that day's fair values and dividends: largest gap $5.68e-14 per unit.
- NAV against migration 009's price-only level (indexes whose members never changed): largest gap $0.00e+00.
- Resetting the weights at an update moves the NAV by at most $8.53e-14 per unit (it never should).
- Member changes in this data: 15 index-days (nfl:AFC, nfl:AFCN, nfl:AFCS, nfl:AFCW, nfl:NFC, nfl:NFCN, nfl:NFCW, nfl:team:ARI, nfl:team:HOU).

## Spread 4%

| Strategy (summed over all indexes) | Made | Fair | Beat fair | Best single index beat fair |
|---|---:|---:|---:|---:|
| Hold all season | $79,590.39 | $85,899.45 | $-6,309.05 | $-197.57 |
| Buy then sell, 100 times | $-1,166,733.00 | $0.00 | $-1,166,733.00 | $-38,823.00 |
| Buy before each dividend day, sell after | $-92,908.51 | $74,504.93 | $-167,413.44 | $-4,238.20 |
| Basket to unit and back, every day | $-132,584.43 | $39,430.74 | $-172,015.17 | $-2,538.16 |
| Pump members $50k each, sell units | $-656,430.02 | $0.00 | $-656,430.02 | $-8,225.16 |
| Pump units $200k, sell basket | $-246,673.94 | $0.00 | $-246,673.94 | $-8,175.82 |
| Two players: B pumps units, A sells into it (A+B) | $-246,919.61 | $0.00 | $-246,919.61 | $-8,227.45 |
| Buy before member-change updates, sell after | $-5,205.00 | $616.21 | $-5,821.21 | $0.00 |
| Stale price: buy after the final whistle (as built: closed) | $0.00 | $0.00 | $0.00 | $0.00 |
| Stale price IF the unit stayed open during games | $19,789.26 | $0.00 | $19,789.26 | $2,034.82 |
| Knows the re-check, closed only for members' games | $0.00 | $0.00 | $0.00 | $0.00 |
| Knows the re-check, closed for any game in the sport | $0.00 | $0.00 | $0.00 | $0.00 |

- Closed for 'member' games: 321 index-updates where the unit was open right up to an update that moved its NAV; largest move 5.00% (4.17% from the 20th of the first month on; the early ones include athletes whose listed team was out of date after offseason moves).
- Closed for 'sport' games: 0 index-updates where the unit was open right up to an update that moved its NAV; largest move 0.00% (0.00% from the 20th of the first month on; the early ones include athletes whose listed team was out of date after offseason moves).

## News before kickoff (a member ruled out)

Selling before kickoff on the news and buying back after the update, $10,000 each time; the drag is only the ruled-out members' fall, so this is what the news alone is worth.

| Spread | Index-days it beat the spread | Saved, all indexes | Athlete-games it beat the spread (athletes trade at 4%) | Saved, athletes |
|---|---:|---:|---:|---:|
| 4% | 35 | $5,180.46 | 268 | $171,614.12 |

For the stale-price and re-check rows above, Made is the number that matters: it is money from knowing a result the price hasn't caught up with (Fair counts only the holdings' own fair-value return).

Not covered: NBA and NHL (no games yet), the season's last weeks and the offseason (data ends 2026-11-30), player-to-player trades of units (zero-sum between players), real order timing within an open window, the universal market's smaller cash, and news known before kickoff (injuries).
