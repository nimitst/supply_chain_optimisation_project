"""Plain words for the end user (lead review, week 5): what each metric means, and what each
ID in a record key or field is called. One source for every screen, export and summary, so
the application, the CSVs and the reports say the same thing.

  GLOSSARY          metric name -> {label, explain, better}
  label(name)       the plain label of a metric
  Names(source)     ID -> name for one dataset: sites, materials, suppliers, contracts,
                    approvals, lanes, recipes and planning weeks
  Names.key(text)   'NODE-0035|MAT-0029|P01' -> 'Birmingham · Compact Motor Controller · week of 4 Jan 2027'

The explanations are written to be simple and still exact; tests check every metric the
screens show has one.
"""
import re
from datetime import date

# better: 'lower' or 'higher' when one direction is clearly better for the business, else None
_G = {
    # Service
    "service_rate": ("Demand met on time",
                     "Share of the plants' demand delivered in the week it was due, over the 12 planning weeks.", "higher"),
    "weighted_shortage": ("Unmet demand (priority-weighted)",
                          "Units not delivered when due, each counted by its priority (a critical part counts more "
                          "than a standard one). The planner makes this as small as possible before anything else; "
                          "0 means nothing was short.", "lower"),
    "served_quantity": ("Units delivered to plants", "Units of finished parts the plants received when due.", "higher"),
    "demand_quantity": ("Units the plants need", "Total demand of the plants over the 12 weeks.", None),
    "shortage_quantity": ("Units short", "Units the plants needed but did not get in the week they were due.", "lower"),
    "critical_service_rate": ("Critical parts delivered on time", "Share of demand for critical parts delivered when due.", "higher"),
    # Objective
    "stage_2_value_cost_eur": ("Total plan cost (EUR)",
                               "Value of the stock the plan starts with, plus everything it spends over the 12 weeks: "
                               "purchases, freight, duty, insurance, production, markup, contract set-up and storage. "
                               "Once demand is protected, the planner makes this as low as possible.", "lower"),
    "terminal_served_value_eur": ("Value delivered to plants (EUR)",
                                  "What the parts the plants received cost to get there: every part carries the cost "
                                  "of the materials, transport and production that went into it.", None),
    "served_value_eur": ("Value delivered to plants (EUR)",
                         "What the parts the plants received cost to get there: every part carries the cost of the "
                         "materials, transport and production that went into it.", None),
    "closing_inventory_value_eur": ("Stock value left at the end (EUR)",
                                    "What the stock still held after the last planning week (P12) cost to build up.", None),
    "noncapitalised_cost_eur": ("Contract set-up and storage cost (EUR)",
                                "One-off contract activation costs and stock-holding costs. These are paid, but don't "
                                "become part of any part's value.", "lower"),
    "incremental_spend_eur": ("Spent during the plan (EUR)", "Everything spent over the 12 weeks, excluding the opening stock.", "lower"),
    # Plan
    "closing_inventory_quantity": ("Stock left at the end (units)", "Units still in stock after the last planning week.", None),
    "average_inventory_quantity": ("Average stock held (units)", "Units in stock across all sites, averaged over the 12 weeks.", None),
    "shipped_quantity": ("Units shipped", "Units moved between sites on all lanes.", None),
    "expedited_quantity": ("Units sent express", "Units moved on express (premium) lanes: the main way to beat a transport delay.", None),
    "expedited_share": ("Share sent express", "Share of all shipped units that went on express lanes.", None),
    "quantity_weighted_lead_weeks": ("Average delivery time (weeks)", "Weeks from dispatch to arrival, averaged per unit shipped.", None),
    "active_shipments": ("Shipments sent", "Number of shipments (a contract on a lane in one week).", None),
    "active_contracts": ("Supply contracts used", "Contracts the plan uses at least once; each costs a one-off set-up fee.", None),
    "production_quantity": ("Units produced", "Units made by all production recipes.", None),
    "active_production_runs": ("Production runs", "Recipe-weeks in which something is made.", None),
    "surge_quantity": ("Units at surge capacity", "Units made or bought above normal capacity, at a premium.", "lower"),
    "boundary_source_quantity": ("Units bought from outside the network", "Raw material bought from external sources.", None),
    "total_source_quantity": ("Units bought from outside the network", "Raw material bought from external sources.", None),
    "total_surge_quantity": ("Units at surge capacity", "Units made or bought above normal capacity, at a premium.", "lower"),
}
COSTS = {
    "EXTERNAL_PURCHASE": ("Purchases from outside the network", "Price paid for raw material bought from external sources."),
    "FREIGHT": ("Freight", "Transport cost per unit shipped, when the buyer pays the main carriage."),
    "DUTY": ("Import duty", "Customs duty on goods crossing a border, when the buyer pays it."),
    "INSURANCE": ("Cargo insurance", "Insurance on goods in transit, when the buyer pays it."),
    "FIXED_ORDER": ("Order fees", "Fixed fee for each order placed on a contract."),
    "FIXED_SHIPMENT": ("Shipment fees", "Fixed fee for each shipment sent."),
    "CONVERSION": ("Production cost", "Cost of turning input materials into a part."),
    "SETUP": ("Production set-up", "Fixed cost of starting a production run."),
    "OVERHEAD": ("Production overhead", "Site overhead charged to production."),
    "SURGE": ("Surge premium", "Extra cost of making or buying above normal capacity."),
    "MARKUP": ("Supplier markup", "The margin a supplier adds on what it makes."),
    "HOLDING": ("Storage", "Cost of holding stock from week to week."),
    "ACTIVATION": ("Contract set-up", "One-off fee for using a supply contract at all."),
    "SHORTAGE": ("Shortage penalty (for reference only)",
                 "What unmet demand would cost by the data's penalty rates. Reported, never part of the total plan cost."),
}
for code, (lab, text) in COSTS.items():
    _G[f"cost_{code.lower()}_eur"] = (f"{lab} (EUR)", text, None)
    _G[code] = (lab, text, None)

GLOSSARY = {k: {"label": v[0], "explain": v[1], "better": v[2]} for k, v in _G.items()}

# Words the screens use for the method, also shown on the glossary page
TERMS = [
    ("Planning week (P01–P12)", "The plan covers 12 weeks, P01 starting Monday 4 January 2027."),
    ("Pool", "One material at one site in one week. Its stock is valued at the average cost of everything that went in."),
    ("Tie-break", "Among plans equally good on demand and total cost, the plan with the least stock left at the end and "
                  "the fewest contracts, shipments and production runs."),
    ("Data effect / policy effect", "Comparing two runs that differ only in the data shows a data effect; only in the "
                                    "planning policy, a policy effect."),
    ("Time-limited", "The solver stopped at its time limit with a valid plan that isn't proven to be the best possible."),
    ("Heuristic", "A method that finds good, checked plans but doesn't prove the best one; declared, never hidden."),
    ("Stale", "A newer dataset or policy version exists, or the one used was withdrawn: re-solve before acting."),
]


def label(name):
    return GLOSSARY.get(name, {}).get("label") or name.replace("_", " ")


def explain(name):
    return GLOSSARY.get(name, {}).get("explain", "")


# =============================================================================
# Names for IDs
# =============================================================================
ID = re.compile(r"\b(NODE|MAT|SUP|CTR|APR|LANE|RCP|RGP|SCN|DUTY|CRL|IMP|INC)-[\w-]+\b|\bP(0[1-9]|1[0-2])\b")


class Names:
    """ID -> plain name for one dataset. `source` has read(table) -> DataFrame (a published
    version, the draft, or a run's input CSVs)."""

    def __init__(self, source):
        def rows(table):
            try:
                df = source.read(table)
            except Exception:           # a table the source doesn't hold: no names from it
                return []
            return df.to_dict("records")
        self.site = {r["node_id"]: r["node_name"] for r in rows("network_nodes")}
        self.material = {r["material_id"]: r["material_name"] for r in rows("materials")}
        self.supplier = {r["supplier_id"]: r["supplier_name"] for r in rows("supplier_organisations")}
        self.approval = {r["approval_id"]: r for r in rows("material_flow_approvals")}
        self.contract = {r["contract_id"]: r["approval_id"] for r in rows("supply_contracts")}
        self.lane = {r["lane_id"]: r for r in rows("shipping_lanes")}
        self.recipe = {r["recipe_id"]: r for r in rows("transformation_recipes")}
        self.scenario = {r["scenario_id"]: r.get("scenario_name") or r.get("description") or "" for r in rows("disruption_scenarios")}
        self.week = {}
        for r in rows("planning_calendar"):
            d = date.fromisoformat(str(r["week_start_date"])[:10])
            self.week[r["period_id"]] = f"week of {d.day} {d.strftime('%b %Y')}"

    def _flow(self, a):
        return (f"{self.material.get(a['material_id'], a['material_id'])} from "
                f"{self.site.get(a['seller_node_id'], a['seller_node_id'])} to {self.site.get(a['buyer_node_id'], a['buyer_node_id'])}")

    def one(self, ident):
        """The name of one ID, or None when it isn't known."""
        ident = str(ident)
        if ident in self.site:
            return self.site[ident]
        if ident in self.material:
            return self.material[ident]
        if ident in self.supplier:
            return self.supplier[ident]
        if ident in self.week:
            return self.week[ident]
        if ident in self.contract and self.contract[ident] in self.approval:
            return f"contract for {self._flow(self.approval[self.contract[ident]])}"
        if ident in self.approval:
            return f"approval for {self._flow(self.approval[ident])}"
        if ident in self.lane:
            ln = self.lane[ident]
            return (f"{self.site.get(ln['origin_node_id'], ln['origin_node_id'])} → "
                    f"{self.site.get(ln['destination_node_id'], ln['destination_node_id'])}, {ln['transport_mode']}")
        if ident in self.recipe:
            r = self.recipe[ident]
            return (f"makes {self.material.get(r['output_material_id'], r['output_material_id'])} at "
                    f"{self.site.get(r['node_id'], r['node_id'])}")
        if ident in self.scenario and self.scenario[ident]:
            return self.scenario[ident]
        return None

    def key(self, text):
        """A business key in words: every known part named, unknown parts kept as they are."""
        if text is None:
            return ""
        parts = str(text).split("|")
        named = [self.one(p) for p in parts]
        if not any(named):
            return ""
        return " · ".join(n or p for p, n in zip(parts, named))

    def value(self, v):
        """A field value with its name: 'NODE-0035 (Birmingham)', or the value unchanged."""
        n = self.one(v) if isinstance(v, str) else None
        return f"{v} ({n})" if n else v
