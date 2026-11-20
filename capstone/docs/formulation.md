# Formulation: the CAP-001 planning model

This document states the model that every solve uses: its sets, parameters, decision variables,
constraints, bounds and the three-stage objective. It covers CAP-M-001 (an explicit algebraic
formulation), CAP-M-004 (the lexicographic objective) and CAP-M-005 (finite, justified bounds).
How the model is solved, and how far the solution method departs from it, is in
[method_report.md](method_report.md).

The code is `capstone/model/network_model.py`. Each block below names the Pyomo component that
implements it, so every equation can be checked against the code.

## 1. In one paragraph

The model plans 12 weekly periods for a multi-tier network. It decides how many lots to order on
each contract and lane, how much each recipe produces, how much each boundary source supplies, how
much stock each pool holds and how much demand is served. Every node–material **pool** keeps
quantity and value together: its unit cost is the weighted average of everything that entered it,
and everything leaving it carries that one unit cost. Quantities are linear with integers (lots,
minimum orders, minimum runs, on/off switches). Values are bilinear, because value = unit cost ×
quantity and the unit cost itself depends on the plan. Together that makes the model a
**mixed-integer nonlinear program (MINLP)**, solved lexicographically in three stages: unmet demand
first, then total plan cost, then a tie-break.

## 2. Index sets

| Set | Meaning | How it is built | BASE size |
|---|---|---|---:|
| $T = \{1,\dots,12\}$ | planning periods P01–P12, ordered; $t-1$ is the previous period | `planning_calendar` | 12 |
| $\mathcal{P}$ | pools $(n,k)$: node $n$ holding material $k$ | rows of `inventory_policies` | 159 |
| $\mathcal{R}$ | routes $(c,l)$: contract $c$ joined to every active lane $l$ from its seller to its buyer | active contracts with an active Incoterm, non-suspended approvals, active lanes | 159 |
| $\mathcal{S} \subseteq \mathcal{R}\times T$ | shipment slots $(c,l,t)$ | route inside the contract's validity window and the approval's effective window, lane capacity $>0$, and arrival $t+L_{clt} \le 12$ | 1,362 |
| $\mathcal{C}$ | contracts with at least one slot | | 138 |
| $\mathcal{J}$ | production slots $(r,t)$ | active recipe inside its effective window, with a conversion cost and capacity $>0$ | 624 |
| $\mathcal{B}$ | boundary-source slots $(n,k,t)$ | `source_capacity` rows with capacity $>0$ and at least one active price quote | 264 |
| $\mathcal{G}$ | shared capacity groups $(g,t)$ with members $r$ and coefficient $\kappa_{rg}$ | `transformation_capacity.shared_capacity_group_id` | 228 |
| $\mathcal{X}$ | EXCLUSIVE recipe groups (alternatives, at most one runs per period) | `transformation_recipes.activation_mode` | 2 |
| $\mathcal{D}$ | demand points $(n,k,t)$ with positive demand | `terminal_demand` | 224 |

Flow indices used in the pool balance, for a pool $(n,k)$ in period $t$:

- $\mathcal{S}^{\text{in}}_{nkt}$: slots whose buyer pool is $(n,k)$ and that **arrive** in $t$;
- $\mathcal{S}^{\text{out}}_{nkt}$: slots whose seller pool is $(n,k)$ and that are **dispatched** in $t$;
- $\mathcal{J}^{\text{out}}_{nkt}$: recipes at $n$ producing $k$ in $t$;
- $\mathcal{J}^{\text{in}}_{nkt}$: recipes at $n$ consuming $k$ in $t$.

Lead time in whole weeks: $L_{clt} = \lceil (h_c + \tau_{lt}) / 7 \rceil$, where $h_c$ is the contract
handling days and $\tau_{lt}$ the lane transit days after disruption impacts. Arrival period
$a(c,l,t) = t + L_{clt}$. Slots that would arrive after P12 are not created, so nothing is in
transit at the end of the horizon.

## 3. Parameters

All money is in EUR. A non-EUR amount is converted at its own period's rate $\phi_{\text{cur},t}$
(dispatch period for shipments, production period for conversion costs). A contract's activation
cost uses the P01 rate. Disruption impacts (none in BASE) scale capacity, transit, cost and
demand per period before any parameter below is formed.

| Symbol | Meaning | Source column |
|---|---|---|
| $m_{c}$ | order multiple (units per lot) | `supply_contracts.order_multiple` |
| $q^{\min}_c$ | minimum order quantity | `minimum_order_quantity` |
| $K_{lt}$ | lane capacity per period | `shipping_lanes.weekly_capacity` × impact |
| $\sigma_c$ | maximum approved share of the buyer pool's receipts (blank = no cap) | `maximum_approved_share` |
| $U^{R}_{rt}, U^{S}_{rt}$ | regular and surge output capacity | `transformation_capacity` × (1 − downtime) × impact |
| $U^{R}_{gt}, U^{S}_{gt}$ | shared regular and surge budget of group $g$ | same, at group level |
| $r^{\min}_r$ | minimum run quantity | `minimum_run_quantity` |
| $\alpha_{rk}, y_r$ | input $k$ per unit output; yield | `transformation_inputs`, `yield_rate` |
| $B^{R}_{nkt}, B^{S}_{nkt}, b^{\min}_{nkt}$ | source regular / surge capacity, minimum supply | `source_capacity` |
| $\bar p_{nkt}$ | source unit value: mean EUR price of the active boundary contracts selling $(n,k)$ in $t$ | `external_source_prices` |
| $\pi^{B}_{nkt}$ | source surge premium per unit | `surge_unit_premium` |
| $I^{0}_{nk}, V^{0}_{nk}$ | opening quantity and opening book value | `opening_inventory` |
| $\bar I_{nk}$ | maximum storage (0 when the pool may not hold stock) | `maximum_storage_quantity`, `allow_inventory_flag` |
| $SS_{nkt}$ | safety-stock floor: HARD from P01; SOFT only if the policy enforces it | `inventory_policies` + policy `resilience` |
| $d_{nkt}$ | demand | `terminal_demand` |
| $w_{nkt}$ | shortage weight: service weight (or the policy's priority-class override) × plant priority when the policy basis is `SERVICE_WEIGHT_X_PLANT_PRIORITY` | `terminal_demand`, `plants`, policy |
| $\theta^{F}_c,\theta^{I}_c,\theta^{D}_c \in\{0,1\}$ | buyer pays main carriage / insurance / import duty, from the contract's Incoterm | `incoterm_rules` |
| $f_{lt}, F_{lt}$ | variable freight per unit; fixed cost per shipment | `shipping_lanes` × FX |
| $F^{\text{ord}}_c$ | fixed order cost | `supply_contracts` × FX |
| $\iota_c$ | insurance rate on goods value | `insurance_rate_pct_of_goods` |
| $\delta_{clt}$, basis | duty rate for origin country → destination country × material family in $t$; on goods, or goods + freight | `import_duty_rates` |
| $\gamma_{rt}, \eta^{V}_{rt}, \eta^{F}_{rt}, \Sigma_{rt}$ | conversion per unit, variable and fixed eligible overhead, setup (0 unless `setup_required_flag`) | `conversion_costs` × FX |
| $\mu_{rt}$ | markup rate | `conversion_costs.markup_rate` |
| $\pi^{J}_{rt}$ | surge conversion premium per unit | `surge_conversion_premium` |
| $A_c$ | horizon activation cost | `horizon_activation_cost` × P01 FX |
| $h_{nk}$ | holding cost per unit per week | `holding_cost_eur_per_unit_week` |

## 4. Decision variables

Layer 1 (quantities) is in `build_model`; layer 2 (values) is in `build_value_model`.

| Variable | Domain and bounds | Meaning |
|---|---|---|
| $z_{clt}$ | $\mathbb{Z}_{\ge 0}$, $\le \lfloor K_{lt}/m_c \rfloor$ | lots ordered (`lots`) |
| $x_{clt} = m_c\,z_{clt}$ | expression | units shipped |
| $u_{clt}$ | $\{0,1\}$ | an order is placed on this slot (`use`) |
| $v_c$ | $\{0,1\}$ | contract activated for the horizon (`contract_on`) |
| $p^{R}_{rt},\ p^{S}_{rt}$ | $[0, U^{R}_{rt}],\ [0, U^{S}_{rt}]$ | regular and surge output (`reg`, `sur`) |
| $o_{rt} = p^{R}_{rt} + p^{S}_{rt}$ | expression | total output |
| $\rho_{rt}$ | $\{0,1\}$ | recipe runs (`run`) |
| $b^{R}_{nkt},\ b^{S}_{nkt}$ | $[0, B^{R}_{nkt}],\ [0, B^{S}_{nkt}]$ | regular and surge boundary supply (`sreg`, `ssur`) |
| $\beta_{nkt}$ | $\{0,1\}$ | source used (`son`) |
| $I_{nkt}$ | $[SS_{nkt},\ \max(\bar I_{nk}, SS_{nkt})]$ | closing stock (`inv`) |
| $s_{nkt}$ | $[0, d_{nkt}]$ | demand served (`serve`) |
| $c_{nkt}$ | $[0, 10^9]$ | pool unit cost, EUR/unit (`unit_cost`) |
| $V_{nkt}, C_{nkt}$ | $[0, 10^9]$ | pool value before outflows; closing value (`pool_value`, `closing_value`) |
| $R_{clt}, Q_{rt}$ | $[0, 10^9]$ | receipt value of a shipment; output value of a production run (`receipt_value`, `output_value`) |

## 5. Constraints

### 5.1 Ordering and shipping

$$
\begin{aligned}
& x_{clt} \ge q^{\min}_c\,u_{clt} && \forall (c,l,t)\in\mathcal{S} && \text{minimum order (`min\_order`)}\\
& x_{clt} \le K_{lt}\,u_{clt} && \forall (c,l,t)\in\mathcal{S} && \text{no order, no shipment (`order\_switch`)}\\
& u_{clt} \le v_c && \forall (c,l,t)\in\mathcal{S} && \text{only on an activated contract (`contract\_activation`)}\\
& \textstyle\sum_{c:(c,l,t)\in\mathcal{S}} x_{clt} \le K_{lt} && \forall (l,t) && \text{shared lane capacity (`lane\_capacity`)}\\
& \textstyle\sum_{(l,t)} x_{clt} \le \sigma_c \sum_{(c',l',t')\,\in\,\mathcal{S}^{\text{in}}_{\text{buyer}(c)}} x_{c'l't'} && \forall c: \sigma_c \text{ given} && \text{approval share over the horizon (`approval\_share`)}
\end{aligned}
$$

Order multiples hold by construction ($x = m_c z$, $z$ integer).

### 5.2 Production

$$
\begin{aligned}
& o_{rt} \le (U^{R}_{rt}+U^{S}_{rt})\,\rho_{rt},\qquad o_{rt} \ge r^{\min}_r\,\rho_{rt} && \forall (r,t)\in\mathcal{J} && \text{(`run\_switch`, `min\_run`)}\\
& \textstyle\sum_{r\in g} \kappa_{rg}\,p^{R}_{rt} \le U^{R}_{gt},\quad \sum_{r\in g} \kappa_{rg}\,p^{S}_{rt} \le U^{S}_{gt} && \forall (g,t)\in\mathcal{G} && \text{(`shared\_regular`, `shared\_surge`)}\\
& \textstyle\sum_{r\in X} \rho_{rt} \le 1 && \forall X\in\mathcal{X},\ t && \text{EXCLUSIVE alternatives (`exclusive`)}
\end{aligned}
$$

### 5.3 Boundary sources

$$
b^{R}_{nkt}+b^{S}_{nkt} \le (B^{R}_{nkt}+B^{S}_{nkt})\,\beta_{nkt},\qquad
b^{R}_{nkt}+b^{S}_{nkt} \ge b^{\min}_{nkt}\,\beta_{nkt}\qquad \forall (n,k,t)\in\mathcal{B}
\quad\text{(`source\_switch`, `min\_supply`)}
$$

### 5.4 Pool quantity balance (`balance`)

For every pool $(n,k)$ and period $t$, with $I_{nk0} = I^{0}_{nk}$:

$$
I_{nkt} = I_{nk,t-1}
+ \underbrace{\sum_{\mathcal{S}^{\text{in}}_{nkt}} x_{clt'} + \sum_{\mathcal{J}^{\text{out}}_{nkt}} o_{rt} + b^{R}_{nkt}+b^{S}_{nkt}}_{\text{inflow } \text{IN}_{nkt}}
- \underbrace{\sum_{\mathcal{S}^{\text{out}}_{nkt}} x_{clt} + \sum_{\mathcal{J}^{\text{in}}_{nkt}} \frac{\alpha_{rk}}{y_r}\,o_{rt} + s_{nkt}}_{\text{outflow}}
$$

Terms that don't exist for a pool are zero. Safety stock and storage limits are the bounds on
$I_{nkt}$ (section 6), so a HARD floor is a hard constraint.

### 5.5 Recursive weighted-average value (layer 2)

Write $\bar Q_{nkt} = I_{nk,t-1} + \text{IN}_{nkt}$ for the quantity in the pool before outflows.
Goods value of a shipment leaving its seller pool $(n_c, k)$ at the seller's unit cost in the
dispatch period: $G_{clt} = c_{n_c k t}\,x_{clt}$.

**Receive** (`receipt`): only the costs the buyer pays under the contract's Incoterm are added.

$$
R_{clt} = G_{clt} + \theta^{F}_c f_{lt} x_{clt} + \theta^{I}_c \iota_c G_{clt}
+ \theta^{D}_c \delta_{clt}\big(G_{clt} + [\text{basis}=\text{goods+freight}]\,\theta^{F}_c f_{lt} x_{clt}\big)
+ \theta^{F}_c F_{lt} u_{clt} + F^{\text{ord}}_c u_{clt}
$$

**Make** (`transformation`): markup is applied once, to inputs + conversion + setup + overhead, and
never to surge, freight, duty, insurance or an earlier markup.

$$
Q_{rt} = (1+\mu_{rt})\Big(\sum_k c_{nkt}\frac{\alpha_{rk}}{y_r} o_{rt} + \gamma_{rt} o_{rt} + \Sigma_{rt}\rho_{rt}
+ \eta^{F}_{rt}\rho_{rt} + \eta^{V}_{rt} o_{rt}\Big) + \pi^{J}_{rt} p^{S}_{rt}
$$

**Pool** (`pool_value_balance`, `average_cost`), with $C_{nk0} = V^{0}_{nk}$:

$$
V_{nkt} = C_{nk,t-1} + \sum_{\mathcal{S}^{\text{in}}_{nkt}} R_{clt'} + \sum_{\mathcal{J}^{\text{out}}_{nkt}} Q_{rt}
+ \bar p_{nkt}\,(b^{R}_{nkt}+b^{S}_{nkt}) + \pi^{B}_{nkt} b^{S}_{nkt},
\qquad V_{nkt} = c_{nkt}\,\bar Q_{nkt}
$$

(when $\bar Q_{nkt} = 0$ the unit cost is set to 0; nothing leaves an empty pool).

**Leave** (`closing`): $C_{nkt} = c_{nkt}\,I_{nkt}$. Served value is $\sum_{\mathcal{D}} c_{nkt}\,s_{nkt}$.

The products $c\cdot x$, $c\cdot o$, $c\cdot I$, $c\cdot s$ and $c\cdot\bar Q$ are bilinear in two
decision variables. This is what makes the model an MINLP and not a MILP.

## 6. Bounds and why each is finite (CAP-M-005)

Every variable has a finite lower and upper bound taken from the data. Every nonlinear term is a
product of two bounded variables, so it is bounded too.

| Variable | Bound | Justification |
|---|---|---|
| lots $z$ | $\lfloor K_{lt}/m_c \rfloor$ (BASE max 160) | a slot can't carry more than its lane's capacity, so more lots are never feasible |
| shipment $x$ | $K_{lt}$ | implied by $z$; `order_switch` makes it explicit |
| binaries $u, v, \rho, \beta$ | $\{0,1\}$ | |
| output $p^R, p^S$ | the recipe's regular / surge capacity after downtime and impacts | physical capacity |
| source $b^R, b^S$ | source regular / surge capacity after downtime | physical capacity |
| stock $I$ | lower = safety-stock floor (0 if none), upper = maximum storage, or the floor when the floor is higher | storage is physical; if a HARD floor is above storage, the floor wins so the model stays solvable, and the independent validator reports the storage breach |
| served $s$ | demand $d_{nkt}$ | service above demand has no meaning |
| values $c, V, C, R, Q$ | $[0, 10^{9}]$ EUR (`VALUE_BOUND`) | every cost and price in the data is non-negative, so values are $\ge 0$. BASE's whole plan is worth about 4.4 M EUR and its dearest pool unit cost is about 1,008 EUR, so $10^9$ is far above any reachable value while still finite. A run that reached the bound would show in the independent check as a value residual. |

The independent validator measures the largest bound breach of every solved plan
(`maximum_bound_violation`; 5.7 × 10⁻¹⁴ on the BASE run, i.e. round-off only).

## 7. Objective: three stages in strict order (CAP-M-004)

$$
\begin{aligned}
\textbf{Stage 1 (5a, serve customers):}\quad & \Phi_1^{*} = \min\ \textstyle\sum_{\mathcal{D}} w_{nkt}\,(d_{nkt} - s_{nkt})\\[4pt]
\textbf{Stage 2 (5b, lowest total cost):}\quad & \Phi_2^{*} = \min\ \underbrace{\textstyle\sum_{\mathcal{D}} c_{nkt}s_{nkt}}_{\text{served value}}
+ \underbrace{\textstyle\sum_{\mathcal{P}} C_{nk,12}}_{\text{closing value}}
+ \underbrace{\textstyle\sum_{\mathcal{C}} A_c v_c + \sum_{\mathcal{P},T} h_{nk} I_{nkt}}_{\text{non-capitalised cost}}\\
& \text{s.t. } \Phi_1 \le \Phi_1^{*} + \varepsilon_1\\[4pt]
\textbf{Stage 3 (5c, choose among equals):}\quad & \min\ \omega_s \textstyle\sum_{\mathcal{P}} I_{nk,12}
+ \omega_a\big(\sum u + \sum \rho + \sum \beta + \sum v\big)\\
& \text{s.t. } \Phi_1 \le \Phi_1^{*} + \varepsilon_1,\quad \Phi_2 \le \Phi_2^{*} + \max(10^{-3}, \lambda\,|\Phi_2^{*}|)
\end{aligned}
$$

- $\varepsilon_1 = 10^{-8}$ (absolute). $\lambda$ is the policy's `stage_2_lock_relative`
  (DEFAULT $10^{-7}$, about 0.44 EUR on BASE; the policy schema caps it at 5 %).
- $\omega_s, \omega_a$ are the policy's `tiebreak_weights` (DEFAULT 1 and 1).
- The shortage weights $w$ follow the policy's `shortage_weights` (basis and priority-class
  overrides), so stage 1 can be re-weighted without changing code or data (CAP-F-016).
- `SHORTAGE` penalties in the data are reported in the cost ledger but are not in stage 2: service
  is already settled by stage 1, so pricing it again would double-count it.

**Why the order.** Stage 1 is locked before cost is considered, so no saving can be bought with
lost service. Stage 2 is locked before the tie-break, so the tie-break can't cost money. The
tie-break only chooses between plans that are equal on both: the one with less stock left over at
P12 and fewer orders, runs, sources and contracts switched on.

### 7.1 Stage 2 as total realised cost

Value is conserved through every pool: whatever enters (opening value, purchases, every
capitalised cost) leaves as served value or closing value, because nothing is in transit at P12
(section 2). So

$$
\text{served value} + \text{closing value} = \textstyle\sum_{\mathcal{P}} V^{0}_{nk} + \text{all capitalised costs},
$$

and opening value is a constant. Stage 2 is therefore the **total realised cost** of the plan:
purchases, freight, insurance, duty, fixed order and shipment costs, conversion, setup, overhead,
markup and surge (capitalised), plus activation and holding (not capitalised). That identity is
what lets the solution method optimise stage 2 without the bilinear value equations; see
[method_report.md](method_report.md).

## 8. Size of the BASE instance

Counted from the built model (`build_model` on BASE):

| | Count |
|---|---:|
| Variables | 7,658 |
| of which integer or binary | 3,750 (lots 1,362; order switches 1,362; recipe runs 624; sources 264; contracts 138) |
| Linear constraints (layer 1) | 8,625 |
| Pool–period balances | 1,908 (159 pools × 12 periods) |
| Value-layer variables (layer 2, plan fixed) | one unit cost, pool value and closing value per pool–period, plus one value per shipment and run made |

## 9. Interpretations the data pack leaves open

Each is a policy or model choice, written down and checked against the BASE reference solution as
**calibration evidence only**. The model never reads the reference.

| Rule | Choice | Evidence |
|---|---|---|
| Lead time | $\lceil$(handling + transit days) / 7$\rceil$ | reproduces every BASE reference pool balance exactly |
| Boundary source value | mean EUR price of the active boundary contracts for that pool and period | reproduces the reference EXTERNAL_PURCHASE exactly |
| Approval share cap | over the horizon, not per period | the reference breaks the per-period version 67 times |
| Safety stock | HARD enforced; SOFT and REPORT_ONLY reported unless the policy enforces SOFT | the reference respects HARD, not SOFT |
| Setup cost | only when `setup_required_flag` is true | one non-setup recipe carries a 21.9 M "setup" |
| Activation FX | P01 rate | 129 EUR (0.1 %) below the reference; the exact rule isn't recoverable |
| Surge premium currency | source premium in EUR; recipe premium in the conversion-cost currency | the tables have no currency column; BASE uses no surge |

## 10. Where to check it

- Code: `capstone/model/network_model.py` (`build_model`, `build_value_model`, `solve_lexicographic`).
- Miniature fixture: `capstone/model/fixture_model.py` solves the same two layers on the fixture and
  matches its published control totals (`test_fixture_totals_reproduced`).
- Three stages in order: `test_three_stages_in_lexicographic_order_with_status_and_time`.
- Shortage weights from the policy: `test_shortage_weights_follow_the_policy`.
