// Shapes of the API responses this app uses (see /api/docs for the full API).

export interface Me {
  actor: string
  roles: string[]
}

export interface GraphNode {
  id: string
  x: number
  y: number
  name: string
  tier: string
  role: '' | 'focus' | 'up' | 'down' | 'dim'
  changed: boolean
}

export interface GraphArc {
  from: string
  to: string
  d: string
  role: '' | 'up' | 'down' | 'dim'
  width: number
  changed: boolean
  quantity: number | null
  materials: string[]
}

export interface Lane {
  lane_id: string
  origin_node_id: string
  destination_node_id: string
  transport_mode: string
  base_transit_days: number
  weekly_capacity: number
  reliability_score: number
  expedited_flag: boolean
}

// [site, material, material name, approval status, maximum share]
export type Approval = [string, string, string, string, number | null]

export interface NodeFacts {
  node: Record<string, string | number | boolean | null>
  supplier: Record<string, string | number | boolean | null> | null
  plant: Record<string, string | number | null> | null
  makes: { recipe_id: string; output: string; output_name: string; inputs: [string, string][] }[]
  buys: Approval[]
  sells: Approval[]
  lanes_in: Lane[]
  lanes_out: Lane[]
  demand: [string, string, number][]
}

export interface RunSummary {
  run_id: string
  label: string
  state?: string
  dataset_version_id?: string
}

export interface GraphResponse {
  view: {
    nodes: GraphNode[]
    arcs: GraphArc[]
    width: number
    height: number
    columns: [number, string][]
    upstream: string[]
    downstream: string[]
    box_w: number
    box_h: number
  }
  source: string
  lineage: string
  versions: string[]
  lineages: string[]
  solved: RunSummary[]
  run: RunSummary | null
  q: string
  found: { kind: 'node' | 'supplier' | 'material'; id: string } | null
  material: string
  facts: NodeFacts | null
  node_flows: { in: [string, number][]; out: [string, number][] } | null
  changes: { master_name: string; business_key: string; change_type: string; field_name: string;
             old_value: string; new_value: string }[]
  changed: { nodes: string[]; arcs: [string, string][] }
  error: string | null
  tiers: Record<string, string>
  entities: { id: string; label: string }[]
  materials: { id: string; name: string }[]
  node_names: Record<string, string>
  supplier?: Record<string, string | number | boolean | null> & { sites: string[] }
  material_facts?: Record<string, string | number | boolean | null>
}
