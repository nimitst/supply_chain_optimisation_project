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
  dataset_version_id: string
  policy_configuration_id: string
  finished_at?: string | null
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
            value: number | null; status?: string; seconds?: number; gap?: number }[]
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
  label: string
  explain: string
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
  rows: { grain: 'service' | 'objective' | 'plan' | 'cost'; metric: string; label: string; explain: string; unit: string; run_value: number;
          reference_value: number | null; difference: number | null; rule: string | null }[]
  validation: Record<'run' | 'reference', { physical_pass: boolean; recursive_pass: boolean; checks: number;
    failed_checks?: number; max_quantity_residual: number; max_value_residual_eur: number }>
  method: { run: string | null; reference: string; global_optimality_claimed: boolean;
            reference_allocation_unique: boolean }
}

// ---- Incoterms (CAP-F-007..F-010) ----
export interface IncotermContent {
  incoterm_code: string
  description: string
  buyer_pays_origin_transport: boolean
  buyer_pays_main_carriage: boolean
  buyer_pays_insurance: boolean
  buyer_pays_import_duty: boolean
  risk_transfer_stage: string
  active_flag: boolean
  legal_disclaimer: string
}

export type IncotermState = 'ACTIVE' | 'INACTIVE' | 'RETIRED' | 'END-DATED' | 'NOT YET EFFECTIVE'

export interface Responsibility { field: keyof IncotermContent; label: string; costs: string[]; note: string }

export interface IncotermsResponse {
  lineage_id: string
  incoterms: { code: string; state: IncotermState; content: IncotermContent; versions: number;
               active_contracts: number; inactive_contracts: number; draft_change: boolean }[]
  responsibilities: Responsibility[]
}

export interface RecordVersion<T> {
  record_version_id: string
  content: T
  effective: { lower: string | null; upper: string | null }
  recorded_at: string
  superseded_at: string | null
  active_flag: boolean
  actor_id: string
  change_reason: string
}

export interface ContractRow {
  contract_id: string
  active: boolean
  seller: string
  seller_name: string
  buyer: string
  buyer_name: string
  material: string
  material_name: string
  periods: string
  costs: Record<string, number>
}

export interface ChangeRow {
  master_name: string
  business_key: string
  change_type: string
  field_name: string
  old_value: string | null
  new_value: string | null
  change_reason: string
}

export interface IncotermEffect {
  version: string
  parent: string
  changes: ChangeRow[]
  comparison: { policy: string; base_run: string; comparison_run: string; service: [number, number];
                stage_2: [number, number]; components: Record<string, [number, number]>;
                active_contracts: [number, number] } | null
}

export interface IncotermDetail {
  lineage_id: string
  code: string
  state: IncotermState
  current: RecordVersion<IncotermContent> | null
  history: (RecordVersion<IncotermContent> & { published_in: string[] })[]
  draft_changes: ChangeRow[]
  contracts: ContractRow[]
  cost_run: string | null
  responsibilities: Responsibility[]
  effects: IncotermEffect[]
}

export interface IncotermImpact {
  code: string
  content: IncotermContent
  fields: { field: string; old: unknown; new: unknown }[]
  responsibility_moves: { field: string; label: string; now: string; after: string; components: string[];
                          latest_run_eur: number | null; basis: 'actual' | 'estimate' | 'not shipped' | null; effect: string }[]
  contracts: ContractRow[]
  cost_run: string | null
  errors: string[]
  blocked: boolean
}

export interface Lineage { lineage_id: string; latest: string | null; published: number }

// ---- Decision summary (CAP-F-026) ----
export interface DecisionSummary {
  run: { run_id: string; label: string; state: string; requested_by: string; finished_at: string; purpose: string;
         dataset_version_id: string; policy_configuration_id: string }
  versions: {
    dataset: { dataset_version_id: string; lineage_id: string; parent_dataset_version_id: string | null;
               source_package_id: string | null; published_by: string; published_at: string; purpose: string;
               dataset_content_hash: string; withdrawn_at: string | null; withdrawal_reason: string | null }
    policy: { policy_configuration_id: string; name: string; created_by: string; created_at: string; reason: string;
              content_hash: string; withdrawn_at: string | null }
  }
  data_changes: { parent: string | null; rows: (ChangeRow & { record_label: string })[]; records: number }
  comparison: Comparison | null
  baselines: { run_id: string; dataset_version_id: string; policy_configuration_id: string }[]
  plan: { service_rate: number; demand_quantity: number; served_quantity: number; shortage_quantity: number;
          weighted_shortage: number; terminal_served_value_eur: number; closing_inventory_quantity: number;
          closing_inventory_value_eur: number; noncapitalised_cost_eur: number; stage_2_value_cost_eur: number;
          active_contracts: number; critical_service_rate: number | null }
  demand_at_risk: { plant: string; material: string; plant_name: string; material_name: string; shortage: number; weeks: string }[]
  validation: { validation_pass: boolean | null; benchmark_pass: boolean | null; failed_checks: number;
                reconciliation_pass: boolean; hard_violations: number; max_quantity_residual: number;
                max_value_residual_eur: number; solver_status: string; classification: string;
                relative_gap: number | null; termination: string }
  recommendation: { verdict: 'ACT' | 'ACT WITH CAUTION' | 'DO NOT ACT'; text: string; why?: string[]; basis: string }
  authority: { so_far: { step: string; by: string; role: string }[];
               needed: { role: string; for: string; holders: string[] }[] }
  limitations: string[]
  markdown: string
}

// ---- Datasets, records and policies (CAP-F-001..F-004, F-014, F-030) ----
export interface LineageSummary extends Lineage {
  package: string | null
  current: number
  versions: number
  last_change: string
  sha: string | null
  loaded: string | null
}

export interface DatasetVersion {
  dataset_version_id: string
  version_number: number
  parent_dataset_version_id: string | null
  source_package_unchanged: boolean
  published_at: string
  published_by: string
  purpose: string
  resolved_record_version_count: number
  dataset_content_hash: string
  withdrawn_at: string | null
  withdrawal_reason: string | null
}

export interface DraftChange extends ChangeRow {
  affected_periods: string | null
  record_name: string
}

export interface DatasetDetail {
  lineage_id: string
  versions: DatasetVersion[]
  draft: { parent: string | null; changed_records?: number; changes: DraftChange[]; names?: Record<string, string> }
  masters: { name: string; current_records: number }[]
}

export type Cell = string | number | boolean | null

export interface MasterRecord {
  record_version_id: string
  business_key: string
  name: string
  content: Record<string, Cell>
  effective: { lower: string | null; upper: string | null }
}

export interface MasterRecords {
  lineage_id: string
  master: string
  key: string[]
  columns: string[]
  total: number
  records: MasterRecord[]
  names: Record<string, string>
}

export interface FieldSpec { name: string; type: string | string[]; enum: string[] | null; key: boolean }

export interface RecordDetail {
  current: (RecordVersion<Record<string, Cell>> & { business_key: string }) | null
  history: RecordVersion<Record<string, Cell>>[]
  fields: FieldSpec[]
  name: string
  names: Record<string, string>
}

export interface PolicyException {
  exception_id: string
  master: string
  business_key: string
  field: string
  original_value: Cell
  effective_value: Cell
  reason: string
  approved_by: string
}

export interface Policy {
  policy_configuration_id: string
  name: string
  version_number: number
  parent_id: string | null
  content: {
    description?: string
    objective: {
      shortage_weights: { basis: string; priority_class_override?: Record<string, number> }
      stage_2_lock_relative: number
      tiebreak_weights: { terminal_surplus_per_unit: number; per_activation: number }
    }
    resilience?: { enforce_safety_stock?: string[]; safety_stock_multiplier?: number;
                   soft_safety_stock_from_period?: string; soft_safety_stock_pools?: string[] }
    exceptions: PolicyException[]
  }
  content_hash: string
  created_by: string
  created_at: string
  reason: string
  withdrawn_at: string | null
  withdrawal_reason: string | null
  names: Record<string, string>
}
