"""Follow the links between fixture tables to find out what a node sells.

Usage:
    python capstone/learning/node_lookup.py              # defaults to NODE-0001
    python capstone/learning/node_lookup.py NODE-0003
"""
import sys
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[2] / "data" / "miniature_fixture" / "inputs"


def load(table):
    return pd.read_csv(DATA / f"{table}.csv")


nodes = load("network_nodes")
approvals = load("material_flow_approvals")
materials = load("materials")
contracts = load("supply_contracts")
prices = load("external_source_prices")

node_id = sys.argv[1] if len(sys.argv) > 1 else "NODE-0001"

# Step 1: the node itself (network_nodes)
node = nodes.loc[nodes["node_id"] == node_id].iloc[0]
print(f"{node_id}: {node['node_name']}")
print(f"  tier={node['node_tier']}  country={node['country_code']}  "
      f"boundary={node['external_boundary_flag']}")

# Step 2: what it is approved to sell (material_flow_approvals)
sells = approvals.loc[approvals["seller_node_id"] == node_id,
                      ["approval_id", "buyer_node_id", "material_id"]]

# Step 3: what that material is (materials)
sells = sells.merge(
    materials[["material_id", "material_name", "material_stage", "uom"]],
    on="material_id",
)

# Step 4: the contract on each approval (supply_contracts)
sells = sells.merge(
    contracts[["approval_id", "contract_id", "incoterm_code"]],
    on="approval_id",
)

# Step 5: the external price in P01 (external_source_prices)
p01 = prices.loc[prices["period_id"] == "P01",
                 ["contract_id", "material_id", "unit_price", "currency"]]
sells = sells.merge(p01, on=["contract_id", "material_id"], how="left")

print()
print(sells.to_string(index=False))
