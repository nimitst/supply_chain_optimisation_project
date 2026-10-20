"""Disruption impacts: turn disruption_impacts.csv rows into per-period effects.

The supplied stress packages (SCN-01..05) are BASE plus impact rows. The capacity,
lane and demand tables are unchanged; the impacts must be applied by the model.

Semantics (DATA_DICTIONARY, disruption_impacts):
  - a row applies in every period from start_period_id to end_period_id (inclusive)
  - availability_flag=false: the targeted capacity or lane is unavailable (factor 0)
  - capacity_multiplier: source and transformation capacity
  - lane_capacity_multiplier, transit_time_multiplier (applied to days, before the
    conversion to whole weeks): lanes
  - cost_multiplier: the targeted cost, narrowed by target_cost_component; external
    prices and conversion costs only change where scenario_sensitive_flag is true
  - demand_multiplier: terminal demand
  - target_material_id narrows a node-level impact to one material
  - impacts on the same thing in the same period multiply (ASSUMPTION; the supplied
    packages never overlap)
  - replacement_field/replacement_value is not supported yet and is refused rather
    than silently ignored (no supplied package uses it)

Target types: NODE, ORGANISATION, PARENT_GROUP and REGION expand to a set of nodes;
LANE, RECIPE, MATERIAL; EXTERNAL_PRICE (contract_id); CONVERSION_COST (recipe_id or
node_id|recipe_id); TERMINAL_DEMAND (plant_id|material_id).
"""
NODE_SCOPES = {"NODE", "ORGANISATION", "PARENT_GROUP", "REGION"}
LANE_COMPONENTS = {None: ("FREIGHT", "FIXED_SHIPMENT"), "FREIGHT": ("FREIGHT",), "FIXED_SHIPMENT": ("FIXED_SHIPMENT",)}
CONVERSION_COMPONENTS = ("CONVERSION", "SETUP", "OVERHEAD", "SURGE")


class ImpactError(ValueError):
    pass


class Impacts:
    def __init__(self, impacts, scenarios, nodes, suppliers, periods):
        active = set(scenarios.loc[scenarios["active_flag"].astype(bool), "scenario_id"])
        self.periods = periods
        self.rows = []
        for r in impacts.itertuples():
            if r.scenario_id not in active:
                continue
            if isinstance(r.replacement_field, str) and r.replacement_field:
                raise ImpactError(f"{r.impact_id}: replacement impacts aren't supported yet "
                                  f"({r.replacement_field}={r.replacement_value})")
            self.rows.append({
                "impact_id": r.impact_id, "type": r.target_entity_type, "target": r.target_entity_id,
                "nodes": self._nodes(r, nodes, suppliers),
                "material": r.target_material_id if isinstance(r.target_material_id, str) else None,
                "component": r.target_cost_component if isinstance(r.target_cost_component, str) else None,
                "periods": [t for t in periods if r.start_period_id <= t <= r.end_period_id],
                "available": bool(r.availability_flag),
                "capacity": r.capacity_multiplier, "lane_capacity": r.lane_capacity_multiplier,
                "transit": r.transit_time_multiplier, "cost": r.cost_multiplier, "demand": r.demand_multiplier,
                "notes": r.notes if isinstance(r.notes, str) else ""})

    @staticmethod
    def _nodes(r, nodes, suppliers):
        t, target = r.target_entity_type, r.target_entity_id
        if t == "NODE":
            return {target}
        if t == "ORGANISATION":
            return set(nodes.index[nodes["supplier_id"] == target])
        if t == "PARENT_GROUP":
            orgs = set(suppliers.index[suppliers["parent_group_id"] == target]) | {target}
            return set(nodes.index[nodes["supplier_id"].isin(orgs)])
        if t == "REGION":
            return set(nodes.index[nodes["region_code"] == target])
        return set()

    def _factor(self, matches, t, field, availability=True):
        f = 1.0
        for row in self.rows:
            if t in row["periods"] and matches(row):
                f *= (row[field] if (row["available"] or not availability) else 0.0)
        return f

    # ---- capacity ----
    def source_capacity(self, node, material, t):
        return self._factor(lambda r: (r["type"] in NODE_SCOPES and node in r["nodes"]
                                       and r["material"] in (None, material))
                            or (r["type"] == "MATERIAL" and r["target"] == material), t, "capacity")

    def recipe_capacity(self, recipe, node, output_material, t):
        return self._factor(lambda r: (r["type"] in NODE_SCOPES and node in r["nodes"]
                                       and r["material"] in (None, output_material))
                            or (r["type"] == "RECIPE" and r["target"] == recipe)
                            or (r["type"] == "MATERIAL" and r["target"] == output_material), t, "capacity")

    # ---- lanes ----
    def lane(self, lane_id, t):
        """(capacity factor, transit factor, {cost component: factor}) for one lane and dispatch period."""
        match = lambda r: r["type"] == "LANE" and r["target"] == lane_id
        costs = {}
        for comp in ("FREIGHT", "FIXED_SHIPMENT"):
            costs[comp] = self._factor(lambda r: match(r) and comp in LANE_COMPONENTS.get(r["component"], ()),
                                       t, "cost", availability=False)
        return (self._factor(match, t, "lane_capacity"), self._factor(match, t, "transit", availability=False), costs)

    # ---- demand and costs ----
    def demand(self, plant, material, t):
        return self._factor(lambda r: r["type"] == "TERMINAL_DEMAND" and r["target"] == f"{plant}|{material}",
                            t, "demand", availability=False)

    def price(self, contract, seller, material, t, sensitive):
        if not sensitive:
            return 1.0
        return self._factor(lambda r: r["component"] in (None, "EXTERNAL_PURCHASE") and (
            (r["type"] == "EXTERNAL_PRICE" and r["target"] == contract)
            or (r["type"] in NODE_SCOPES and seller in r["nodes"] and r["material"] in (None, material))),
            t, "cost", availability=False)

    def conversion(self, recipe, node, t, component, sensitive):
        if not sensitive:
            return 1.0
        return self._factor(lambda r: r["component"] in (None, component) and (
            (r["type"] == "CONVERSION_COST" and r["target"] in (recipe, f"{node}|{recipe}"))
            or (r["type"] == "RECIPE" and r["target"] == recipe)
            or (r["type"] in NODE_SCOPES and node in r["nodes"])), t, "cost", availability=False)

    def summary(self):
        """What was applied, for the run's evidence."""
        return [{k: v for k, v in r.items() if k != "nodes"} | {"nodes": sorted(r["nodes"])} for r in self.rows]

