"""预检、导入或核对鸟类原始数据。"""

from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys
from tempfile import mkdtemp

import psycopg

from bird_db import DatabaseWriteError, clear_import_tables, load_file, load_species, verify_batch
from bird_records import ImportDataError, Scan, discover_files, precheck_file
from settings import DATABASE_CONFIG, DATA_DIR, PROJECT_ROOT


BASELINE_PATH = PROJECT_ROOT / "outputs" / "数据清洗与入库方案" / "bird_file_profile.json"
REPORT_ROOT = PROJECT_ROOT / "outputs" / "imports"


def _arguments():
    parser = argparse.ArgumentParser(description="预检、入库或核对鸟类原始数据")
    parser.add_argument(
        "action", choices=("precheck", "load", "verify"),
        nargs="?", default="precheck", help="默认为 precheck，不连接数据库",
    )
    parser.add_argument(
        "--file", action="append", default=[],
        help="相对于数据目录的文件路径；可重复指定。省略时使用 data_formats.json 的完整清单",
    )
    parser.add_argument(
        "--data-dir", type=Path, default=DATA_DIR, help="本次使用的数据目录，默认取自 config.json"
    )
    parser.add_argument(
        "--clear-existing", action="store_true",
        help="仅用于 load 全量导入，先清除旧入库数据，再整批写入",
    )
    args = parser.parse_args()
    if args.clear_existing and (args.action != "load" or args.file):
        parser.error("--clear-existing 只能用于 load 整个文件清单，不可搭配 --file")
    return args


def _profiles():
    if not BASELINE_PATH.is_file():
        return {}
    with BASELINE_PATH.open(encoding="utf-8-sig") as file:
        return {record["file"]: record for record in json.load(file)}


def _check_baseline(spec, scan, profiles):
    reference = profiles.get(spec.relative_path)
    if reference is None:
        return "not_listed"
    if reference["sha256"] != scan.sha256:
        return "hash_changed"
    totals = reference["totals"]
    expected = totals["rows"], totals["keep"], totals.get("domestic", 0)
    if scan.totals() != expected or len(scan.individuals) != reference["individuals"]:
        raise ImportDataError(
            f"文件哈希与扫描基线相同，但本次计数 {scan.totals()}、"
            f"个体键数 {len(scan.individuals)} 与扫描基线不符"
        )
    return "matched"


def _hash_for_error(path):
    try:
        digest = hashlib.sha256()
        with path.open("rb") as file:
            for block in iter(lambda: file.read(1024 * 1024), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def _connection(action):
    if action == "precheck":
        return nullcontext(None)
    if not isinstance(DATABASE_CONFIG, dict) or not DATABASE_CONFIG.get("dbname"):
        raise ImportDataError("请在 config.json 的 database 中配置连接参数及 dbname")
    parameters = {**DATABASE_CONFIG, "autocommit": True}
    parameters.setdefault("connect_timeout", 10)
    return psycopg.connect(**parameters)


def _report_record(spec, scan):
    return {
        "file": spec.relative_path,
        "source_code": spec.source,
        "target_table": spec.target_table,
        "species": spec.species,
        "study_key": scan.study_key,
        "sha256": scan.sha256 or None,
        "columns": scan.columns,
        "total_rows": scan.total_rows,
        "loaded_rows": scan.loaded_rows,
        "skipped_domestic": scan.skipped_domestic,
        "individual_keys": len(scan.individuals),
        "warnings": dict(scan.warnings),
    }


def run_files(action, files, connection, profiles, issue_file, results, *, prepared=None):
    species_ids = load_species(connection, DATABASE_CONFIG["dbname"]) if connection else {}
    reuse_precheck = action == "load" and prepared is not None
    for spec in files:
        if reuse_precheck:
            scan, baseline_status = prepared[spec.relative_path]
        else:
            scan, baseline_status = Scan(), None
        print(f"[{action}] {spec.relative_path}", flush=True)
        try:
            if not reuse_precheck:
                precheck_file(spec, scan)
                baseline_status = _check_baseline(spec, scan, profiles)
                if baseline_status == "hash_changed":
                    print("  文件版本有变化，验收使用本次预检计数。", flush=True)
            result = _report_record(spec, scan)
            batch_id = None
            if action == "load":
                species_id = species_ids.get(spec.species)
                if species_id is None:
                    raise ImportDataError(f"目标库找不到物种 {spec.species}")

                def show_progress(count):
                    print(f"  COPY 进度 {count:,}/{scan.loaded_rows:,}", flush=True)

                batch_id, inserted = load_file(connection, spec, scan, species_id, show_progress)
                status = "imported" if inserted else "skipped_existing"
            elif action == "verify":
                with connection.transaction():
                    connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    batch_id = verify_batch(connection, spec, scan)
                status = "verified"
            else:
                status = "checked"
                if prepared is not None:
                    prepared[spec.relative_path] = scan, baseline_status
            result.update(status=status, batch_id=batch_id, baseline=baseline_status)
            progress_status = "已写入，等待整批提交" if reuse_precheck and status == "imported" else status
            print(
                f"  {progress_status}，原始 {scan.total_rows:,}，保留 {scan.loaded_rows:,}，"
                f"跳过家养 {scan.skipped_domestic:,}",
                flush=True,
            )
        except (ImportDataError, OSError, psycopg.Error) as error:
            if isinstance(error, psycopg.Error):
                error = DatabaseWriteError(error)
            result = _report_record(spec, scan)
            result["sha256"] = result["sha256"] or _hash_for_error(spec.path)
            result.update(status="failed", baseline=baseline_status)
            result["error"] = {
                "reason": str(error),
                "row_no": getattr(error, "row_no", None),
                "column": getattr(error, "column", None),
                "sqlstate": getattr(error, "sqlstate", None),
            }
            issue = {"level": "error", "file": spec.relative_path, "sha256": result["sha256"]}
            issue.update(result["error"])
            issue_file.write(json.dumps(issue, ensure_ascii=False) + "\n")
            print(f"  失败：{error}", file=sys.stderr, flush=True)
        if not reuse_precheck:
            for code, count in scan.warnings.items():
                issue = {
                    "level": "warning", "file": spec.relative_path,
                    "sha256": result["sha256"], "reason": code, "count": count,
                    **scan.warning_examples[code],
                }
                issue_file.write(json.dumps(issue, ensure_ascii=False) + "\n")
        issue_file.flush()
        results.append(result)
        if connection is not None and (connection.closed or connection.broken):
            raise ImportDataError("数据库连接已中断，未继续处理余下文件")
        if reuse_precheck and result["status"] == "failed":
            raise ImportDataError(f"{spec.relative_path} 写入失败，取消整批替换")


def _replace_all_files(files, connection, profiles, issue_file, results):
    prepared, precheck_results = {}, []
    run_files("precheck", files, None, profiles, issue_file, precheck_results, prepared=prepared)
    if any(item["status"] == "failed" for item in precheck_results):
        results.extend(precheck_results)
        raise ImportDataError("全量预检未通过，未开始清库")

    try:
        with connection.transaction():
            deleted = clear_import_tables(connection)
            print("清库步骤已完成，随整批导入一起提交。", flush=True)
            run_files("load", files, connection, profiles, issue_file, results, prepared=prepared)
    except (ImportDataError, OSError, psycopg.Error):
        for item in results:
            if item["status"] in {"imported", "skipped_existing"}:
                item.update(status="rolled_back", batch_id=None)
        raise
    print("清库和全量导入已提交。", flush=True)
    return deleted


def main() -> int:
    args = _arguments()
    try:
        files = discover_files(args.data_dir, args.file)
        profiles = _profiles()
        REPORT_ROOT.mkdir(parents=True, exist_ok=True)
        report_dir = Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=REPORT_ROOT))
    except (ImportDataError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"无法开始处理：{error}", file=sys.stderr)
        return 1

    results = []
    run_error = None
    deleted_rows = None
    try:
        with _connection(args.action) as connection, (
            report_dir / "issues.jsonl"
        ).open("w", encoding="utf-8") as issue_file:
            if args.clear_existing:
                deleted_rows = _replace_all_files(files, connection, profiles, issue_file, results)
            else:
                run_files(args.action, files, connection, profiles, issue_file, results)
    except (ImportDataError, OSError, psycopg.Error) as error:
        run_error = str(error)[:500]
        print(f"任务失败：{run_error}", file=sys.stderr)

    summary = {
        "action": args.action,
        "clear_existing": args.clear_existing,
        "deleted_rows": deleted_rows,
        "selected_files": [spec.relative_path for spec in files],
        "run_error": run_error,
        "files": results,
        "inserted_rows": sum(item["loaded_rows"] for item in results if item["status"] == "imported"),
    }
    with (report_dir / "summary.json").open("w", encoding="utf-8") as file:
        json.dump(summary, file, ensure_ascii=False, indent=2)
        file.write("\n")
    print(f"运行报告：{report_dir}")
    return int(run_error is not None or any(item["status"] == "failed" for item in results))


if __name__ == "__main__":
    raise SystemExit(main())
