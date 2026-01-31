"""Reporting helpers for ops dashboard exports."""

from __future__ import annotations

from datetime import datetime, timezone
import csv
import json
from pathlib import Path
from typing import Any, Dict, List


def _timestamp_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def prepare_report_dir(outdir: str) -> Path:
    report_dir = Path(outdir) / _timestamp_slug()
    report_dir.mkdir(parents=True, exist_ok=True)
    return report_dir


def render_text_report(queues: Dict[str, List[Dict[str, Any]]], kpis: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("Daily Ops Report")
    lines.append("")
    lines.append("Queues:")
    for queue_name in sorted(queues.keys()):
        items = queues.get(queue_name) or []
        lines.append(f"- {queue_name}: {len(items)}")
        for item in items:
            lines.append(
                f"  * {item.get('primary_id')} ({item.get('state')}): {item.get('recommended_next_action')}"
            )
    lines.append("")
    lines.append("KPIs:")
    for key in sorted(kpis.keys()):
        lines.append(f"- {key}: {kpis.get(key)}")
    return "\n".join(lines)


def render_json_report(queues: Dict[str, List[Dict[str, Any]]], kpis: Dict[str, Any]) -> Dict[str, Any]:
    return {"queues": queues, "kpis": kpis}


def _write_csv(path: Path, rows: List[Dict[str, Any]], headers: List[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key) for key in headers})


def render_csv_reports(queues: Dict[str, List[Dict[str, Any]]], kpis: Dict[str, Any], outdir: str) -> str:
    report_dir = prepare_report_dir(outdir)
    queue_headers = [
        "primary_id",
        "notice_id",
        "provider_id",
        "state",
        "created_at",
        "recommended_next_action",
    ]
    for queue_name, items in queues.items():
        filename = f"queues_{queue_name}.csv"
        _write_csv(report_dir / filename, items, queue_headers)

    kpi_rows = [{"metric": key, "value": value} for key, value in kpis.items()]
    _write_csv(report_dir / "kpi_report.csv", kpi_rows, ["metric", "value"])

    return str(report_dir)


def write_report_files(
    queues: Dict[str, List[Dict[str, Any]]],
    kpis: Dict[str, Any],
    report_dir: Path,
    include_csv: bool,
) -> None:
    text_report = render_text_report(queues, kpis)
    json_report = render_json_report(queues, kpis)

    with (report_dir / "daily_ops_report.txt").open("w", encoding="utf-8") as handle:
        handle.write(text_report)
    with (report_dir / "daily_ops_report.json").open("w", encoding="utf-8") as handle:
        json.dump(json_report, handle, sort_keys=True, ensure_ascii=True, indent=2)
    with (report_dir / "kpi_report.json").open("w", encoding="utf-8") as handle:
        json.dump(kpis, handle, sort_keys=True, ensure_ascii=True, indent=2)

    if include_csv:
        queue_headers = [
            "primary_id",
            "notice_id",
            "provider_id",
            "state",
            "created_at",
            "recommended_next_action",
        ]
        for queue_name, items in queues.items():
            filename = f"queues_{queue_name}.csv"
            _write_csv(report_dir / filename, items, queue_headers)

        kpi_rows = [{"metric": key, "value": value} for key, value in kpis.items()]
        _write_csv(report_dir / "kpi_report.csv", kpi_rows, ["metric", "value"])
