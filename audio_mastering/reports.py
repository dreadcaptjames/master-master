"""JSON and HTML engineering reports, written to the private workspace only."""

from __future__ import annotations

import html
import json
import platform
import time
from pathlib import Path
from typing import Optional

import numpy as np

from . import __version__
from .analysis import _jsonable

LISTENING_NOTICE = (
    "Technical validation confirms measurable properties only (loudness, peaks, duration, decoding, "
    "objective encoding checks). It does not establish that the master sounds right. A final listening "
    "evaluation on trusted monitoring is required before commercial release."
)


def build_report(session) -> dict:
    """Collect everything known about the current session into a dictionary."""
    src = session.source
    approved = session.approved_label
    selected = session.selected_result()
    data = {
        "report_generated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "application_version": __version__,
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "notice": LISTENING_NOTICE,
        "source": src.info() if src else None,
        "reference": session.reference_info(),
        "original_analysis": session.analysis.summary() if session.analysis else None,
        "original_flags": session.analysis.flags if session.analysis else [],
        "passages": session.passage_dicts(),
        "settings": session.last_settings.to_dict() if session.last_settings else None,
        "candidates": [r.summary() for r in session.results.values()],
        "recommendation": session.recommendation,
        "selected_master": selected.label if selected else None,
        "listening_approval": {
            "approved_master": approved,
            "approved": approved is not None,
            "required": session.requires_approval,
            "export_master": session.export_label,
            "note": ("Approval is the user's subjective listening decision, recorded separately from technical checks."
                     if session.requires_approval else
                     "A single master was rendered, so no selection or approval step was required. "
                     "A final listening check is still recommended before release."),
        },
        "render_history": session.render_history,
        "exports": session.export_history,
    }
    if selected is not None:
        data["final_master"] = {
            "label": selected.label,
            "applied_stages": [s.name for s in selected.stages if s.status in ("applied", "partial")],
            "bypassed_stages": [s.name for s in selected.stages if s.status == "bypassed"],
            "before_after": before_after_table(session.analysis.summary(), selected.analysis.summary()),
            "warnings": selected.warnings,
            "revisions": [r.to_dict() for r in selected.revisions],
        }
    return _jsonable(data)


BEFORE_AFTER_KEYS = [
    ("Integrated loudness", "integrated_lufs", "LUFS"),
    ("Loudness range", "loudness_range_lu", "LU"),
    ("Max short-term loudness", "max_short_term_lufs", "LUFS"),
    ("True peak", "true_peak_dbtp", "dBTP"),
    ("Sample peak", "sample_peak_dbfs", "dBFS"),
    ("RMS", "rms_dbfs", "dBFS"),
    ("Crest factor", "crest_factor_db", "dB"),
    ("Peak-to-loudness ratio", "peak_to_loudness_ratio", "dB"),
    ("Dynamic range estimate", "dynamic_range_db", "dB"),
    ("Stereo correlation", "correlation", ""),
    ("Side/mid energy", "side_to_mid_db", "dB"),
    ("LF correlation (<120 Hz)", "lf_correlation", ""),
    ("Spectral centroid", "spectral_centroid_hz", "Hz"),
    ("Transient density", "transient_density_per_s", "/s"),
    ("DC offset", "dc_offset_dbfs", "dBFS"),
]


def before_after_table(before: dict, after: dict) -> list[dict]:
    rows = []
    for label, key, unit in BEFORE_AFTER_KEYS:
        b, a = before.get(key), after.get(key)
        delta = (a - b) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
        rows.append({"measurement": label, "unit": unit, "original": b, "master": a, "change": delta})
    return rows


def write_json(report: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def _fmt(v, digits: int = 2) -> str:
    if v is None:
        return "-"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return html.escape(str(v))


def _table(rows: list[dict], columns: list[tuple[str, str]]) -> str:
    head = "".join(f"<th>{html.escape(t)}</th>" for t, _ in columns)
    body = "".join("<tr>" + "".join(f"<td>{_fmt(r.get(k))}</td>" for _, k in columns) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _svg_lines(series: list[tuple[str, list[float], str]], hop: float, height: int = 160, y_range=None) -> str:
    width = 900
    values = [v for _, s, _ in series for v in s if v is not None and v > -80]
    if not values:
        return ""
    lo, hi = y_range or (min(values), max(values))
    if hi - lo < 1e-6:
        hi = lo + 1
    paths = []
    for name, s, color in series:
        n = len(s)
        if n < 2:
            continue
        pts = " ".join(f"{i / (n - 1) * width:.1f},{height - (min(max(v, lo), hi) - lo) / (hi - lo) * height:.1f}"
                       for i, v in enumerate(s) if v is not None)
        paths.append(f'<polyline fill="none" stroke="{color}" stroke-width="1.4" points="{pts}"><title>{html.escape(name)}</title></polyline>')
    legend = " ".join(f'<span style="color:{c}">&#9632; {html.escape(n)}</span>' for n, _, c in series)
    return (f'<div class="legend">{legend} <span class="muted">({lo:.1f} to {hi:.1f})</span></div>'
            f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="none" class="chart">{"".join(paths)}</svg>')


def write_html(report: dict, path: Path, session=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    parts = [f"<h1>Mastering Report</h1><p class='muted'>Generated {html.escape(report['report_generated'])} - "
             f"version {html.escape(report['application_version'])} - {html.escape(report['platform'])}</p>",
             f"<p class='notice'>{html.escape(report['notice'])}</p>"]
    src = report.get("source") or {}
    parts.append("<h2>Source</h2>" + _table([src], [("File", "name"), ("Duration (s)", "duration_seconds"),
                                                     ("Sample rate", "sample_rate"), ("Channels", "channel_configuration"),
                                                     ("Format", "format"), ("Subtype", "subtype")]))
    if report.get("reference"):
        parts.append("<h2>Reference</h2>" + _table([report["reference"]], [("File", "name"), ("Duration (s)", "duration_seconds")]))
    appr = report["listening_approval"]
    if appr["approved"]:
        status_text = "Approved: " + html.escape(str(appr["approved_master"]))
    elif not appr.get("required", True):
        status_text = "Single master: no approval required."
    else:
        status_text = "Not approved yet."
    parts.append(f"<h2>Listening approval</h2><p>{status_text} "
                 f"<span class='muted'>{html.escape(appr['note'])}</span></p>")
    fm = report.get("final_master")
    if fm:
        parts.append(f"<h2>Before / after - {html.escape(fm['label'])}</h2>" + _table(
            fm["before_after"], [("Measurement", "measurement"), ("Unit", "unit"), ("Original", "original"),
                                 ("Master", "master"), ("Change", "change")]))
        parts.append("<h3>Applied stages</h3><p>" + html.escape(", ".join(fm["applied_stages"]) or "none") + "</p>")
        parts.append("<h3>Bypassed stages</h3><p>" + html.escape(", ".join(fm["bypassed_stages"]) or "none") + "</p>")
        if fm["warnings"]:
            parts.append("<h3>Warnings</h3><ul>" + "".join(f"<li>{html.escape(w)}</li>" for w in fm["warnings"]) + "</ul>")
    if report.get("settings"):
        parts.append("<h2>Settings</h2>" + _table([{"k": k, "v": v} for k, v in report["settings"].items()],
                                                  [("Setting", "k"), ("Value", "v")]))
    for cand in report.get("candidates", []):
        parts.append(f"<h2>Candidate {html.escape(cand['label'])}</h2>")
        score = cand.get("score") or {}
        if score:
            parts.append(f"<p>Technical score: <b>{_fmt(score.get('total'), 1)}</b> / 100 "
                         f"<span class='muted'>({html.escape(score.get('disclaimer', ''))})</span></p>")
            parts.append(_table([{"c": k, "v": v} for k, v in score.get("components", {}).items()],
                                [("Component", "c"), ("Score", "v")]))
        parts.append("<h3>Processing decisions</h3>" + _table(
            [{"name": s["name"], "status": s["status"], "summary": s["summary"],
              "reasons": "; ".join(s.get("reasons") or [])} for s in cand["stages"]],
            [("Stage", "name"), ("Status", "status"), ("Summary", "summary"), ("Reasons", "reasons")]))
        parts.append("<h3>Measurements</h3>" + _table([{"k": k, "v": v} for k, v in cand["metrics"].items()],
                                                     [("Metric", "k"), ("Value", "v")]))
        if cand.get("revisions"):
            parts.append("<h3>Adaptive revisions</h3>" + _table(cand["revisions"], [
                ("#", "attempt"), ("Problem", "problem"), ("Parameter", "parameter"), ("Previous", "previous_value"),
                ("Revised", "revised_value"), ("Score before", "score_before"), ("Score after", "score_after"),
                ("Accepted", "accepted"), ("Explanation", "explanation")]))
        grh = cand.get("gain_reduction_history") or {}
        if grh.get("limiter_db"):
            parts.append("<h3>Gain-reduction history</h3>" + _svg_lines(
                [("Compressor GR (dB)", grh.get("compressor_db", []), "#c8a46a"),
                 ("Limiter GR (dB)", grh.get("limiter_db", []), "#e0675a")], grh.get("hop_seconds", 0.01)))
        if cand.get("passage_comparison"):
            parts.append("<h3>Passage comparison</h3>" + _table(cand["passage_comparison"], [
                ("Start", "start"), ("End", "end"), ("Descriptors", "descriptors"), ("Loudness Δ", "loudness_change_lu"),
                ("Crest Δ", "crest_change_db"), ("Transient Δ", "transient_change_db"),
                ("Comp GR mean", "compressor_gr_mean_db"), ("Limiter GR mean", "limiter_gr_mean_db"), ("Flags", "flags")]))
    if report.get("recommendation"):
        rec = report["recommendation"]
        parts.append("<h2>Recommendation</h2><p>" + html.escape(rec.get("explanation", "")) + "</p><ul>" +
                     "".join(f"<li>{html.escape(t)}</li>" for t in rec.get("tradeoffs", [])) + "</ul>")
    oa = report.get("original_analysis") or {}
    if oa:
        parts.append("<h2>Original analysis</h2>" + _table(
            [{"k": k, "v": v} for k, v in oa.items() if not isinstance(v, (list, dict))], [("Measurement", "k"), ("Value", "v")]))
        if report.get("original_flags"):
            parts.append("<ul>" + "".join(f"<li>{html.escape(f['message'])}</li>" for f in report["original_flags"]) + "</ul>")
    if report.get("passages"):
        parts.append("<h2>Whole-song dynamics</h2>" + _table(report["passages"], [
            ("#", "index"), ("Start", "start"), ("End", "end"), ("Description", "label"), ("Loudness", "loudness_lufs"),
            ("Crest", "crest_db"), ("Transients/s", "transient_density")]))
    if session is not None and session.analysis is not None and session.selected_result() is not None:
        b = session.analysis.series.to_dict(400)
        a = session.selected_result().analysis.series.to_dict(400)
        parts.append(_svg_lines([("Original short-term LUFS", b["short_term_lufs"], "#7aa2f7"),
                                 ("Master short-term LUFS", a["short_term_lufs"], "#3fc1b0")], b["short_term_lufs_hop_seconds"],
                                y_range=(-50, 0)))
    for exp in report.get("exports", []):
        parts.append(f"<h2>Export ({html.escape(str(exp.get('status')))})</h2>")
        for r in exp.get("reports", []):
            parts.append(f"<h3>{html.escape(Path(r['path']).name)} - {html.escape(r['status'])}</h3>" + _table(
                r["checks"], [("Check", "name"), ("Status", "status"), ("Detail", "message")]))
        if exp.get("errors"):
            parts.append("<ul>" + "".join(f"<li>{html.escape(e)}</li>" for e in exp["errors"]) + "</ul>")
    style = """body{font-family:Segoe UI,Helvetica,Arial,sans-serif;margin:32px;color:#1d2429;max-width:1200px}
    table{border-collapse:collapse;margin:8px 0 16px;width:100%;font-size:13px}th,td{border:1px solid #d3d9de;padding:4px 8px;text-align:left;vertical-align:top}
    th{background:#f1f4f6}h1{margin-bottom:0}h2{border-bottom:2px solid #1f8f86;padding-bottom:4px;margin-top:32px}.muted{color:#5e6a73}
    .notice{border-left:4px solid #c47f12;background:#fff8ec;padding:10px}.chart{width:100%;height:160px;background:#f7f9fa;border:1px solid #d3d9de}.legend{font-size:12px}"""
    doc = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>Mastering Report</title><style>{style}</style></head>"
           f"<body>{''.join(parts)}</body></html>")
    path.write_text(doc, encoding="utf-8")
    return path


def write_reports(session, directory: Optional[Path] = None) -> tuple[Path, Path]:
    report = build_report(session)
    directory = directory or (session.session_dir / "reports")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    j = write_json(report, directory / f"report-{stamp}.json")
    h = write_html(report, directory / f"report-{stamp}.html", session)
    return j, h


__all__ = ["build_report", "write_reports", "write_json", "write_html", "LISTENING_NOTICE", "np"]
