"""One solve run, end to end: model -> evidence files -> independent validation -> benchmark.

    python -m capstone.pipeline [DATASET] [--time-limit SECONDS] [--iterations N] [--from-db]
    python -m capstone.pipeline --version BASE@v1          # pinned to a published version

Writes capstone/artifacts/<run_id>/{solution,evaluation}/ and prints the verdict.
"""
import argparse
import hashlib
import json
import platform
import resource
import subprocess
from datetime import datetime, timezone

import highspy

from capstone.evidence import writer
from capstone.model import network_model
from capstone.db import authority, policy, publish
from capstone.db.connection import connect
from capstone.db.publish import PublishedVersion
from capstone.db.raw import RawPackage, package_identity
from capstone.paths import DATASETS, REPO_ROOT
from capstone.validation import validate_run

MODEL_VERSION = "1.0.0"
ARTIFACTS = REPO_ROOT / "capstone" / "artifacts"


def git_commit():
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=REPO_ROOT, text=True).strip()
        return sha + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(dataset="BASE", time_limit=120, iterations=3, mip_gap=1e-4, purpose="BASE benchmark reproduction",
         stage1_time_limit=600,
         from_db=False, version=None, policy_id=None, actor=None, run_id=None, log=print):
    started = datetime.now(timezone.utc)
    run_id = run_id or f"RUN-{(version or dataset).replace('@', '-')}-{started:%Y%m%dT%H%M%SZ}"
    run_dir = ARTIFACTS / run_id
    folder = DATASETS / dataset / "data"      # what the validator re-reads
    conn = connect() if (version or policy_id or actor) else None
    if version or policy_id:
        if not actor:
            raise SystemExit("--actor is required when solving a published version or a stored policy")
        authority.require(conn, actor, "solve.run", f"{version or dataset} with {policy_id or 'file policy'}")

    # Policy configuration, pinned like the dataset (CAP-D-011, CAP-F-014)
    if policy_id:
        stored = policy.for_solve(conn, policy_id)
        policy_content, policy_hash = stored["content"], stored["content_hash"]
    else:
        policy_content = network_model.default_policy()
        policy_id, policy_hash = f"FILE:{policy_content['name']}", policy.content_hash(policy_content)
    writer.write_json(run_dir / "inputs" / "policy_configuration.json",
                      {"policy_configuration_id": policy_id, "content_hash": policy_hash, "content": policy_content})

    if version:
        # Pinned to a published version (CAP-D-011). Its exported files go into the run
        # directory, so the validator checks exactly what the model solved.
        source = PublishedVersion(version, conn)
        folder = publish.export_version(conn, version, run_dir / "inputs") / "data"
        ident = published_identity(conn, source.version, folder)
    elif from_db:
        source = RawPackage(dataset)
        manifest, hashes = package_identity(source.conn, dataset)
        ident = writer.identity_from(manifest, hashes, default_id=dataset)
    else:
        source = folder
        ident = writer.dataset_identity(folder)
    if ident["manifest_hash_mismatches"]:
        raise SystemExit(f"Input files differ from the package manifest: {ident['manifest_hash_mismatches']}")

    method = {"iterations": iterations, "time_limit_seconds": time_limit, "stage1_time_limit_seconds": stage1_time_limit,
              "mip_gap": mip_gap, "solver": "HiGHS"}

    print(f"{run_id}: solving {ident['dataset_version_id']} ...")
    r = network_model.run(source, iterations=iterations, time_limit=time_limit, mip_gap=mip_gap, policy=policy_content,
                          stage1_time_limit=stage1_time_limit,
                          log=log)
    completed = datetime.now(timezone.utc)

    dsv = ident["dataset_version_id"]
    writer.write_solution(r, run_dir, run_id, dsv)

    # Independent validation of the solution files (writes constraint_report + reconciliation_summary)
    write_exceptions(r, run_dir, run_id, policy_id)
    summary, extra = validate_run.write_validation(run_dir, folder)
    validation = {**summary, "hard_violation_count": extra["hard_violation_count"],
                  "maximum_residual": extra["maximum_residual"]}
    writer.write_metrics(r, run_dir, run_id, dsv, validation)

    info = {
        "model_version": MODEL_VERSION,
        "policy_configuration_id": policy_id,
        "policy_configuration_hash": policy_hash,
        "method_configuration_hash": writer.sha256_text(json.dumps(method, sort_keys=True)),
        "solver_options_hash": writer.sha256_text(json.dumps({"time_limit": time_limit, "mip_gap": mip_gap,
                                                              "stage1_time_limit": stage1_time_limit})),
        "solver_version": highspy.Highs().version(),
        "git_commit": git_commit(),
        "run_purpose": purpose,
        "method_description": (
            "Declared heuristic around the explicit recursive MINLP: a three-stage lexicographic HiGHS MILP "
            "(shortage, realised cost, surplus/activation tie-break) with goods-value costs (insurance, duty, "
            "markup) priced at estimated pool unit values, then the exact recursive value equations solved as an "
            f"LP with the plan fixed; estimates updated over {iterations} iterations and the plan with the "
            "lowest exact stage 2 kept. No global optimality claimed."),
        "started_at": started.isoformat(), "completed_at": completed.isoformat(),
        "runtime_seconds": (completed - started).total_seconds(),
        "hardware_profile": f"{platform.machine()} {platform.system()} {platform.release()}, Python {platform.python_version()}",
        # ru_maxrss is bytes on macOS, kilobytes on Linux
        "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if platform.system() == "Darwin" else 2**10),
    }
    meta = writer.write_run_metadata(r, run_dir, ident, run_id, info, validation)

    bench = validate_run.benchmark_comparison(extra, ident.get("benchmark_dataset_sha256", ident["dataset_sha256"]))
    if bench:
        writer.write_json(run_dir / "evaluation" / "base_benchmark_reproduction.json", {
            "run_id": run_id, "dataset_version_id": dsv,
            "benchmark_id": bench["contract"]["benchmark_id"],
            "benchmark_contract_hash": writer.sha256_file(validate_run.BENCHMARK),
            "physical_validation_pass_flag": extra["physical_pass"],
            "recursive_validation_pass_flag": extra["recursive_pass"],
            "candidate_service_rate": extra["served_quantity"] / extra["demand_quantity"],
            "candidate_weighted_shortage": extra["stage_1_weighted_shortage"],
            "candidate_stage_2_value_cost_eur": extra["stage_2_value_cost_eur"],
            "published_reproduction_ceiling_eur": bench["ceiling"],
            "reproduction_pass_flag": bool(bench["stage2_pass"] and extra["physical_pass"] and extra["recursive_pass"]),
            "material_difference_explanation": difference_explanation(extra, bench),
        })

    schema_errors = validate_run.check_schemas(run_dir)

    print(f"\nRun directory: {run_dir.relative_to(REPO_ROOT)}")
    print(f"Status: {meta['status']}   runtime {info['runtime_seconds']:.0f}s")
    print(f"Stage 1 weighted shortage: {extra['stage_1_weighted_shortage']:.6f}")
    print(f"Stage 2 value + cost:      {extra['stage_2_value_cost_eur']:,.2f} EUR")
    print(f"Validation: {summary['failed_checks']} failed of "
          f"{summary['quantity_checks'] + summary['value_checks'] + summary['unit_cost_checks']} checks; "
          f"max residuals qty {summary['maximum_quantity_residual']:.2e}, "
          f"value {summary['maximum_value_residual_eur']:.2e}, unit cost {summary['maximum_unit_cost_residual_eur_per_unit']:.2e}")
    for f in extra["failures"][:10]:
        print("  ✗", f)
    print("Schemas: all valid" if not schema_errors else f"Schema errors: {schema_errors}")
    if bench:
        print(f"Benchmark: stage 2 {extra['stage_2_value_cost_eur']:,.2f} vs ceiling {bench['ceiling']:,.2f} "
              f"(reference {bench['reference']:,.2f}) -> "
              f"{'PASS' if bench['stage2_pass'] and summary['reconciliation_pass_flag'] else 'FAIL'}")
    return {"run_id": run_id, "run_dir": run_dir, "status": meta["status"], "stage_1_status": r.stages[0].status,
            "method_classification": meta["formulation_classification"],
            "stage_1_shortage": extra["stage_1_weighted_shortage"], "stage_2_value_cost": extra["stage_2_value_cost_eur"],
            "validation_pass": bool(summary["reconciliation_pass_flag"] and not schema_errors),
            "benchmark_pass": (bool(bench["stage2_pass"] and summary["reconciliation_pass_flag"]) if bench else None),
            "failures": extra["failures"][:10], "schema_errors": schema_errors}


def write_exceptions(r, run_dir, run_id, policy_id):
    """CAP-F-017: every exception the run applied, with its original and effective rule,
    reason, approver, policy version and the shipments it made possible."""
    routes = r.d["routes"]
    out = []
    for e in r.d["exceptions_applied"]:
        column = "approval_id" if e["master"] == "material_flow_approvals" else "contract_id"
        used = [{"contract_id": c, "lane_id": l, "dispatch_period_id": t, "quantity": q}
                for (c, l, t), q in sorted(r.q["ship"].items()) if routes.loc[(c, l), column] == e["business_key"]]
        out.append({**{k: e[k] for k in ("exception_id", "master", "business_key", "field", "original_value",
                                         "effective_value", "reason", "approved_by")},
                    "policy_configuration_id": policy_id,
                    "affected_shipments": used, "affected_quantity": sum(u["quantity"] for u in used)})
    writer.write_json(run_dir / "evaluation" / "policy_exceptions.json", {"run_id": run_id, "exceptions": out})
    return out


def published_identity(conn, version, folder):
    """Run identity of a published version: its own hashes, plus the source package's
    identity when every record is an unedited import (so the BASE benchmark still applies)."""
    hashes = {p.name: writer.sha256_file(p) for p in sorted(folder.glob("*.csv"))}
    ident = {"dataset_id": version["lineage_id"], "dataset_version_id": version["dataset_version_id"],
             "dataset_sha256": version["dataset_content_hash"],
             "resolved_record_versions_hash": version["resolved_record_versions_hash"],
             "source_package_id": version["source_package_id"], "data_version": "unversioned",
             "capstone_version": "unknown", "manifest_hash_mismatches": [],
             "input_checksums_hash": writer.sha256_text(json.dumps(hashes, sort_keys=True))}
    if version["source_package_id"]:
        manifest, package_hashes = package_identity(conn, version["source_package_id"])
        ident["data_version"] = manifest.get("data_version", "unversioned")
        ident["capstone_version"] = manifest.get("capstone_version", "unknown")
        if version["source_package_unchanged"] and package_hashes == hashes:
            ident["benchmark_dataset_sha256"] = manifest["dataset_sha256"]
    return ident


def difference_explanation(extra, bench):
    ref = bench["contract"]["metrics"]
    ours = extra["component_totals_eur"]
    diffs = sorted(((c, ours.get(c, 0.0) - ref["component_totals_eur"].get(c, 0.0)) for c in ref["component_totals_eur"]),
                   key=lambda x: -abs(x[1]))
    parts = [f"{c} {d:+,.0f} EUR" for c, d in diffs[:5] if abs(d) > 1]
    return ("Stage 2 differs from the reference by "
            f"{extra['stage_2_value_cost_eur'] - bench['reference']:+,.2f} EUR "
            f"(ceiling headroom {bench['ceiling'] - extra['stage_2_value_cost_eur']:+,.2f} EUR). "
            "Largest component differences versus the reference: " + "; ".join(parts) + ". "
            "Served value " f"{extra['served_value_eur']:,.0f} vs {ref['terminal_served_value_eur']:,.0f}; "
            f"closing value {extra['closing_value_eur']:,.0f} vs {ref['terminal_closing_inventory_value_eur']:,.0f}. "
            "The allocation is independently derived from leg-local data; the reference is used only for this comparison.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("dataset", nargs="?", default="BASE")
    p.add_argument("--time-limit", type=float, default=120)
    p.add_argument("--iterations", type=int, default=3)
    p.add_argument("--mip-gap", type=float, default=1e-4)
    p.add_argument("--stage1-time-limit", type=float, default=600, help="seconds for stage 1 (service)")
    p.add_argument("--from-db", action="store_true", help="read the dataset from PostgreSQL (raw schema)")
    p.add_argument("--version", help="solve a published dataset version, e.g. BASE@v1 (CAP-D-011)")
    p.add_argument("--policy", help="stored policy configuration, e.g. DEFAULT@v1 (default: the policy file)")
    p.add_argument("--actor", help="who is launching the solve (needs PLANNER)")
    a = p.parse_args()
    main(a.dataset, a.time_limit, a.iterations, a.mip_gap, stage1_time_limit=a.stage1_time_limit, from_db=a.from_db,
         version=a.version,
         policy_id=a.policy, actor=a.actor)
