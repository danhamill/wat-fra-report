"""Content-addressed, immutable report archives outside disposable run directories."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any, Mapping, Sequence

from wat_fra_report.reports.base import PreparedReport, ReportDefinition, ReportSource


ARCHIVE_SCHEMA_VERSION = 3
FINGERPRINT_ALGORITHM = "sha256"
MODEL_STATE_FINGERPRINT_SCOPE = "simulation-configuration-v1"
STATE_FINGERPRINT_SCOPE = "configuration-and-results-v1"
BUNDLE_FINGERPRINT_SCOPE = "report-bundle-v3"


@dataclass(frozen=True)
class ArchiveResult:
    report: Path
    manifest: Path
    catalog_html: Path
    catalog_json: Path
    simulation_catalog_html: Path
    report_type: str
    model_state_fingerprint: str
    state_fingerprint: str
    bundle_fingerprint: str
    reused: bool


def default_archive_root(study: Path) -> Path:
    """Return the collection root used for sibling report archives."""
    parent = study.resolve().parent
    root = parent / "wat-fra-report"
    legacy_root = parent / "wat-hydro-reports"
    if not root.exists() and legacy_root.is_dir():
        return legacy_root
    return root


def _is_within(path: Path, directory: Path) -> bool:
    try:
        path.resolve().relative_to(directory.resolve())
    except ValueError:
        return False
    return True


def _require_external(path: Path, prepared: PreparedReport) -> Path:
    resolved = path.resolve()
    for directory, label in (
        (prepared.study.resolve(), "read-only HEC-WAT study"),
        (prepared.run_root.resolve(), "disposable run directory"),
    ):
        if resolved.is_relative_to(directory):
            raise ValueError(f"Report archive path {path} cannot be inside the {label}: {directory}")
    return resolved


def _directory_name(value: str) -> str:
    if not value or value.endswith((".", " ")) or any(char in value for char in "/\\:"):
        raise ValueError(f"Archive identifier must be a single directory name: {value!r}")
    return value


def _replace_catalog(path: Path, content: str) -> None:
    with tempfile.TemporaryDirectory(prefix=".catalog-", dir=path.parent) as directory:
        staged = Path(directory) / path.name
        staged.write_text(content, encoding="utf-8")
        os.replace(staged, path)


def _file_digest(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_record(source: ReportSource) -> dict[str, Any]:
    snapshot = source.snapshot
    record: dict[str, Any] = {
        "role": source.role,
        "logical_path": source.logical_path,
        "original_path": str(source.path),
        "size": snapshot.size if snapshot else 0,
        "modified_at": (
            datetime.fromtimestamp(snapshot.modified_ns / 1_000_000_000, timezone.utc).isoformat()
            if snapshot else None
        ),
        "sha256": snapshot.sha256 if snapshot else None,
        "exists": snapshot is not None,
    }
    if source.archived_path is not None:
        record["archived_path"] = source.archived_path
    return record


def _source_records(sources: Sequence[ReportSource]) -> list[dict[str, Any]]:
    return [_source_record(source) for source in sources]


def _model_state_fingerprint(records: Sequence[Mapping[str, Any]]) -> str:
    simulation_sources = [
        {
            "role": record["role"],
            "logical_path": record["logical_path"],
            "size": record["size"],
            "sha256": record["sha256"],
        }
        for record in records
        if record.get("role") == "simulation_configuration"
    ]
    if not simulation_sources:
        raise ValueError("Report has no simulation configuration source")
    identity = {
        "scope": MODEL_STATE_FINGERPRINT_SCOPE,
        "sources": simulation_sources,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(canonical).hexdigest()


def _state_fingerprint(records: Sequence[Mapping[str, Any]]) -> str:
    identity = {
        "scope": STATE_FINGERPRINT_SCOPE,
        "sources": [
            {
                "role": record["role"],
                "logical_path": record["logical_path"],
                "size": record["size"],
                "sha256": record["sha256"],
            }
            for record in records
        ],
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(canonical).hexdigest()


def _bundle_fingerprint(
    definition: ReportDefinition,
    state_fingerprint: str,
) -> str:
    identity = {
        "scope": BUNDLE_FINGERPRINT_SCOPE,
        "state_fingerprint": state_fingerprint,
        "report_id": definition.id,
        "report_schema_version": definition.schema_version,
        "renderer_revision": definition.renderer_revision,
    }
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256(canonical).hexdigest()


def _tool_version() -> str:
    try:
        return version("wat-fra-report")
    except PackageNotFoundError:
        return "unknown"


def _manifest_model_state(manifest: Mapping[str, Any]) -> str:
    model_state = manifest.get("model_state", {})
    if isinstance(model_state, Mapping):
        fingerprint = model_state.get("fingerprint")
        if isinstance(fingerprint, str) and fingerprint:
            return fingerprint
    sources = manifest.get("sources", [])
    if isinstance(sources, list):
        try:
            return _model_state_fingerprint(sources)
        except (KeyError, TypeError, ValueError):
            pass
    return "unknown"


def _catalog_snapshot(manifest_path: Path, *, simulation_relative: bool) -> dict[str, Any] | None:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None
    report = manifest.get("report", {})
    report_id = str(report.get("id") or manifest_path.parent.parent.name)
    report_path = (
        f"{report_id}/{manifest_path.parent.name}/report.html"
        if simulation_relative
        else f"{manifest_path.parent.name}/report.html"
    )
    return {
        "bundle_fingerprint": manifest.get("bundle", {}).get("fingerprint"),
        "state_fingerprint": manifest.get("state", {}).get("fingerprint"),
        "model_state_fingerprint": _manifest_model_state(manifest),
        "captured_at": manifest.get("captured_at"),
        "study": manifest.get("study", {}).get("name"),
        "simulation": manifest.get("simulation"),
        "report_id": report_id,
        "report_title": report.get("title") or report_id,
        "coverage": manifest.get("coverage", {}),
        "quality": manifest.get("quality", {}),
        "report": report_path,
    }


def _format_captured_at(value: object) -> str:
    if not isinstance(value, str) or not value:
        return "Unknown capture time"
    try:
        captured = datetime.fromisoformat(value)
    except ValueError:
        return value
    return captured.astimezone(timezone.utc).strftime("%b %d, %Y %H:%M UTC")


def _coverage_summary(coverage: Mapping[str, Any]) -> str:
    parts = [
        f"{int(coverage.get('present_realizations', 0)):,} realizations",
        f"{int(coverage.get('present_lifecycles', 0)):,} lifecycles",
    ]
    event_count = int(coverage.get("event_count", 0))
    if event_count:
        parts.append(f"{event_count:,} events")
    return " / ".join(parts)


def _catalog_style() -> str:
    return (
        ":root{color-scheme:light;--ink:#172033;--muted:#5d687b;--line:#d8deea;"
        "--accent:#146c94;--soft:#eef6fa;--good:#157347;--bad:#a61b1b}"
        "*{box-sizing:border-box}body{max-width:1240px;margin:32px auto;padding:0 20px;"
        "color:var(--ink);font:14px/1.45 Segoe UI,Arial,sans-serif;background:#f4f6fa}"
        "main{background:#fff;border:1px solid var(--line);border-radius:12px;padding:28px;"
        "box-shadow:0 3px 12px #17203312}h1{margin:0 0 6px}h2{margin-top:28px}"
        ".subtitle,.muted{color:var(--muted)}.nav{margin:0 0 22px}.nav a,.action{font-weight:700}"
        ".state{border:1px solid var(--line);border-radius:10px;padding:18px;margin:18px 0}"
        ".state h2{margin:0 0 4px}.cards{display:grid;grid-template-columns:"
        "repeat(auto-fit,minmax(250px,1fr));gap:12px;margin-top:14px}.card{display:block;"
        "border:1px solid var(--line);border-radius:8px;padding:16px;text-decoration:none;"
        "color:var(--ink);background:#fbfcfe}.card:hover{border-color:var(--accent);"
        "box-shadow:0 2px 8px #146c9420}.card h3{margin:0 0 6px;color:var(--accent)}"
        "table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}"
        "th,td{padding:10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}"
        "th{background:var(--soft)}a{color:var(--accent)}code{font-size:12px;"
        "background:#edf0f5;padding:2px 5px;border-radius:4px}.valid{color:var(--good);"
        "font-weight:700}.invalid{color:var(--bad);font-weight:700}details{margin-top:14px}"
        "summary{cursor:pointer;font-weight:700}@media(max-width:700px){body{margin:10px auto;"
        "padding:0 10px}main{padding:18px}table{display:block;overflow:auto}}"
    )


def _write_catalog(
    report_root: Path,
    definition: ReportDefinition,
) -> tuple[Path, Path]:
    snapshots = [
        snapshot
        for manifest_path in sorted(report_root.glob("run-*/manifest.json"))
        if (snapshot := _catalog_snapshot(manifest_path, simulation_relative=False))
        is not None
    ]
    snapshots.sort(
        key=lambda item: (
            item.get("captured_at") or "",
            item.get("bundle_fingerprint") or "",
        ),
        reverse=True,
    )

    catalog_json = report_root / "catalog.json"
    _replace_catalog(
        catalog_json,
        json.dumps(
            {
                "archive_schema_version": ARCHIVE_SCHEMA_VERSION,
                "report": {
                    "id": definition.id,
                    "title": definition.display_name,
                    "schema_version": definition.schema_version,
                    "renderer_revision": definition.renderer_revision,
                },
                "snapshots": snapshots,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
    )

    rows = []
    for item in snapshots:
        quality = item["quality"]
        status = "VALID" if quality.get("is_valid") else "INVALID"
        status_class = "valid" if quality.get("is_valid") else "invalid"
        rows.append(
            "<tr>"
            f"<td><a class='action' href='{escape(item['report'], quote=True)}'>"
            "Open report</a></td>"
            f"<td>{escape(_format_captured_at(item.get('captured_at')))}</td>"
            f"<td>{escape(_coverage_summary(item['coverage']))}</td>"
            f"<td><span class='{status_class}'>{status}</span></td>"
            f"<td><code>{escape(str(item['model_state_fingerprint'])[:12])}</code></td>"
            "</tr>"
        )
    latest = snapshots[0] if snapshots else {}
    context = " / ".join(
        str(value)
        for value in (latest.get("study"), latest.get("simulation"))
        if value
    )
    title = f"{definition.display_name} archive"
    catalog_html = report_root / "catalog.html"
    _replace_catalog(
        catalog_html,
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{_catalog_style()}</style></head>"
        "<body><main><nav class='nav'><a href='../catalog.html'>← All report types for "
        "this simulation</a></nav>"
        f"<h1>{escape(definition.display_name)}</h1>"
        f"<p class='subtitle'>{escape(context)} / Immutable report history</p>"
        "<table><thead><tr><th>Report</th><th>Captured</th><th>Coverage</th>"
        "<th>Quality</th><th>Model state</th></tr></thead><tbody>"
        f"{''.join(rows)}</tbody></table></main></body></html>",
    )
    return catalog_html, catalog_json


def _model_state_anchor(fingerprint: str) -> str:
    return f"model-state-{fingerprint}"


def _write_simulation_catalog(simulation_root: Path) -> Path:
    snapshots = [
        snapshot
        for manifest_path in sorted(simulation_root.glob("*/run-*/manifest.json"))
        if (snapshot := _catalog_snapshot(manifest_path, simulation_relative=True))
        is not None
    ]
    snapshots.sort(
        key=lambda item: (
            item.get("captured_at") or "",
            item.get("bundle_fingerprint") or "",
        ),
        reverse=True,
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        grouped.setdefault(str(snapshot["model_state_fingerprint"]), []).append(snapshot)

    state_sections: list[str] = []
    for index, (model_state, state_snapshots) in enumerate(grouped.items()):
        latest_by_report: dict[str, dict[str, Any]] = {}
        for snapshot in state_snapshots:
            latest_by_report.setdefault(str(snapshot["report_id"]), snapshot)
        cards = []
        for snapshot in sorted(
            latest_by_report.values(), key=lambda item: str(item["report_title"]).casefold()
        ):
            quality = snapshot["quality"]
            status = "VALID" if quality.get("is_valid") else "INVALID"
            status_class = "valid" if quality.get("is_valid") else "invalid"
            cards.append(
                f"<a class='card' href='{escape(snapshot['report'], quote=True)}'>"
                f"<h3>{escape(str(snapshot['report_title']))}</h3>"
                f"<div>{escape(_coverage_summary(snapshot['coverage']))}</div>"
                f"<div class='muted'>{escape(_format_captured_at(snapshot['captured_at']))}"
                f" / <span class='{status_class}'>{status}</span></div></a>"
            )
        version_rows = "".join(
            "<tr>"
            f"<td>{escape(str(snapshot['report_title']))}</td>"
            f"<td><a href='{escape(snapshot['report'], quote=True)}'>Open report</a></td>"
            f"<td>{escape(_format_captured_at(snapshot['captured_at']))}</td>"
            f"<td><code>{escape(str(snapshot['bundle_fingerprint'])[:12])}</code></td>"
            "</tr>"
            for snapshot in state_snapshots
        )
        label = "Latest model state" if index == 0 else "Earlier model state"
        state_sections.append(
            f"<section class='state' id='{escape(_model_state_anchor(model_state), quote=True)}'>"
            f"<h2>{label}</h2><p class='muted'>Model state "
            f"<code>{escape(model_state[:16])}</code> / "
            f"{len(latest_by_report)} report type(s)</p>"
            f"<div class='cards'>{''.join(cards)}</div>"
            f"<details><summary>All archived versions ({len(state_snapshots)})</summary>"
            "<table><thead><tr><th>Report type</th><th>Report</th><th>Captured</th>"
            f"<th>Bundle</th></tr></thead><tbody>{version_rows}</tbody></table></details>"
            "</section>"
        )
    latest = snapshots[0] if snapshots else {}
    study = str(latest.get("study") or simulation_root.parent.name)
    simulation = str(latest.get("simulation") or simulation_root.name)
    title = f"{study} - {simulation} reports"
    catalog_html = simulation_root / "catalog.html"
    _replace_catalog(
        catalog_html,
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{_catalog_style()}</style></head>"
        f"<body><main><h1>{escape(title)}</h1>"
        "<p class='subtitle'>Browse every report type associated with the same simulation "
        "configuration. Reports are grouped by model state, with the newest version of each "
        "type shown first.</p>"
        f"{''.join(state_sections) or '<p>No archived reports are available.</p>'}"
        "</main></body></html>",
    )
    return catalog_html


def archive_report(
    archive_root: Path,
    definition: ReportDefinition,
    prepared: PreparedReport,
) -> ArchiveResult:
    """Create or reuse an immutable bundle for one prepared report."""
    if prepared.report_id != definition.id:
        raise ValueError(
            f"Prepared report {prepared.report_id!r} does not belong to {definition.id!r}"
        )

    resolved_archive_root = _require_external(archive_root, prepared)
    simulation_name = _directory_name(prepared.simulation_name)
    report_id = _directory_name(definition.id)

    records = _source_records(prepared.sources)
    model_state_fingerprint = _model_state_fingerprint(records)
    state_fingerprint = _state_fingerprint(records)
    bundle_fingerprint = _bundle_fingerprint(definition, state_fingerprint)
    study_archive = resolved_archive_root / prepared.study.resolve().name
    simulation_root = study_archive / simulation_name
    report_root = simulation_root / report_id
    destination = report_root / f"run-{bundle_fingerprint}"
    report_path = destination / "report.html"
    manifest_path = destination / "manifest.json"

    for path in (
        study_archive,
        simulation_root,
        report_root,
        destination,
        report_path,
        manifest_path,
        report_root / "catalog.html",
        report_root / "catalog.json",
        simulation_root / "catalog.html",
    ):
        _require_external(path, prepared)

    if destination.exists():
        if not report_path.is_file() or not manifest_path.is_file():
            raise FileExistsError(f"Incomplete archive bundle already exists: {destination}")
        catalog_html, catalog_json = _write_catalog(report_root, definition)
        simulation_catalog_html = _write_simulation_catalog(report_root.parent)
        return ArchiveResult(
            report_path,
            manifest_path,
            catalog_html,
            catalog_json,
            simulation_catalog_html,
            definition.id,
            model_state_fingerprint,
            state_fingerprint,
            bundle_fingerprint,
            True,
        )

    report_root.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".building-", dir=report_root))
    try:
        archived_sources: list[str] = []
        for source, record in zip(prepared.sources, records, strict=True):
            if source.archived_path is None or not record["exists"]:
                continue
            destination_source = temporary / source.archived_path
            if not _is_within(destination_source, temporary):
                raise ValueError(f"Archived source path escapes report bundle: {source.archived_path}")
            _require_external(destination_source, prepared)
            destination_source.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source.path, destination_source)
            if _file_digest(destination_source) != record["sha256"]:
                raise ValueError(f"Archive source changed after preparation: {source.path}")
            archived_sources.append(source.archived_path)

        temporary_report = temporary / "report.html"
        temporary_report.write_text(
            definition.render(
                prepared,
                {
                    "fingerprint": state_fingerprint,
                    "model_state_fingerprint": model_state_fingerprint,
                    "manifest": "manifest.json",
                    "model_state_catalog": f"../../catalog.html#{_model_state_anchor(model_state_fingerprint)}",
                },
            ),
            encoding="utf-8",
        )
        manifest = {
            "archive_schema_version": ARCHIVE_SCHEMA_VERSION,
            "report": {
                "id": definition.id,
                "title": definition.display_name,
                "schema_version": definition.schema_version,
                "renderer_revision": definition.renderer_revision,
            },
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "tool": {"name": "wat-fra-report", "version": _tool_version()},
            "study": {
                "name": prepared.study.resolve().name,
                "original_path": str(prepared.study.resolve()),
            },
            "simulation": prepared.simulation_name,
            "run_root": str(prepared.run_root.resolve()),
            "model_state": {
                "fingerprint": model_state_fingerprint,
                "algorithm": FINGERPRINT_ALGORITHM,
                "scope": MODEL_STATE_FINGERPRINT_SCOPE,
            },
            "state": {
                "fingerprint": state_fingerprint,
                "algorithm": FINGERPRINT_ALGORITHM,
                "scope": STATE_FINGERPRINT_SCOPE,
            },
            "bundle": {
                "fingerprint": bundle_fingerprint,
                "algorithm": FINGERPRINT_ALGORITHM,
                "scope": BUNDLE_FINGERPRINT_SCOPE,
            },
            "coverage": dict(prepared.coverage),
            "quality": dict(prepared.quality),
            "sources": records,
            "artifacts": {
                "report": "report.html",
                "sources": archived_sources,
            },
            "limitations": list(prepared.limitations),
        }
        (temporary / "manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise

    catalog_html, catalog_json = _write_catalog(report_root, definition)
    simulation_catalog_html = _write_simulation_catalog(report_root.parent)
    return ArchiveResult(
        report_path,
        manifest_path,
        catalog_html,
        catalog_json,
        simulation_catalog_html,
        definition.id,
        model_state_fingerprint,
        state_fingerprint,
        bundle_fingerprint,
        False,
    )
