<!-- markdownlint-disable MD013 -->

# Tables of the paper

Written by `scripts/paper_figures.py`. Do not edit by hand. Each value is a median with the lowest and the highest run in brackets, unless the table says another thing.

## Static light, panel B at 57 degrees

| Tracker | Power kept [%] | Energy [%] | Time to 95 % [s] | Runs on the best peak |
| --- | --- | --- | --- | --- |
| AEE | 100.6 (99.5 to 102.4) | 97.0 (95.9 to 98.6) | 1.10 (11 of 11 runs) | 11 of 11 |
| PSO | 99.4 (98.5 to 102.4) | 95.6 (94.3 to 98.3) | 2.24 (11 of 11 runs) | 11 of 11 |
| Scan&Track | 99.6 (97.7 to 100.7) | 93.7 (92.7 to 95.3) | 1.72 (11 of 11 runs) | 11 of 11 |
| Adaptive P&O | 83.2 (81.8 to 85.2) | 79.6 (72.2 to 84.9) | never (0 of 11 runs) | 0 of 11 |
| InCond | 82.7 (81.4 to 85.4) | 78.1 (69.6 to 84.0) | never (0 of 11 runs) | 0 of 11 |
| Fuzzy | 82.3 (81.2 to 84.9) | 78.0 (69.9 to 84.4) | never (0 of 11 runs) | 0 of 11 |
| P&O | 82.5 (80.8 to 84.3) | 77.4 (69.3 to 83.3) | never (0 of 11 runs) | 0 of 11 |

## Static light, panel B at 90 degrees

| Tracker | Power kept [%] | Energy [%] | Time to 95 % [s] | Runs on the best peak |
| --- | --- | --- | --- | --- |
| AEE | 100.1 (99.5 to 100.8) | 95.9 (95.5 to 96.8) | 0.90 (11 of 11 runs) | 11 of 11 |
| PSO | 99.8 (99.4 to 101.0) | 95.2 (92.6 to 96.9) | 1.13 (11 of 11 runs) | 11 of 11 |
| Scan&Track | 99.8 (98.9 to 100.2) | 94.1 (93.3 to 94.6) | 1.22 (11 of 11 runs) | 11 of 11 |
| Adaptive P&O | 100.1 (99.6 to 101.8) | 91.0 (82.4 to 98.7) | 2.35 (11 of 11 runs) | 11 of 11 |
| InCond | 99.0 (98.8 to 100.1) | 88.6 (77.7 to 96.6) | 2.69 (11 of 11 runs) | 11 of 11 |
| Fuzzy | 99.1 (98.4 to 99.7) | 89.2 (78.6 to 96.6) | 2.47 (11 of 11 runs) | 11 of 11 |
| P&O | 98.9 (98.3 to 99.6) | 88.9 (77.1 to 96.1) | 2.66 (11 of 11 runs) | 11 of 11 |

## Paired differences at 57 degrees: Power kept [%]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table.

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus Adaptive P&O | +17.41 | +17.17 to +17.85 | 0.0205 |
| AEE minus Fuzzy | +18.13 | +17.69 to +18.54 | 0.0205 |
| AEE minus InCond | +17.87 | +17.37 to +18.43 | 0.0205 |
| AEE minus P&O | +18.32 | +17.63 to +18.81 | 0.0205 |
| AEE minus PSO | +1.15 | +0.52 to +1.51 | 0.0391 |
| AEE minus Scan&Track | +1.24 | +0.58 to +1.82 | 0.0391 |
| Adaptive P&O minus Fuzzy | +0.63 | +0.45 to +0.84 | 0.0205 |
| Adaptive P&O minus InCond | +0.40 | +0.07 to +0.70 | 0.122 |
| Adaptive P&O minus P&O | +0.83 | +0.21 to +1.44 | 0.082 |
| Adaptive P&O minus PSO | -16.42 | -16.96 to -15.90 | 0.0205 |
| Adaptive P&O minus Scan&Track | -16.21 | -16.69 to -15.86 | 0.0205 |
| Fuzzy minus InCond | -0.30 | -0.67 to +0.12 | 0.59 |
| Fuzzy minus P&O | +0.18 | -0.42 to +0.75 | 1 |
| Fuzzy minus PSO | -17.11 | -17.50 to -16.62 | 0.0205 |
| Fuzzy minus Scan&Track | -16.89 | -17.39 to -16.41 | 0.0205 |
| InCond minus P&O | +0.49 | -0.31 to +1.11 | 0.59 |
| InCond minus PSO | -16.82 | -17.24 to -16.38 | 0.0205 |
| InCond minus Scan&Track | -16.63 | -17.29 to -16.04 | 0.0205 |
| P&O minus PSO | -17.29 | -17.79 to -16.58 | 0.0205 |
| P&O minus Scan&Track | -16.92 | -17.85 to -16.46 | 0.0205 |
| PSO minus Scan&Track | +0.20 | -0.68 to +0.92 | 1 |

## Paired differences at 57 degrees: Energy harvested [%]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table.

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus Adaptive P&O | +18.05 | +15.54 to +21.21 | 0.0205 |
| AEE minus Fuzzy | +19.22 | +16.43 to +22.92 | 0.0205 |
| AEE minus InCond | +19.38 | +16.73 to +23.25 | 0.0205 |
| AEE minus P&O | +19.90 | +16.54 to +23.61 | 0.0205 |
| AEE minus PSO | +1.38 | +0.84 to +1.92 | 0.0205 |
| AEE minus Scan&Track | +3.15 | +2.63 to +3.67 | 0.0205 |
| Adaptive P&O minus Fuzzy | +1.14 | +0.70 to +1.73 | 0.0205 |
| Adaptive P&O minus InCond | +1.48 | +0.85 to +2.09 | 0.0205 |
| Adaptive P&O minus P&O | +1.61 | +0.84 to +2.46 | 0.0205 |
| Adaptive P&O minus PSO | -17.15 | -19.95 to -13.83 | 0.0205 |
| Adaptive P&O minus Scan&Track | -15.11 | -18.35 to -11.74 | 0.0205 |
| Fuzzy minus InCond | +0.27 | -0.08 to +0.63 | 0.203 |
| Fuzzy minus P&O | +0.48 | +0.01 to +0.96 | 0.0967 |
| Fuzzy minus PSO | -18.27 | -21.57 to -14.76 | 0.0205 |
| Fuzzy minus Scan&Track | -16.30 | -20.00 to -12.55 | 0.0205 |
| InCond minus P&O | +0.23 | -0.25 to +0.62 | 0.365 |
| InCond minus PSO | -18.60 | -21.98 to -14.93 | 0.0205 |
| InCond minus Scan&Track | -16.27 | -20.41 to -13.21 | 0.0205 |
| P&O minus PSO | -18.79 | -22.41 to -15.01 | 0.0205 |
| P&O minus Scan&Track | -16.88 | -20.93 to -12.60 | 0.0205 |
| PSO minus Scan&Track | +1.79 | +0.75 to +2.77 | 0.0205 |

## Paired differences at 57 degrees: Time to 95 % [s]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table. A run that never settles counts with the length of the longest run of the block, so its differences are limits, not measured times.

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus Adaptive P&O | -13.96 | -13.96 to -13.94 | 0.0205 |
| AEE minus Fuzzy | -13.96 | -13.96 to -13.94 | 0.0205 |
| AEE minus InCond | -13.96 | -13.96 to -13.94 | 0.0205 |
| AEE minus P&O | -13.96 | -13.96 to -13.94 | 0.0205 |
| AEE minus PSO | -1.08 | -1.19 to -0.48 | 0.0205 |
| AEE minus Scan&Track | -0.60 | -0.67 to -0.52 | 0.0205 |
| Adaptive P&O minus Fuzzy | +0.00 | +0.00 to +0.00 | 1 |
| Adaptive P&O minus InCond | +0.00 | +0.00 to +0.00 | 1 |
| Adaptive P&O minus P&O | +0.00 | +0.00 to +0.00 | 1 |
| Adaptive P&O minus PSO | +12.87 | +12.76 to +13.48 | 0.0205 |
| Adaptive P&O minus Scan&Track | +13.34 | +13.29 to +13.43 | 0.0205 |
| Fuzzy minus InCond | +0.00 | +0.00 to +0.00 | 1 |
| Fuzzy minus P&O | +0.00 | +0.00 to +0.00 | 1 |
| Fuzzy minus PSO | +12.87 | +12.76 to +13.48 | 0.0205 |
| Fuzzy minus Scan&Track | +13.34 | +13.29 to +13.43 | 0.0205 |
| InCond minus P&O | +0.00 | +0.00 to +0.00 | 1 |
| InCond minus PSO | +12.87 | +12.76 to +13.48 | 0.0205 |
| InCond minus Scan&Track | +13.34 | +13.29 to +13.43 | 0.0205 |
| P&O minus PSO | +12.87 | +12.76 to +13.48 | 0.0205 |
| P&O minus Scan&Track | +13.34 | +13.29 to +13.43 | 0.0205 |
| PSO minus Scan&Track | +0.46 | -0.13 to +0.65 | 0.711 |

## Paired differences at 90 degrees: Power kept [%]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table.

| Pair | Difference | Interval | p (Holm) | Equivalent |
| --- | --- | --- | --- | --- |
| AEE minus Adaptive P&O | -0.09 | -0.39 to +0.08 | 0.824 | yes |
| AEE minus Fuzzy | +1.04 | +0.89 to +1.39 | 0.0205 | no |
| AEE minus InCond | +0.89 | +0.62 to +1.23 | 0.0205 | no |
| AEE minus P&O | +1.10 | +0.76 to +1.52 | 0.0205 | no |
| AEE minus PSO | +0.29 | +0.04 to +0.59 | 0.193 | yes |
| AEE minus Scan&Track | +0.48 | +0.33 to +0.66 | 0.0205 | yes |
| Adaptive P&O minus Fuzzy | +1.21 | +0.99 to +1.54 | 0.0205 | no |
| Adaptive P&O minus InCond | +1.06 | +0.76 to +1.36 | 0.0205 | no |
| Adaptive P&O minus P&O | +1.24 | +0.85 to +1.66 | 0.0205 | no |
| Adaptive P&O minus PSO | +0.46 | +0.31 to +0.62 | 0.0205 | yes |
| Adaptive P&O minus Scan&Track | +0.58 | +0.41 to +0.88 | 0.0205 | yes |
| Fuzzy minus InCond | -0.18 | -0.43 to +0.14 | 0.737 | yes |
| Fuzzy minus P&O | -0.01 | -0.39 to +0.45 | 0.966 | yes |
| Fuzzy minus PSO | -0.80 | -1.01 to -0.57 | 0.0205 | yes |
| Fuzzy minus Scan&Track | -0.58 | -0.84 to -0.42 | 0.0205 | yes |
| InCond minus P&O | +0.22 | -0.17 to +0.58 | 0.824 | yes |
| InCond minus PSO | -0.61 | -0.86 to -0.36 | 0.0205 | yes |
| InCond minus Scan&Track | -0.43 | -0.78 to -0.06 | 0.0957 | yes |
| P&O minus PSO | -0.83 | -1.18 to -0.47 | 0.0205 | no |
| P&O minus Scan&Track | -0.63 | -0.95 to -0.36 | 0.0205 | yes |
| PSO minus Scan&Track | +0.14 | -0.06 to +0.41 | 0.824 | yes |

The interval shown is the confidence interval of the difference. "Equivalent" uses a separate test (TOST, 90 % interval) with a margin of 1 point, so it can say yes for a pair with a significant difference.

## Paired differences at 90 degrees: Energy harvested [%]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table.

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus Adaptive P&O | +5.35 | +1.33 to +9.27 | 0.294 |
| AEE minus Fuzzy | +6.88 | +3.15 to +11.91 | 0.0684 |
| AEE minus InCond | +7.87 | +3.33 to +12.81 | 0.0684 |
| AEE minus P&O | +7.60 | +3.44 to +12.87 | 0.0312 |
| AEE minus PSO | +0.66 | +0.07 to +1.88 | 0.186 |
| AEE minus Scan&Track | +1.97 | +1.72 to +2.20 | 0.0205 |
| Adaptive P&O minus Fuzzy | +2.04 | +1.38 to +2.93 | 0.0205 |
| Adaptive P&O minus InCond | +2.70 | +1.72 to +3.55 | 0.0205 |
| Adaptive P&O minus P&O | +2.78 | +2.12 to +3.86 | 0.0205 |
| Adaptive P&O minus PSO | -4.05 | -8.25 to -0.13 | 0.294 |
| Adaptive P&O minus Scan&Track | -3.26 | -7.31 to +0.65 | 0.413 |
| Fuzzy minus InCond | +0.51 | +0.05 to +1.02 | 0.186 |
| Fuzzy minus P&O | +0.78 | +0.31 to +1.38 | 0.0312 |
| Fuzzy minus PSO | -5.87 | -10.74 to -1.59 | 0.082 |
| Fuzzy minus Scan&Track | -4.85 | -9.98 to -1.04 | 0.294 |
| InCond minus P&O | +0.27 | -0.25 to +0.74 | 0.412 |
| InCond minus PSO | -6.71 | -11.77 to -1.97 | 0.082 |
| InCond minus Scan&Track | -5.85 | -10.89 to -1.32 | 0.294 |
| P&O minus PSO | -6.77 | -11.74 to -2.59 | 0.0205 |
| P&O minus Scan&Track | -5.64 | -10.99 to -1.55 | 0.294 |
| PSO minus Scan&Track | +1.24 | +0.15 to +1.99 | 0.186 |

## Paired differences at 90 degrees: Time to 95 % [s]

Hodges-Lehmann estimate with its 96 % interval, exact Wilcoxon test, Holm over the pairs of this table. A run that never settles counts with the length of the longest run of the block, so its differences are limits, not measured times.

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus Adaptive P&O | -1.46 | -2.16 to -0.78 | 0.0205 |
| AEE minus Fuzzy | -1.58 | -2.43 to -0.97 | 0.0205 |
| AEE minus InCond | -1.89 | -2.64 to -1.09 | 0.0205 |
| AEE minus P&O | -1.78 | -2.62 to -1.08 | 0.0205 |
| AEE minus PSO | -0.40 | -0.92 to +0.02 | 0.168 |
| AEE minus Scan&Track | -0.36 | -0.45 to -0.31 | 0.0205 |
| Adaptive P&O minus Fuzzy | -0.21 | -0.40 to -0.13 | 0.0215 |
| Adaptive P&O minus InCond | -0.40 | -0.53 to -0.26 | 0.0205 |
| Adaptive P&O minus P&O | -0.41 | -0.62 to -0.26 | 0.0205 |
| Adaptive P&O minus PSO | +0.80 | +0.27 to +1.59 | 0.0293 |
| Adaptive P&O minus Scan&Track | +1.07 | +0.26 to +1.82 | 0.168 |
| Fuzzy minus InCond | -0.15 | -0.22 to -0.07 | 0.0439 |
| Fuzzy minus P&O | -0.18 | -0.29 to -0.08 | 0.0439 |
| Fuzzy minus PSO | +1.02 | +0.46 to +1.92 | 0.0205 |
| Fuzzy minus Scan&Track | +1.25 | +0.44 to +2.10 | 0.082 |
| InCond minus P&O | +0.00 | -0.15 to +0.04 | 1 |
| InCond minus PSO | +1.24 | +0.55 to +2.05 | 0.0205 |
| InCond minus Scan&Track | +1.49 | +0.54 to +2.31 | 0.0928 |
| P&O minus PSO | +1.26 | +0.60 to +2.04 | 0.0205 |
| P&O minus Scan&Track | +1.46 | +0.52 to +2.29 | 0.0479 |
| PSO minus Scan&Track | +0.04 | -0.43 to +0.56 | 1 |

## Changing light: energy [%] of a perfect tracker

Three runs per cell: descriptive only, no test.

| Tracker | 90 degrees | 57 degrees |
| --- | --- | --- |
| AEE | 92.9 (92.8 to 93.2) | 92.1 (91.6 to 92.5) |
| PSO | 91.5 (91.3 to 92.2) | 90.4 (89.6 to 90.7) |
| Scan&Track | 90.0 (89.7 to 91.6) | 86.8 (86.5 to 87.9) |
| Adaptive P&O | 90.6 (81.9 to 90.7) | 84.8 (83.8 to 87.1) |
| InCond | 88.0 (78.3 to 88.6) | 85.1 (82.1 to 86.2) |
| Fuzzy | 90.1 (81.4 to 91.1) | 85.8 (82.3 to 87.3) |
| P&O | 79.0 (74.6 to 86.9) | 85.8 (85.2 to 86.9) |

## Memory test: energy [%] of a perfect tracker

| Tracker | Energy [%] | Runs |
| --- | --- | --- |
| AEE | 87.0 (76.0 to 89.7) | 7 |
| AEE no memory | 84.4 (73.8 to 86.1) | 7 |
| PSO | 83.9 (78.5 to 88.7) | 7 |
| Scan&Track | 79.5 (75.9 to 86.6) | 7 |
| P&O | 82.4 (80.7 to 83.8) | 7 |

The difference is the median of the round by round differences. The other tables use the Hodges-Lehmann estimate, which can differ in sign.

| Pair | Median paired difference | p | Test |
| --- | --- | --- | --- |
| AEE minus AEE no memory | +2.6 | 0.219 | main |
| AEE minus PSO | -1.3 | 0.812 | secondary, Holm |
| AEE minus Scan&Track | +7.3 | 0.234 | secondary, Holm |
| AEE minus P&O | +5.1 | 0.594 | secondary, Holm |

## Replication, panel B at 57 degrees

| Tracker | Power kept [%] | Energy [%] | Time to 95 % [s] | Runs on the best peak |
| --- | --- | --- | --- | --- |
| AEE | 99.9 (98.6 to 100.8) | 96.2 (95.0 to 97.1) | 1.12 (8 of 8 runs) | 8 of 8 |
| PSO | 98.6 (98.4 to 99.5) | 94.4 (93.8 to 95.0) | 2.36 (8 of 8 runs) | 8 of 8 |
| Scan&Track | 98.4 (97.3 to 100.0) | 92.7 (91.7 to 93.7) | 1.76 (8 of 8 runs) | 8 of 8 |
| P&O from D = 0.12 | 98.1 (97.3 to 98.8) | 98.0 (97.3 to 98.7) | 0.16 (2 of 2 runs) | 2 of 2 |
| P&O from D = 0.35 | 74.6 (74.6 to 74.7) | 74.0 (73.9 to 74.1) | never (0 of 2 runs) | 0 of 2 |
| P&O from D = 0.50 | 74.1 (73.9 to 74.2) | 69.8 (69.6 to 70.1) | never (0 of 2 runs) | 0 of 2 |
| P&O from D = 0.70 | 74.3 (74.0 to 74.6) | 62.3 (62.2 to 62.4) | never (0 of 2 runs) | 0 of 2 |

Paired differences of the power kept, Holm over the pairs of this table:

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus P&O | +24.90 | +12.90 to +26.05 | 0.0469 |
| AEE minus PSO | +1.21 | +0.67 to +1.72 | 0.0469 |
| AEE minus Scan&Track | +1.60 | +0.74 to +1.93 | 0.0469 |
| P&O minus PSO | -24.01 | -24.50 to -11.69 | 0.0469 |
| P&O minus Scan&Track | -23.23 | -24.15 to -12.17 | 0.0469 |
| PSO minus Scan&Track | +0.35 | -0.67 to +0.83 | 0.25 |

Paired differences of the energy, Holm over the pairs of this table:

| Pair | Difference | Interval | p (Holm) |
| --- | --- | --- | --- |
| AEE minus P&O | +23.21 | +9.55 to +30.74 | 0.117 |
| AEE minus PSO | +1.90 | +1.32 to +2.17 | 0.0469 |
| AEE minus Scan&Track | +3.54 | +2.87 to +4.06 | 0.0469 |
| P&O minus PSO | -21.56 | -28.61 to -7.75 | 0.117 |
| P&O minus Scan&Track | -19.32 | -27.01 to -6.55 | 0.117 |
| PSO minus Scan&Track | +1.75 | +0.87 to +2.35 | 0.0469 |

## Static light: energy [%] by start duty

Median of the runs that started there.

Panel B at 57 degrees:

| Tracker | D = 0.35 | D = 0.50 | D = 0.70 |
| --- | --- | --- | --- |
| AEE | not run | 97.0 (n=11) | not run |
| PSO | not run | 95.6 (n=11) | not run |
| Scan&Track | not run | 93.7 (n=11) | not run |
| Adaptive P&O | 82.7 (n=4) | 79.2 (n=4) | 72.6 (n=3) |
| InCond | 82.1 (n=4) | 78.1 (n=4) | 69.9 (n=3) |
| Fuzzy | 82.1 (n=4) | 77.9 (n=4) | 70.2 (n=3) |
| P&O | 82.3 (n=4) | 77.1 (n=4) | 69.5 (n=3) |

Panel B at 90 degrees:

| Tracker | D = 0.35 | D = 0.50 | D = 0.70 |
| --- | --- | --- | --- |
| AEE | not run | 95.9 (n=11) | not run |
| PSO | not run | 95.2 (n=11) | not run |
| Scan&Track | not run | 94.1 (n=11) | not run |
| Adaptive P&O | 97.3 (n=4) | 90.9 (n=4) | 82.6 (n=3) |
| InCond | 95.9 (n=4) | 88.6 (n=4) | 78.1 (n=3) |
| Fuzzy | 95.8 (n=4) | 89.2 (n=4) | 79.2 (n=3) |
| P&O | 95.5 (n=4) | 88.7 (n=4) | 78.2 (n=3) |

## Static light: part of a duty step that shows one period late

Least-squares fit over steps of 0.025 or less. 0 means the converter had settled when it was read. It is a fit to the run data, not a scope measurement.

| Panel B [deg] | Duty band | Samples | Late part |
| --- | --- | --- | --- |
| 57 | 0.10 to 0.16 | 4308 | 0.33 |
| 57 | 0.25 to 0.40 | 5695 | 0.03 |
| 57 | 0.40 to 0.60 | 262 | -0.28 |
| 90 | 0.16 to 0.25 | 9382 | 0.06 |
| 90 | 0.25 to 0.40 | 375 | -0.23 |
| 90 | 0.40 to 0.60 | 264 | -0.27 |

## Changing light: returns to full light that end at the duty floor

A step ends at the floor when the mean duty of its last second is within 0.006 of the lower limit. Step 1 does not count.

| Block | Tracker | Ends at the floor | Over 30 % of the step there |
| --- | --- | --- | --- |
| comparison dyn90 | AEE | 0 of 3 | 0 |
| comparison dyn90 | PSO | 0 of 3 | 0 |
| comparison dyn90 | Scan&Track | 0 of 3 | 0 |
| comparison dyn90 | Adaptive P&O | 0 of 3 | 1 |
| comparison dyn90 | InCond | 0 of 3 | 1 |
| comparison dyn90 | Fuzzy | 0 of 3 | 1 |
| comparison dyn90 | P&O | 1 of 3 | 2 |
| comparison dyn57 | AEE | 0 of 3 | 0 |
| comparison dyn57 | PSO | 0 of 3 | 0 |
| comparison dyn57 | Scan&Track | 0 of 3 | 0 |
| comparison dyn57 | Adaptive P&O | 0 of 3 | 2 |
| comparison dyn57 | InCond | 1 of 3 | 1 |
| comparison dyn57 | Fuzzy | 1 of 3 | 1 |
| comparison dyn57 | P&O | 0 of 3 | 0 |
| recall rec57 | AEE | 1 of 14 | 3 |
| recall rec57 | PSO | 1 of 14 | 2 |
| recall rec57 | Scan&Track | 2 of 14 | 5 |
| recall rec57 | P&O | 0 of 14 | 2 |
| recall rec57 | AEE no memory | 2 of 14 | 6 |
| AEE v2 rec57 | AEE | 2 of 14 | 3 |
| AEE v2 rec57 | AEE v2 | 3 of 14 | 8 |

Runs without recorded lamp times assume that the lamp steps 1 s before the planned time. Without that lead, some counts in the last column are lower.

## Static light at 57 degrees: the first reading after a large duty step

Duty step larger than 0.1 to a duty under 0.3. The error is the voltage difference between that reading and the next one. The duty may still move by less than 0.02.

| Tracker | Steps | Median error [V] | Largest [V] |
| --- | --- | --- | --- |
| AEE | 11 | 9.7 | 10.3 |
| PSO | 9 | 5.6 | 8.7 |
| Scan&Track | 11 | 9.4 | 10.2 |

## Changing shade, simulation only: mean energy [%]

Not a bench result. See `docs/results/shade_sim.md`.

| Tracker | changing | reversed | low_peak |
| --- | --- | --- | --- |
| AEE | 89.9 | 82.7 | 81.7 |
| PSO | 93.5 | 90.4 | 89.1 |
| Scan&Track | 91.5 | 90.3 | 83.9 |
| Adaptive P&O | 92.5 | 91.8 | 73.9 |
| InCond | 91.3 | 91.7 | 74.0 |
| Fuzzy | 91.7 | 91.9 | 74.2 |
| P&O | 91.3 | 91.7 | 74.0 |
