# SCN-02@v1 vs BASE@v1 (DEFAULT@v1)

Comparison `CMP-BASE-v1-vs-SCN-02-v1-DEFAULT-v1`. Same policy, so every difference below is a data effect.

| Run | Freshness | Stage 1 |
|---|---|---|
| RUN-BASE-v1-20261022T091739Z-5c8612 | CURRENT | optimal |
| RUN-SCN-02-v1-20261022T091739Z-982151 | CURRENT | optimal |

## Headline

- Service: 100.00% -> 100.00%; weighted shortage 0 -> 0
- Stage 2: 4,416,877.52 -> 4,449,937.13 EUR (+33,059.61, +0.75%)

## Cost components that moved

| Component | Base | Scenario | Change |
|---|---:|---:|---:|
| FREIGHT | 75,328.40 | 102,167.71 | +26,839.31 |
| MARKUP | 66,587.95 | 69,084.68 | +2,496.73 |
| CONVERSION | 121,828.28 | 124,125.95 | +2,297.67 |
| FIXED_SHIPMENT | 54,552.98 | 52,864.59 | -1,688.39 |
| DUTY | 108,428.62 | 109,616.81 | +1,188.20 |
| SETUP | 20,828.23 | 22,007.75 | +1,179.52 |
| FIXED_ORDER | 29,480.25 | 28,583.59 | -896.66 |
| OVERHEAD | 30,167.52 | 30,958.56 | +791.04 |
| HOLDING | 38,948.64 | 39,676.93 | +728.29 |
| INSURANCE | 15,071.76 | 15,199.79 | +128.03 |
| EXTERNAL_PURCHASE | 1,561.15 | 1,557.02 | -4.13 |

## Plan changes

| Metric | Base | Scenario | Change |
|---|---:|---:|---:|
| shipped_quantity | 1.176e+04 | 1.181e+04 | +50 |
| expedited_quantity | 110 | 295 | +185 |
| expedited_share | 0.009354 | 0.02498 | +0.01563 |
| quantity_weighted_lead_weeks | 2.665 | 2.521 | -0.1438 |
| average_inventory_quantity | 8,568 | 8,741 | +172.7 |
| closing_inventory_quantity | 6,153 | 6,161 | +7.631 |
| active_contracts | 68 | 68 | +0 |
| active_shipments | 88 | 85 | -3 |
| production_quantity | 3,841 | 3,843 | +1.49 |
| surge_quantity | 0 | 0 | +0 |

## Lanes with the largest flow change

| Lane | Mode | Expedited | Disrupted | Base | Scenario | Change |
|---|---|---|---|---:|---:|---:|
| LANE-00095 | SEA |  | yes | 250 | 100 | -150 |
| LANE-00076 | SEA |  |  | 205 | 75 | -130 |
| LANE-00091 | ROAD |  |  | 640 | 760 | +120 |
| LANE-00074 | ROAD |  |  | 200 | 320 | +120 |
| LANE-00083 | SEA |  |  | 440 | 320 | -120 |
| LANE-00092 | RAIL |  |  | 400 | 300 | -100 |
| LANE-00089 | ROAD |  |  | 500 | 400 | -100 |
| LANE-00084 | SEA |  |  | 50 | 150 | +100 |

## Disruption applied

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
