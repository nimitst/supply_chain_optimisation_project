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
  detail: string
}

// One lane's facts in one planning week, after the dataset's disruption impacts.
// `shipped` is what the shown run dispatched on it that week (null without a run).
export interface LaneWeek {
  period: string
  capacity: number
  transit_days: number
  freight_per_unit: number
  disrupted: boolean
  shipped: number | null
}

export interface ArcLane {
  lane_id: string
  mode: string
  expedited: boolean
  distance_km: number
  transit_days: number
  weekly_capacity: number
  freight_per_unit: number
  fixed_shipment_cost: number
  currency: string
  reliability: number
  disruptions: string[]
  weeks: LaneWeek[]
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
  mid: [number, number]
  lanes: ArcLane[]
  disrupted: boolean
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
    periods: { id: string; start: string }[]
    period: string | null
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
  period: string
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

export type RunState = 'QUEUED' | 'RUNNING' | 'SUCCEEDED' | 'INFEASIBLE' | 'FAILED' | 'INTERRUPTED' | 'CANCELLED'
export const FINAL_STATES: RunState[] = ['SUCCEEDED', 'INFEASIBLE', 'FAILED', 'INTERRUPTED', 'CANCELLED']

export interface Run {
  run_id: string
  dataset_version_id: string
  policy_configuration_id: string
  method: Record<string, string | number>
  purpose: string
  requested_by: string
  requested_at: string
  state: RunState
  worker_id: string | null
  started_at: string | null
  heartbeat_at: string | null
  finished_at: string | null
  progress: string | null
  solver_status: string | null
  method_classification: string | null
  stage_1_status: string | null
  stage_1_shortage: number | null
  stage_2_value_cost: number | null
  validation_pass: boolean | null
  benchmark_pass: boolean | null
  artifact_dir: string | null
  message: string | null
  freshness: string | null
  label: string
}

export interface RunsResponse {
  runs: Run[]
  can_solve: { dataset_versions: string[]; policies: string[] }
}

export interface RunDetail {
  run: Run
  events: { occurred_at: string; from_state: string | null; to_state: string; message: string }[]
  evidence: string[]
  metrics: {
    service_rate: number
    served_quantity: number
    demand_quantity: number
    terminal_served_value_eur: number
    closing_inventory_value_eur: number
    noncapitalised_cost_eur: number
    resilience_metrics: Record<string, number>
  } | null
  bench: { reproduction_pass_flag: boolean; material_difference_explanation: string } | null
  exceptions: { exceptions: { exception_id: string; master: string; business_key: string; field: string;
    original_value: string; effective_value: string; approved_by: string; reason: string;
    affected_quantity: number }[] } | null
  solve: SolveStory | null
}

// How the solver reached the plan (run_metadata.json): three stages solved in order
export interface SolveStory {
  stages: { key: 'WEIGHTED_SHORTAGE' | 'REALISED_COST_PROXY' | 'SURPLUS_AND_ACTIVATION_TIEBREAK';
            value: number | null; status?: string; seconds?: number }[]
  stage_2_lock_relative: number | null
  tiebreak_weights: { terminal_surplus_per_unit: number; per_activation: number } | null
  iterations: number | null
  selected_iteration: number | null
  incumbent: number | null
  bound: number | null
  relative_gap: number | null
  status: string | null
  classification: string | null
  solver: string
  runtime_seconds: number | null
}

export interface RunCard {
  run_id: string
  dataset_version_id: string
  policy_configuration_id: string
  label: string
  freshness: string | null
  stage_1_status: string | null
  solver_status: string | null
  finished_at: string | null
}

export interface MetricRow {
  metric_name: string
  base_value: number
  comparison_value: number
  absolute_change: number
  unit: string
  business_interpretation: string
}

export interface Comparison {
  kind: 'dataset' | 'configuration'
  comparison_id: string
  effect: string
  base: RunCard
  comparison: RunCard
  metrics: MetricRow[]
  lanes: { lane_id: string; origin: string; destination: string; mode: string; expedited: boolean; disrupted: boolean; base: number;
           comparison: number; change: number }[]
  disruptions: Record<string, string | number | boolean | null>[]
  policy_changes: { setting: string; base: unknown; comparison: unknown }[]
}

export interface Benchmark {
  run: RunCard
  benchmark_id: string
  reproduction_pass: boolean
  ceiling_eur: number
  reference_eur: number
  explanation: string
  aggregate_rule: string
  rows: { grain: 'service' | 'objective' | 'plan' | 'cost'; metric: string; unit: string; run_value: number;
          reference_value: number | null; difference: number | null; rule: string | null }[]
  validation: Record<'run' | 'reference', { physical_pass: boolean; recursive_pass: boolean; checks: number;
    failed_checks?: number; max_quantity_residual: number; max_value_residual_eur: number }>
  method: { run: string | null; reference: string; global_optimality_claimed: boolean;
            reference_allocation_unique: boolean }
}
