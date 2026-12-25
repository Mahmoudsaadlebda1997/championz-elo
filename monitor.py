#!/usr/bin/env python3
"""Championz Elo Monitor — track guild ELO hourly.

Usage examples:
    python monitor.py collect            # take a snapshot now (and update dashboard)
    python monitor.py today              # who gained ELO today / who is sleeping
    python monitor.py history --limit 24 # last snapshots
    python monitor.py dashboard          # write data/report.html
    python monitor.py serve              # live dashboard on http://127.0.0.1:8765
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from championz_elo import dashboard, db, reports  # noqa: E402
from championz_elo.client import DEFAULT_URL, ElectusClient  # noqa: E402


def _configure_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    db_path = Path(args.db or os.environ.get("CHAMPIONZ_DB") or BASE_DIR / "data" / "elo.db").resolve()
    data_dir = db_path.parent
    cookie_path = data_dir / "cookies.json"
    report_path = Path(
        getattr(args, "output", None)
        or os.environ.get("CHAMPIONZ_DASHBOARD")
        or data_dir / "report.html"
    ).resolve()
    return db_path, cookie_path, report_path


def _write_dashboard(conn: Any, report_path: Path) -> None:
    report, history = dashboard.build_full_report(conn)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        dashboard.render_dashboard(report, history, auto_refresh=True),
        encoding="utf-8",
    )


def cmd_collect(args: argparse.Namespace) -> int:
    db_path, cookie_path, report_path = _paths(args)
    url = args.url or os.environ.get("CHAMPIONZ_URL") or DEFAULT_URL

    conn = db.connect(db_path)
    try:
        client = ElectusClient(url=url, cookie_file=cookie_path, timeout=args.timeout)
        snapshot = client.fetch()

        now = datetime.now(timezone.utc)
        snapshot_id, previous = db.insert_snapshot(conn, snapshot, now)

        row = conn.execute("SELECT * FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        snapshot_row = db.SnapshotRow.from_db(row)

        rows = None
        if previous is not None:
            prev_members = db.get_members(conn, previous.id)
            curr_members = db.get_members(conn, snapshot_id)
            rows = reports.diff_members(prev_members, curr_members)

        print(reports.format_collect_report(snapshot, snapshot_row, previous, rows))

        if not args.no_dashboard:
            try:
                _write_dashboard(conn, report_path)
                print(f"\nDashboard updated: {report_path}")
            except Exception as exc:  # keep the snapshot even if dashboard rendering fails
                print(f"\nWarning: snapshot saved but dashboard update failed: {exc}", file=sys.stderr)
    finally:
        conn.close()

    return 0


def cmd_today(args: argparse.Namespace) -> int:
    db_path, _, report_path = _paths(args)
    conn = db.connect(db_path)
    try:
        report = reports.build_today_report(conn, date_str=args.date)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        else:
            print(reports.format_today_report(report))
        if not args.no_dashboard and not args.json:
            try:
                _write_dashboard(conn, report_path)
            except Exception as exc:
                print(f"Warning: dashboard update failed: {exc}", file=sys.stderr)
    finally:
        conn.close()
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    db_path, _, _ = _paths(args)
    conn = db.connect(db_path)
    try:
        history = reports.build_history(conn, limit=args.limit)
        if not history:
            print("No snapshots recorded yet.")
            return 0
        print(f"{'الوقت':<20} {'إجمالي Elo':>10} {'التغير':>8} {'أعلى زيادة':<28} {'أعضاء':>6}")
        for h in history:
            top = h.get("top_gainer")
            top_text = f"{top['character']} ({reports._fmt_signed(top['delta'])})" if top else "—"
            delta = reports._fmt_signed(h.get("delta")) if h.get("delta") is not None else "—"
            print(
                f"{h['at_local'].replace('T', ' ')[:19]:<20} {h['total_elo']:>10} {delta:>8} {top_text:<28} {h['member_count']:>6}"
            )
    finally:
        conn.close()
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    db_path, _, report_path = _paths(args)
    conn = db.connect(db_path)
    try:
        _write_dashboard(conn, report_path)
        print(f"Dashboard written: {report_path}")
    finally:
        conn.close()
    return 0


def cmd_build_site(args: argparse.Namespace) -> int:
    """Build the static site (index.html + assets + JSON data) for GitHub Pages."""
    db_path, _, _ = _paths(args)
    out_dir = Path(args.output or BASE_DIR / "docs").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    conn = db.connect(db_path)
    try:
        report, history = dashboard.build_full_report(conn)
        (out_dir / "index.html").write_text(
            dashboard.render_dashboard(report, history, auto_refresh=False),
            encoding="utf-8",
        )
        data_dir = out_dir / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        (data_dir / "today.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        (data_dir / "history.json").write_text(
            json.dumps(history, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        (out_dir / ".nojekyll").write_text("", encoding="utf-8")

        assets_src = BASE_DIR / "assets"
        if assets_src.exists():
            assets_dst = out_dir / "assets"
            assets_dst.mkdir(parents=True, exist_ok=True)
            for item in assets_src.iterdir():
                if item.is_file():
                    shutil.copy2(item, assets_dst / item.name)

        print(f"Static site written: {out_dir}")
    finally:
        conn.close()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    db_path, _, _ = _paths(args)
    # Ensure the DB/schema exists before serving.
    conn = db.connect(db_path)
    conn.close()
    dashboard.serve(str(db_path), host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Championz Elo Monitor")
    parser.add_argument("--db", help="Path to the SQLite database (default: data/elo.db)")
    sub = parser.add_subparsers(dest="command")

    collect = sub.add_parser("collect", help="Fetch the guild page and save a snapshot")
    collect.add_argument("--url", default=None, help="Guild page URL")
    collect.add_argument("--timeout", type=int, default=30)
    collect.add_argument("--no-dashboard", action="store_true", help="Do not regenerate report.html")
    collect.add_argument("--output", default=None, help="Dashboard HTML output path")
    collect.set_defaults(func=cmd_collect)

    today = sub.add_parser("today", help="Show today's Elo gains and sleeping players")
    today.add_argument("--date", default=None, help="Date YYYY-MM-DD (default: today)")
    today.add_argument("--json", action="store_true", help="Print JSON instead of text")
    today.add_argument("--no-dashboard", action="store_true")
    today.add_argument("--output", default=None)
    today.set_defaults(func=cmd_today)

    history = sub.add_parser("history", help="Show recent snapshots")
    history.add_argument("--limit", type=int, default=24)
    history.set_defaults(func=cmd_history)

    dash = sub.add_parser("dashboard", help="Generate the HTML dashboard")
    dash.add_argument("--output", default=None, help="Output HTML path")
    dash.set_defaults(func=cmd_dashboard)

    site = sub.add_parser("build-site", help="Build the static website (docs/) for GitHub Pages")
    site.add_argument("--output", default=None, help="Output directory (default: docs)")
    site.set_defaults(func=cmd_build_site)

    serve = sub.add_parser("serve", help="Serve the live dashboard")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=int(os.environ.get("CHAMPIONZ_PORT", "8765")))
    serve.set_defaults(func=cmd_serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not getattr(args, "command", None):
        # Default action: take a snapshot.
        args = parser.parse_args(["collect", *(argv or [])])

    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
