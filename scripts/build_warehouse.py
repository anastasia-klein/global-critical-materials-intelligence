"""Build and document the DuckDB/dbt warehouse from one audited full source capture."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ingestion.common import dumps, loads, utc_now
from warehouse.load_bronze import load_bronze


def parse_args(project):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument(
        "--database", type=Path, default=project / "data/warehouse/gcm.duckdb"
    )
    parser.add_argument("--config", type=Path, default=project / "config/sources.json")
    parser.add_argument("--output", type=Path, default=project / "work/validation")
    parser.add_argument("--run-id")
    parser.add_argument(
        "--historical-snapshot",
        action="store_true",
        help="Skip freshness check explicitly for fixed historical or CI source fixtures",
    )
    return parser.parse_args()


def run_dbt(project, executable, database, output, report):
    env = dict(
        os.environ,
        GCM_DUCKDB_PATH=str(database),
        DBT_SEND_ANONYMOUS_USAGE_STATS="false",
        DBT_PARTIAL_PARSE="false",
    )
    commands = [["build"]]
    if not report["historical_snapshot"]:
        commands.append(["source", "freshness"])
    commands.append(["docs", "generate", "--static"])

    dbt_project = project / "dbt"
    target = dbt_project / "target"
    logs = project / "data/build_logs"
    logs.mkdir(parents=True, exist_ok=True)
    for command in commands:
        name = "_".join(command).replace("--", "")
        log_path = logs / f"{name}.log"
        result = subprocess.run(
            [
                executable,
                *command,
                "--project-dir",
                str(dbt_project),
                "--profiles-dir",
                str(dbt_project),
                "--no-use-colors",
            ],
            cwd=project,
            env=env,
            text=True,
            capture_output=True,
        )
        log_path.write_text(result.stdout + result.stderr)
        if result.returncode:
            report.update(status="failed", failed_command=command)
            (output / "build_report.json").write_text(dumps(report) + "\n")
            raise RuntimeError(f"dbt {command} failed; inspect {log_path}")
        if command == ["build"]:
            shutil.copy2(target / "run_results.json", output / "dbt_build_results.json")
        if command == ["source", "freshness"]:
            shutil.copy2(target / "sources.json", output / "source_freshness.json")


def collect_build_results(output, historical_snapshot):
    results = loads((output / "dbt_build_results.json").read_bytes())
    nodes = results["results"]
    tests = [node for node in nodes if node["unique_id"].startswith("test.")]
    return {
        "dbt_tests": {
            status: sum(node["status"] == status for node in tests)
            for status in ("pass", "fail", "error", "warn")
        },
        "models_built": sum(
            node["unique_id"].startswith("model.") and node["status"] == "success"
            for node in nodes
        ),
        "seed_tables": sum(
            node["unique_id"].startswith("seed.") and node["status"] == "success"
            for node in nodes
        ),
        "freshness": (
            "not_run_historical_reproduction"
            if historical_snapshot
            else "executed_see_source_freshness"
        ),
        "dbt_version": results["metadata"]["dbt_version"],
    }


def inspect_warehouse(database):
    import duckdb

    with duckdb.connect(str(database), read_only=True) as connection:
        relations = connection.execute("""
            select table_schema, table_name
            from information_schema.tables
            where table_schema in ('silver', 'gold', 'quality', 'analytics')
            order by 1, 2
            """).fetchall()
        model_rows = {
            f"{schema}.{name}": connection.execute(
                f'SELECT count(*) FROM "{schema}"."{name}"'
            ).fetchone()[0]
            for schema, name in relations
        }
        blocking_rows = connection.execute(
            "select count(*) from quality.dq_observation_issues"
        ).fetchone()[0]
        semantic_gates = connection.execute("""
            select source, gate, affected_records, required_policy
            from quality.dq_semantic_gates
            order by source, gate
            """).fetchall()

    return {
        "model_rows": model_rows,
        "blocking_quality_rows": blocking_rows,
        "semantic_gates": [
            {
                "source": source,
                "gate": gate,
                "affected_records": affected_records,
                "required_policy": required_policy,
            }
            for source, gate, affected_records, required_policy in semantic_gates
        ],
    }, duckdb.__version__


def main():
    project = Path(__file__).resolve().parents[1]
    args = parse_args(project)
    database = args.database.resolve()
    output = args.output
    output.mkdir(parents=True, exist_ok=True)

    executable = shutil.which("dbt", path=str(Path(sys.executable).parent))
    if not executable:
        raise RuntimeError(
            "Install requirements-warehouse.lock.txt into this Python environment"
        )

    target = project / "dbt/target"
    report = {
        "started_at_utc": utc_now(),
        "platform": "DuckDB",
        "cloud_target": None,
        "historical_snapshot": args.historical_snapshot,
    }
    loaded = load_bronze(args.data_root, database, args.config, args.run_id)
    (output / "load_report.json").write_text(dumps(loaded) + "\n")
    report.update(
        source_records=loaded["records"],
        source_snapshots=loaded["snapshots"],
        selected_run_id=loaded["selected_run_id"],
    )
    run_dbt(project, executable, database, output, report)

    manifest = loads((target / "manifest.json").read_bytes())
    build_results = collect_build_results(output, args.historical_snapshot)
    dbt_version = build_results.pop("dbt_version")
    report.update(build_results)
    warehouse_results, duckdb_version = inspect_warehouse(database)
    report.update(warehouse_results)

    tests = report["dbt_tests"]
    if (
        report["blocking_quality_rows"]
        or not tests["pass"]
        or any(tests[status] for status in ("fail", "error", "warn"))
    ):
        raise RuntimeError("Warehouse did not satisfy its quality acceptance criteria")

    report.update(
        documented_model_columns=sum(
            len(node.get("columns", {}))
            for node in manifest["nodes"].values()
            if node["resource_type"] == "model"
        ),
        versions={"duckdb": duckdb_version, "dbt_core": dbt_version},
        finished_at_utc=utc_now(),
        status="passed_with_explicit_semantic_gates",
    )
    (output / "build_report.json").write_text(dumps(report) + "\n")
    shutil.copy2(target / "catalog.json", output / "catalog.json")
    static = target / "static_index.html"
    if static.exists():
        shutil.copy2(static, output.parent / "dbt_docs.html")
    print(
        dumps(
            {
                "status": report["status"],
                "models": report["models_built"],
                "tests": tests,
                "records": report["source_records"],
            }
        )
    )


if __name__ == "__main__":
    main()
