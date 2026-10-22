# SCN-05@v1 vs BASE@v1 (DEFAULT@v1)

Comparison `CMP-BASE-v1-vs-SCN-05-v1-DEFAULT-v1`. Same policy, so every difference below is a data effect.

| Run | Freshness | Stage 1 |
|---|---|---|
| RUN-BASE-v1-20261022T091739Z-5c8612 | CURRENT | optimal |
| RUN-SCN-05-v1-20261022T091740Z-a28a67 | CURRENT | optimal |

## Headline

- Service: 100.00% -> 100.00%; weighted shortage 0 -> 0
- Stage 2: 4,416,877.52 -> 4,495,626.55 EUR (+78,749.03, +1.78%)

## Cost components that moved

| Component | Base | Scenario | Change |
|---|---:|---:|---:|
| FREIGHT | 75,328.40 | 134,784.42 | +59,456.02 |
| CONVERSION | 121,828.28 | 132,272.92 | +10,444.64 |
| MARKUP | 66,587.95 | 71,614.94 | +5,026.98 |
| DUTY | 108,428.62 | 112,343.42 | +3,914.81 |
| FIXED_SHIPMENT | 54,552.98 | 50,790.41 | -3,762.57 |
| OVERHEAD | 30,167.52 | 32,571.44 | +2,403.92 |
| SETUP | 20,828.23 | 22,465.29 | +1,637.06 |
| FIXED_ORDER | 29,480.25 | 28,827.78 | -652.47 |
| INSURANCE | 15,071.76 | 15,666.83 | +595.07 |
| HOLDING | 38,948.64 | 38,634.51 | -314.14 |

## Plan changes

| Metric | Base | Scenario | Change |
|---|---:|---:|---:|
| shipped_quantity | 1.176e+04 | 1.23e+04 | +540 |
| expedited_quantity | 110 | 485 | +375 |
| expedited_share | 0.009354 | 0.03943 | +0.03008 |
| quantity_weighted_lead_weeks | 2.665 | 2.576 | -0.08893 |
| average_inventory_quantity | 8,568 | 8,511 | -57.29 |
| closing_inventory_quantity | 6,153 | 5,957 | -196 |
| active_contracts | 68 | 68 | +0 |
| active_shipments | 88 | 84 | -4 |
| production_quantity | 3,841 | 4,168 | +326.5 |
| surge_quantity | 0 | 0 | +0 |

## Lanes with the largest flow change

| Lane | Mode | Expedited | Disrupted | Base | Scenario | Change |
|---|---|---|---|---:|---:|---:|
| LANE-00114 | AIR | yes |  | 0 | 270 | +270 |
| LANE-00095 | SEA |  | yes | 250 | 0 | -250 |
| LANE-00089 | ROAD |  |  | 500 | 405 | -95 |
| LANE-00091 | ROAD |  |  | 640 | 730 | +90 |
| LANE-00116 | AIR | yes |  | 60 | 140 | +80 |
| LANE-00072 | SEA |  |  | 180 | 260 | +80 |
| LANE-00083 | SEA |  |  | 440 | 370 | -70 |
| LANE-00081 | SEA |  | yes | 410 | 480 | +70 |

## Disruption applied

- NODE NODE-0005 MAT-0005 P01-P03: Polymer-resin source capacity falls to 7 percent.
- NODE NODE-0005 MAT-0005 P04-P05: Polymer-resin source restarts at half capacity.
- NODE NODE-0005 MAT-0005 P06-P12: Explicit return to normal polymer-resin source capacity.
- LANE LANE-00081 P02-P07: Standard corridor delay; paired expedited lane remains unchanged.
- LANE LANE-00081 P08-P12: Explicit standard-corridor recovery.
- LANE LANE-00093 P02-P07: Standard corridor delay; paired expedited lane remains unchanged.
- LANE LANE-00093 P08-P12: Explicit standard-corridor recovery.
- LANE LANE-00094 P02-P07: Standard corridor delay; paired expedited lane remains unchanged.
- LANE LANE-00094 P08-P12: Explicit standard-corridor recovery.
- LANE LANE-00095 P02-P07: Standard corridor delay; paired expedited lane remains unchanged.
- LANE LANE-00095 P08-P12: Explicit standard-corridor recovery.
- LANE LANE-00096 P02-P07: Standard corridor delay; paired expedited lane remains unchanged.
- LANE LANE-00096 P08-P12: Explicit standard-corridor recovery.
- TERMINAL_DEMAND NODE-0035|MAT-0029 MAT-0029 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0035|MAT-0029 MAT-0029 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0035|MAT-0031 MAT-0031 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0035|MAT-0031 MAT-0031 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0035|MAT-0032 MAT-0032 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0035|MAT-0032 MAT-0032 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0036|MAT-0029 MAT-0029 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0036|MAT-0029 MAT-0029 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0036|MAT-0030 MAT-0030 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0036|MAT-0030 MAT-0030 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0037|MAT-0030 MAT-0030 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0037|MAT-0030 MAT-0030 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0037|MAT-0031 MAT-0031 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0037|MAT-0031 MAT-0031 P11-P12: Explicit terminal-demand return to plan.
- TERMINAL_DEMAND NODE-0038|MAT-0032 MAT-0032 P06-P10: Selected critical terminal demand uplift.
- TERMINAL_DEMAND NODE-0038|MAT-0032 MAT-0032 P11-P12: Explicit terminal-demand return to plan.
