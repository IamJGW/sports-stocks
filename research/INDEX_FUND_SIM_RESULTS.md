# Index unit simulation: NFL, 36 overnight updates from 2026-09-09 to 2026-11-26
30 indexes (teams with at least 4 listed athletes, divisions, conferences). $10,000 per bet unless named. 'Beat fair' is money made minus what the same holdings earned at fair value with no trading costs; above zero (beyond a few cents of rounding) would be a farm.

## The fund's own arithmetic
- NAV after each update + that day's per-unit dividends = NAV before x the members' average total return: largest gap $1.42e-13 per unit.
- NAV against migration 009's price-only level (indexes whose members never changed): largest gap $1.42e-13.
- Resetting to equal weight at an update moves the NAV by at most $1.56e-13 per unit (it never should).
- Member changes in this data: 15 index-days (nfl:AFC, nfl:AFCN, nfl:AFCS, nfl:AFCW, nfl:NFC, nfl:NFCN, nfl:NFCW, nfl:team:ARI, nfl:team:HOU).

## Spread 4%

| Strategy (summed over all indexes) | Made | Fair | Beat fair | Best single index beat fair |
|---|---:|---:|---:|---:|
| Hold all season | $60,728.17 | $67,037.24 | $-6,309.07 | $-197.57 |
| Buy then sell, 100 times | $-1,166,733.00 | $0.00 | $-1,166,733.00 | $-38,823.00 |
| Buy before each dividend day, sell after | $-98,589.07 | $57,362.67 | $-155,951.74 | $-3,853.03 |
| Basket to unit and back, every day | $-133,704.12 | $35,914.89 | $-169,619.00 | $-2,405.05 |
| Pump members $50k each, sell units | $-656,430.02 | $0.00 | $-656,430.02 | $-8,225.16 |
| Pump units $200k, sell basket | $-246,673.94 | $0.00 | $-246,673.94 | $-8,175.82 |
| Two players: B pumps units, A sells into it (A+B) | $-246,919.61 | $0.00 | $-246,919.61 | $-8,227.45 |
| Buy before member-change updates, sell after | $-5,827.99 | $-8.37 | $-5,819.62 | $0.00 |
| Stale price: buy after the final whistle (as built: closed) | $0.00 | $0.00 | $0.00 | $0.00 |
| Stale price IF the unit stayed open during games | $17,989.43 | $0.00 | $17,989.43 | $2,301.79 |
| Knows the re-check, closed only for members' games | $0.00 | $0.00 | $0.00 | $0.00 |
| Knows the re-check, closed for any game in the sport | $0.00 | $0.00 | $0.00 | $0.00 |

## Spread 2%

| Strategy (summed over all indexes) | Made | Fair | Beat fair | Best single index beat fair |
|---|---:|---:|---:|---:|
| Hold all season | $64,243.14 | $67,673.45 | $-3,430.32 | $-99.56 |
| Buy then sell, 100 times | $-589,010.00 | $0.00 | $-589,010.00 | $-19,604.00 |
| Buy before each dividend day, sell after | $-20,829.58 | $57,940.19 | $-78,769.77 | $-1,950.42 |
| Basket to unit and back, every day | $-72,378.85 | $43,048.14 | $-115,426.99 | $-1,418.45 |
| Pump members $50k each, sell units | $-331,447.81 | $0.00 | $-331,447.81 | $-4,153.88 |
| Pump units $200k, sell basket | $-124,568.04 | $0.00 | $-124,568.04 | $-4,128.66 |
| Two players: B pumps units, A sells into it (A+B) | $-124,651.04 | $0.00 | $-124,651.04 | $-4,154.68 |
| Buy before member-change updates, sell after | $-2,946.28 | $-7.66 | $-2,938.62 | $0.00 |
| Stale price: buy after the final whistle (as built: closed) | $0.00 | $0.00 | $0.00 | $0.00 |
| Stale price IF the unit stayed open during games | $31,740.34 | $0.00 | $31,740.34 | $3,364.53 |
| Knows the re-check, closed only for members' games | $838.60 | $6,010.08 | $-5,171.48 | $0.00 |
| Knows the re-check, closed for any game in the sport | $0.00 | $0.00 | $0.00 | $0.00 |

## Spread 1%

| Strategy (summed over all indexes) | Made | Fair | Beat fair | Best single index beat fair |
|---|---:|---:|---:|---:|
| Hold all season | $66,381.14 | $68,364.00 | $-1,982.86 | $-51.08 |
| Buy then sell, 100 times | $-297,521.00 | $0.00 | $-297,521.00 | $-9,903.00 |
| Buy before each dividend day, sell after | $18,640.11 | $58,223.52 | $-39,583.41 | $-983.80 |
| Basket to unit and back, every day | $-20,673.02 | $48,272.28 | $-68,945.30 | $-781.11 |
| Pump members $50k each, sell units | $-166,562.80 | $0.00 | $-166,562.80 | $-2,087.43 |
| Pump units $200k, sell basket | $-62,592.07 | $0.00 | $-62,592.07 | $-2,074.75 |
| Two players: B pumps units, A sells into it (A+B) | $-62,653.06 | $0.00 | $-62,653.06 | $-2,088.11 |
| Buy before member-change updates, sell after | $-1,490.57 | $-9.67 | $-1,480.90 | $0.00 |
| Stale price: buy after the final whistle (as built: closed) | $0.00 | $0.00 | $0.00 | $0.00 |
| Stale price IF the unit stayed open during games | $41,111.10 | $0.00 | $41,111.10 | $4,129.18 |
| Knows the re-check, closed only for members' games | $3,739.50 | $7,527.72 | $-3,788.22 | $0.00 |
| Knows the re-check, closed for any game in the sport | $0.00 | $0.00 | $0.00 | $0.00 |

- Closed for 'member' games: 294 index-updates where the unit was open right up to an update that moved its NAV; largest move 5.00% (4.17% from the 20th of the first month on; the early ones include athletes whose listed team was out of date after offseason moves).
- Closed for 'sport' games: 0 index-updates where the unit was open right up to an update that moved its NAV; largest move 0.00% (0.00% from the 20th of the first month on; the early ones include athletes whose listed team was out of date after offseason moves).

## News before kickoff (a member ruled out)

Selling before kickoff on the news and buying back after the update, $10,000 each time; the drag is only the ruled-out members' fall, so this is what the news alone is worth.

| Spread | Index-days it beat the spread | Saved, all indexes | Athlete-games it beat the spread (athletes trade at 4%) | Saved, athletes |
|---|---:|---:|---:|---:|
| 4% | 45 | $5,892.56 | 245 | $165,689.12 |
| 2% | 146 | $23,638.10 | 245 | $165,689.12 |
| 1% | 230 | $42,855.52 | 245 | $165,689.12 |

For the stale-price and re-check rows above, Made is the number that matters: it is money from knowing a result the price hasn't caught up with (Fair counts only the holdings' own fair-value return).

Not covered: NBA and NHL (no games yet), the season's last weeks and the offseason (data ends 2026-11-26), player-to-player trades of units (zero-sum between players), real order timing within an open window, the universal market's smaller cash, and news known before kickoff (injuries).
