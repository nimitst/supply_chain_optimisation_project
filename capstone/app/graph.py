"""Supply graph (CAP-F-011, F-012, F-013): the network of one dataset as nodes in tier
columns (Tier 4 -> Tier 3 -> Tier 2 -> Tier 1 -> Plant) joined by approved material flows.

  locate     resolve()      a node, supplier, plant or material by ID or name
  traverse   trace()        upstream and downstream from the focus; with a material, the
                            trace follows recipes, so a plant's demand for a part leads back
                            through the components it is made from
  facts      node_facts()   the business facts held about a node
  results    flows()        solved shipment quantities per arc, from a run's evidence files
  changes    affected()     nodes and arcs that a draft's change set touches

Works on any data source with read(table) -> DataFrame: PublishedVersion, MasterLineage
(the current draft) or a folder of CSVs.
"""
import math
import re
from collections import defaultdict
from pathlib import Path

import pandas as pd

TIERS = ["TIER_4", "TIER_3", "TIER_2", "TIER_1", "PLANT"]
TIER_LABELS = {"TIER_4": "Tier 4", "TIER_3": "Tier 3", "TIER_2": "Tier 2", "TIER_1": "Tier 1", "PLANT": "Plants"}

# SVG geometry
BOX_W, BOX_H, COL_W, ROW_H, TOP, LEFT = 176, 34, 232, 44, 36, 8

IDS = re.compile(r"\b(NODE|SUP|LANE|APR|CTR|RCP)-\d+\b")


def _records(df):
    """DataFrame rows as dicts, with missing values as None."""
    return [{k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()}
            for row in df.to_dict("records")]


class SupplyGraph:
    def __init__(self, source):
        read = lambda table: _records(source.read(table))
        self.suppliers = {r["supplier_id"]: r for r in read("supplier_organisations")}
        self.nodes = {r["node_id"]: r for r in read("network_nodes")}
        self.plants = {r["plant_id"]: r for r in read("plants")}
        self.materials = {r["material_id"]: r for r in read("materials")}
        self.lanes = {r["lane_id"]: r for r in read("shipping_lanes")}
        self.approvals = {r["approval_id"]: r for r in read("material_flow_approvals")}
        self.contracts = {r["contract_id"]: r["approval_id"] for r in read("supply_contracts")}

        inputs = defaultdict(list)
        for r in read("transformation_inputs"):
            inputs[r["recipe_id"]].append(r["input_material_id"])
        self.recipes = defaultdict(list)          # node -> [{recipe_id, output, inputs}]
        self.recipe_node = {}
        for r in read("transformation_recipes"):
            self.recipes[r["node_id"]].append({"recipe_id": r["recipe_id"], "output": r["output_material_id"],
                                               "inputs": inputs[r["recipe_id"]]})
            self.recipe_node[r["recipe_id"]] = r["node_id"]

        self.demand = defaultdict(float)           # (plant, material) -> quantity over the horizon
        for r in read("terminal_demand"):
            self.demand[(r["plant_id"], r["material_id"])] += r["demand_quantity"]

        # Arcs: one per (seller, buyer) pair that has at least one approved material flow
        self.arcs = defaultdict(lambda: {"materials": set(), "approvals": [], "lanes": []})
        self.flows_in, self.flows_out = defaultdict(list), defaultdict(list)
        for a in self.approvals.values():
            arc = self.arcs[(a["seller_node_id"], a["buyer_node_id"])]
            arc["materials"].add(a["material_id"])
            arc["approvals"].append(a["approval_id"])
            self.flows_out[a["seller_node_id"]].append(a)
            self.flows_in[a["buyer_node_id"]].append(a)
        for lane in self.lanes.values():
            key = (lane["origin_node_id"], lane["destination_node_id"])
            if key in self.arcs:
                self.arcs[key]["lanes"].append(lane)

    # ------------------------------------------------------------------ locate
    def entities(self):
        """(id, label) of everything the search box can find."""
        out = [(n, f"{r['node_name']} ({TIER_LABELS.get(r['node_tier'], r['node_tier'])})")
               for n, r in sorted(self.nodes.items())]
        out += [(s, f"{r['supplier_name']} (supplier)") for s, r in sorted(self.suppliers.items())]
        out += [(m, f"{r['material_name']} (material)") for m, r in sorted(self.materials.items())]
        return out

    def resolve(self, text):
        """('node' | 'supplier' | 'material', id), or None. Accepts an ID, 'ID - label' or part of a name."""
        text = (text or "").strip()
        if not text:
            return None
        token = text.split()[0].upper()
        for kind, table in (("node", self.nodes), ("supplier", self.suppliers), ("material", self.materials)):
            if token in table:
                return kind, token
        needle = text.lower()
        for kind, table, name in (("node", self.nodes, "node_name"), ("supplier", self.suppliers, "supplier_name"),
                                  ("material", self.materials, "material_name")):
            for key, r in sorted(table.items()):
                if needle in str(r[name]).lower():
                    return kind, key
        return None

    def focus_nodes(self, kind, key):
        if kind == "node":
            return {key}
        if kind == "supplier":
            return {n for n, r in self.nodes.items() if r["supplier_id"] == key}
        if kind == "material":
            return {n for n in self.nodes if self._handles(n, key)}
        return set()

    def _handles(self, node, material):
        return (any(a["material_id"] == material for a in self.flows_in[node] + self.flows_out[node])
                or any(r["output"] == material or material in r["inputs"] for r in self.recipes[node]))

    # ---------------------------------------------------------------- traverse
    def trace(self, nodes, material=None):
        """Upstream and downstream of the focus: (up_nodes, up_arcs, down_nodes, down_arcs).
        Without a material: everything connected by any arc. With one: only the arcs that carry
        that material, following recipes to the inputs it is made from (up) and the outputs
        it goes into (down)."""
        if material:
            starts = [(n, material) for n in nodes]
            return (*self._trace_material(starts, up=True), *self._trace_material(starts, up=False))
        return (*self._trace_any(nodes, up=True), *self._trace_any(nodes, up=False))

    def _trace_any(self, start, up):
        seen, arcs, stack = set(), set(), list(start)
        while stack:
            node = stack.pop()
            for a in (self.flows_in[node] if up else self.flows_out[node]):
                nxt = a["seller_node_id"] if up else a["buyer_node_id"]
                arcs.add((a["seller_node_id"], a["buyer_node_id"]))
                if nxt not in seen and nxt not in start:
                    seen.add(nxt)
                    stack.append(nxt)
        return seen, arcs

    def _trace_material(self, starts, up):
        seen, nodes, arcs, stack = set(), set(), set(), list(starts)
        focus = {n for n, _ in starts}
        while stack:
            node, mat = stack.pop()
            if (node, mat) in seen:
                continue
            seen.add((node, mat))
            if node not in focus:
                nodes.add(node)
            for r in self.recipes[node]:                    # made here from / turned here into
                if up and r["output"] == mat:
                    stack.extend((node, m) for m in r["inputs"])
                elif not up and mat in r["inputs"]:
                    stack.append((node, r["output"]))
            for a in (self.flows_in[node] if up else self.flows_out[node]):
                if a["material_id"] == mat:
                    arcs.add((a["seller_node_id"], a["buyer_node_id"]))
                    stack.append((a["seller_node_id"] if up else a["buyer_node_id"], mat))
        return nodes, arcs

    # ------------------------------------------------------------------- facts
    def node_facts(self, node):
        r = self.nodes[node]
        sup = self.suppliers.get(r["supplier_id"]) if r["supplier_id"] else None
        name = lambda m: self.materials.get(m, {}).get("material_name", m)
        lanes = lambda pairs: [l for p in pairs for l in self.arcs[p]["lanes"]]
        return {
            "node": r,
            "supplier": sup,
            "plant": self.plants.get(node),
            "makes": [{"recipe_id": x["recipe_id"], "output": x["output"], "output_name": name(x["output"]),
                       "inputs": [(m, name(m)) for m in x["inputs"]]} for x in self.recipes[node]],
            "sells": sorted(((a["buyer_node_id"], a["material_id"], name(a["material_id"]), a["approval_status"],
                              a["maximum_approved_share"]) for a in self.flows_out[node])),
            "buys": sorted(((a["seller_node_id"], a["material_id"], name(a["material_id"]), a["approval_status"],
                             a["maximum_approved_share"]) for a in self.flows_in[node])),
            "lanes_out": lanes({(node, a["buyer_node_id"]) for a in self.flows_out[node]}),
            "lanes_in": lanes({(a["seller_node_id"], node) for a in self.flows_in[node]}),
            "demand": sorted(((m, name(m), round(q, 2)) for (p, m), q in self.demand.items() if p == node)),
        }

    # ------------------------------------------------------------------ results
    def flows(self, run_dir):
        """{(seller, buyer): {"quantity": total, "materials": {material: quantity}}} from a run's
        solution/shipments.csv, or None when the run has no shipments file."""
        path = Path(run_dir) / "solution" / "shipments.csv"
        if not path.exists():
            return None
        out = defaultdict(lambda: {"quantity": 0.0, "materials": defaultdict(float)})
        for s in pd.read_csv(path).itertuples():
            lane = self.lanes.get(s.lane_id)
            if lane is None or s.quantity <= 0:
                continue
            arc = out[(lane["origin_node_id"], lane["destination_node_id"])]
            arc["quantity"] += s.quantity
            arc["materials"][s.material_id] += s.quantity
        return dict(out)

    # ------------------------------------------------------------------ changes
    def affected(self, changes):
        """Nodes and arcs touched by change-set rows (drafts.change_set): every node, supplier,
        lane, approval, contract or recipe ID in the key or the old or new value."""
        nodes, arcs = set(), set()
        for c in changes:
            text = " ".join(str(c.get(f) or "") for f in ("business_key", "old_value", "new_value"))
            for m in IDS.finditer(text):
                ident = m.group(0)
                kind = m.group(1)
                if kind == "NODE":
                    nodes.add(ident)
                elif kind == "SUP":
                    nodes |= self.focus_nodes("supplier", ident)
                elif kind == "RCP" and ident in self.recipe_node:
                    nodes.add(self.recipe_node[ident])
                elif kind == "LANE" and ident in self.lanes:
                    lane = self.lanes[ident]
                    arcs.add((lane["origin_node_id"], lane["destination_node_id"]))
                elif kind in ("APR", "CTR"):
                    a = self.approvals.get(self.contracts.get(ident) if kind == "CTR" else ident)
                    if a:
                        arcs.add((a["seller_node_id"], a["buyer_node_id"]))
        nodes |= {n for arc in arcs for n in arc}
        return nodes & set(self.nodes), arcs

    # ------------------------------------------------------------------- layout
    def layout(self):
        """{node: (x, y)}: one column per tier; within a column, nodes ordered by the average
        position of their neighbours (a few sweeps each way), which keeps arcs short."""
        cols = [sorted(n for n, r in self.nodes.items() if r["node_tier"] == t) for t in TIERS]
        pos = lambda col: {n: i for i, n in enumerate(col)}
        preds, succs = defaultdict(set), defaultdict(set)
        for s, b in self.arcs:
            succs[s].add(b)
            preds[b].add(s)

        def order(col, neighbours, ref):
            def key(n):
                idx = [ref[m] for m in neighbours[n] if m in ref]
                return (sum(idx) / len(idx) if idx else len(ref), n)
            return sorted(col, key=key)

        for _ in range(4):
            for i in range(1, len(cols)):
                cols[i] = order(cols[i], preds, pos(cols[i - 1]))
            for i in range(len(cols) - 2, -1, -1):
                cols[i] = order(cols[i], succs, pos(cols[i + 1]))

        tallest = max(len(c) for c in cols)
        out = {}
        for i, col in enumerate(cols):
            offset = (tallest - len(col)) * ROW_H / 2
            for j, n in enumerate(col):
                out[n] = (LEFT + i * COL_W, TOP + offset + j * ROW_H)
        return out, tallest

    def view(self, focus=None, material=None, flows=None, changed=(set(), set())):
        """Everything the template draws: nodes and arcs with their positions and classes,
        the SVG size, and the upstream / downstream lists."""
        coords, tallest = self.layout()
        focus = focus or set()
        up_n, up_a, down_n, down_a = self.trace(focus, material) if focus else (set(), set(), set(), set())
        changed_nodes, changed_arcs = changed
        top_flow = max((f["quantity"] for f in (flows or {}).values()), default=0)

        nodes = []
        for n, (x, y) in coords.items():
            r = self.nodes[n]
            role = ("focus" if n in focus else "up" if n in up_n else "down" if n in down_n
                    else "dim" if focus else "")
            nodes.append({"id": n, "x": x, "y": y, "name": r["node_name"], "tier": r["node_tier"],
                          "role": role, "changed": n in changed_nodes})

        arcs = []
        for (s, b), arc in sorted(self.arcs.items()):
            if s not in coords or b not in coords:
                continue
            (x1, y1), (x2, y2) = coords[s], coords[b]
            x1, y1, x2, y2 = x1 + BOX_W, y1 + BOX_H / 2, x2, y2 + BOX_H / 2
            mid = (x1 + x2) / 2
            role = ("up" if (s, b) in up_a else "down" if (s, b) in down_a
                    else "dim" if focus or (material and material not in arc["materials"]) else "")
            flow = (flows or {}).get((s, b))
            width = 1.5
            if flows is not None:
                width = 1.5 + 7 * math.sqrt(flow["quantity"] / top_flow) if flow and top_flow else 1
            arcs.append({"from": s, "to": b, "d": f"M{x1:.0f},{y1:.0f} C{mid:.0f},{y1:.0f} {mid:.0f},{y2:.0f} {x2:.0f},{y2:.0f}",
                         "role": role, "width": round(width, 1), "changed": (s, b) in changed_arcs,
                         "quantity": round(flow["quantity"], 2) if flow else (0 if flows is not None else None),
                         "materials": sorted(arc["materials"])})

        sort = lambda ns: sorted(ns, key=lambda n: (TIERS.index(self.nodes[n]["node_tier"]), n))
        return {"nodes": nodes, "arcs": arcs, "width": LEFT + (len(TIERS) - 1) * COL_W + BOX_W + LEFT,
                "height": TOP + tallest * ROW_H, "columns": [(LEFT + i * COL_W, TIER_LABELS[t]) for i, t in enumerate(TIERS)],
                "upstream": sort(up_n), "downstream": sort(down_n), "box_w": BOX_W, "box_h": BOX_H}
