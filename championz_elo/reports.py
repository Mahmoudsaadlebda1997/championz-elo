"""Delta calculations and text reports."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any

from . import db, tz
from .client import GuildSnapshot, Member


STATUS_LABELS = {
    "up": "زاد",
    "down": "نزل",
    "same": "بدون تغيير",
    "new": "عضو جديد",
    "left": "خرج من الجيلد",
}


def _fmt_signed(value: int | None) -> str:
    if value is None:
        return "—"
    return f"+{value}" if value > 0 else str(value)


def diff_members(
    previous: dict[str, dict[str, Any]],
    current: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Compare two member maps keyed by character name."""
    names = sorted(set(previous) | set(current), key=str.lower)
    rows: list[dict[str, Any]] = []

    for name in names:
        prev = previous.get(name)
        curr = current.get(name)

        if prev is None and curr is not None:
            rows.append(
                {
                    "character": name,
                    "status": "new",
                    "delta": None,
                    "prev_elo": None,
                    "elo": curr.get("elo"),
                    "level": curr.get("level"),
                    "item_points": curr.get("item_points"),
                    "grant_name": curr.get("grant_name") or "",
                }
            )
            continue

        if curr is None and prev is not None:
            rows.append(
                {
                    "character": name,
                    "status": "left",
                    "delta": None,
                    "prev_elo": prev.get("elo"),
                    "elo": None,
                    "level": prev.get("level"),
                    "item_points": prev.get("item_points"),
                    "grant_name": prev.get("grant_name") or "",
                }
            )
            continue

        assert prev is not None and curr is not None
        prev_elo = prev.get("elo")
        elo = curr.get("elo")
        delta = (elo or 0) - (prev_elo or 0) if elo is not None and prev_elo is not None else None
        status = "same"
        if delta is not None:
            if delta > 0:
                status = "up"
            elif delta < 0:
                status = "down"

        rows.append(
            {
                "character": name,
                "status": status,
                "delta": delta,
                "prev_elo": prev_elo,
                "elo": elo,
                "level": curr.get("level"),
                "item_points": curr.get("item_points"),
                "grant_name": curr.get("grant_name") or "",
            }
        )

    return rows


def format_collect_report(
    snapshot: GuildSnapshot,
    snapshot_row: db.SnapshotRow,
    previous: db.SnapshotRow | None,
    rows: list[dict[str, Any]] | None,
) -> str:
    local_time = snapshot_row.captured_at_local.replace("T", " ")[:19]
    lines = [
        f"=== {snapshot.guild} @ {local_time} ===",
        f"Members: {snapshot.member_count} | ELO total: {snapshot.total_elo} | Item points: {snapshot.total_item_points}",
    ]

    if previous is None or rows is None:
        lines.append("Baseline snapshot saved (first reading).")
        for m in snapshot.members:
            lines.append(f"  {m.character:<16} lvl {m.level}  item {m.item_points}  elo {m.elo}")
        return "\n".join(lines)

    try:
        prev_dt = datetime.fromisoformat(previous.captured_at)
        curr_dt = datetime.fromisoformat(snapshot_row.captured_at)
        minutes = max(0, int((curr_dt - prev_dt).total_seconds() // 60))
        period = f"{minutes} min"
    except ValueError:
        period = "?"

    total_delta = snapshot.total_elo - previous.total_elo
    lines.append(f"Interval: {period} since previous snapshot ({previous.captured_at_local.replace('T', ' ')[:19]})")
    lines.append(f"Guild ELO change: {_fmt_signed(total_delta)}")

    gainers = [r for r in rows if r["status"] == "up"]
    losers = [r for r in rows if r["status"] == "down"]
    idle = [r for r in rows if r["status"] == "same"]
    joined = [r for r in rows if r["status"] == "new"]
    left = [r for r in rows if r["status"] == "left"]

    if gainers:
        lines.append("Gained ELO:")
        for r in sorted(gainers, key=lambda x: (-(x["delta"] or 0), x["character"].lower())):
            lines.append(
                f"  {_fmt_signed(r['delta']):>6}  {r['character']:<16} {r['elo']} (was {r['prev_elo']})"
            )
    else:
        lines.append("Gained ELO: nobody")

    if losers:
        lines.append("Lost ELO:")
        for r in sorted(losers, key=lambda x: (x["delta"] or 0, x["character"].lower())):
            lines.append(
                f"  {_fmt_signed(r['delta']):>6}  {r['character']:<16} {r['elo']} (was {r['prev_elo']})"
            )

    if idle:
        lines.append("No change this hour: " + ", ".join(r["character"] for r in idle))
    if joined:
        lines.append("New members: " + ", ".join(r["character"] for r in joined))
    if left:
        lines.append("Left members: " + ", ".join(r["character"] for r in left))

    return "\n".join(lines)


def _last_gain_map(conn: sqlite3.Connection, up_to_snapshot_id: int) -> dict[str, dict[str, Any]]:
    """Return each member's latest ELO increase timestamp."""
    snapshots = db.list_snapshots(conn)
    last_members: dict[str, dict[str, Any]] | None = None
    last_gain: dict[str, dict[str, Any]] = {}

    for snap in snapshots:
        members = db.get_members(conn, snap.id)
        if last_members is not None:
            for name, row in members.items():
                prev = last_members.get(name)
                if not prev:
                    continue
                prev_elo = prev.get("elo")
                elo = row.get("elo")
                if prev_elo is not None and elo is not None and elo > prev_elo:
                    last_gain[name] = {
                        "snapshot_id": snap.id,
                        "captured_at": snap.captured_at,
                        "at_local": snap.captured_at_local,
                        "delta": elo - prev_elo,
                        "elo": elo,
                    }
        last_members = members
        if snap.id >= up_to_snapshot_id:
            break

    return last_gain


def _apply_first_seen_baseline(
    conn: sqlite3.Connection,
    rows: list[dict[str, Any]],
    start_snapshot_id: int,
    latest_snapshot_id: int,
) -> list[dict[str, Any]]:
    """Give members who joined after the baseline a measured gain.

    diff_members() marks anyone absent from the baseline snapshot as "new"
    with delta=None, even if they gained Elo after first appearing (e.g. a
    member who joined today and then earned points would wrongly stay at
    zero gain). For those rows, use the member's earliest recorded Elo
    inside the window as their personal baseline and reclassify by the
    resulting delta. `is_new_member` preserves the fact that they joined
    inside the window.
    """
    new_names = {r["character"] for r in rows if r.get("status") == "new"}
    if not new_names:
        return rows

    first_seen: dict[str, Any] = {}
    for snap in db.list_snapshots(conn):
        if snap.id <= start_snapshot_id:
            continue
        if snap.id > latest_snapshot_id:
            break
        members = db.get_members(conn, snap.id)
        for name in new_names:
            if name not in first_seen and name in members:
                first_seen[name] = members[name].get("elo")
        if len(first_seen) == len(new_names):
            break

    for r in rows:
        if r.get("status") != "new":
            continue
        r["is_new_member"] = True
        first_elo = first_seen.get(r["character"])
        if first_elo is None or r.get("elo") is None:
            continue
        r["prev_elo"] = first_elo
        r["delta"] = int(r["elo"]) - int(first_elo)
        r["status"] = "up" if r["delta"] > 0 else "down" if r["delta"] < 0 else "same"
    return rows


def build_today_report(conn: sqlite3.Connection, date_str: str | None = None) -> dict[str, Any]:
    date_str = date_str or tz.local_now().strftime("%Y-%m-%d")
    today_snapshots = db.list_snapshots(conn, "local_date = ?", (date_str,))
    baseline = db.latest_snapshot(conn, before_date=date_str)

    if not today_snapshots:
        latest = db.latest_snapshot(conn)
        return {
            "date": date_str,
            "guild": latest.guild if latest else "",
            "guild_url": latest.source_url if latest else "https://electus.online/en/guild/ChampionZ",
            "has_data": False,
            "snapshots_count": 0,
            "first_at": None,
            "last_at": None,
            "last_local": latest.captured_at_local if latest else None,
            "member_count": latest.member_count if latest else 0,
            "total_elo": latest.total_elo if latest else 0,
            "total_elo_delta": 0,
            "total_gain_today": 0,
            "gainers": [],
            "losers": [],
            "sleepers": [],
            "new_members": [],
            "left_members": [],
            "rows": [],
            "timeline": {"labels": [], "columns": []},
        }

    latest = today_snapshots[-1]
    start = baseline or today_snapshots[0]
    start_members = db.get_members(conn, start.id)
    latest_members = db.get_members(conn, latest.id)
    diff_rows = diff_members(start_members, latest_members)
    diff_rows = _apply_first_seen_baseline(conn, diff_rows, start.id, latest.id)

    last_gain = _last_gain_map(conn, latest.id)
    latest_dt = datetime.fromisoformat(latest.captured_at)

    rows: list[dict[str, Any]] = []
    for r in diff_rows:
        gain_info = last_gain.get(r["character"])
        hours_ago = None
        if gain_info:
            try:
                gain_dt = datetime.fromisoformat(gain_info["captured_at"])
                hours_ago = round(max(0.0, (latest_dt - gain_dt).total_seconds() / 3600), 1)
            except ValueError:
                pass
        row = dict(r)
        row["last_gain_at"] = gain_info["at_local"] if gain_info else None
        row["last_gain_hours_ago"] = hours_ago
        row["last_gain_delta"] = gain_info["delta"] if gain_info else None
        rows.append(row)

    # Build hourly/checkpoint timeline for today.
    checkpoints: list[tuple[db.SnapshotRow, str, dict[str, dict[str, Any]]]] = []
    if baseline is not None:
        checkpoints.append((baseline, "قبل اليوم", db.get_members(conn, baseline.id)))
    else:
        checkpoints.append((start, start.captured_at_local[11:16], db.get_members(conn, start.id)))

    for snap in today_snapshots:
        checkpoints.append((snap, snap.captured_at_local[11:16], db.get_members(conn, snap.id)))

    labels: list[str] = []
    columns: list[dict[str, Any]] = []
    interval_totals: list[dict[str, Any]] = []

    for prev_cp, curr_cp in zip(checkpoints, checkpoints[1:]):
        prev_snap, prev_label, prev_members = prev_cp
        curr_snap, curr_label, curr_members = curr_cp
        delta_rows = diff_members(prev_members, curr_members)
        column = {
            "label": curr_label,
            "snapshot_id": curr_snap.id,
            "captured_at_local": curr_snap.captured_at_local,
            "deltas": {r["character"]: r["delta"] for r in delta_rows},
            "statuses": {r["character"]: r["status"] for r in delta_rows},
            "elo_totals": {
                name: row.get("elo") for name, row in curr_members.items()
            },
            "guild_delta": curr_snap.total_elo - prev_snap.total_elo,
            "interval_gain": sum(v for v in (r["delta"] for r in delta_rows) if v and v > 0),
            "total_gain": sum(v for v in (r["delta"] for r in delta_rows) if v and v > 0),
            "gainers_count": sum(1 for r in delta_rows if r["status"] == "up"),
            "sleepers_count": sum(1 for r in delta_rows if r["status"] == "same"),
        }
        labels.append(curr_label)
        columns.append(column)
        interval_totals.append(
            {
                "label": curr_label,
                "guild_delta": column["interval_gain"],
                "total_gain": column["total_gain"],
                "gainers_count": column["gainers_count"],
            }
        )

    latest_names = sorted(latest_members, key=str.lower)
    timeline_rows = []
    for name in latest_names:
        timeline_rows.append(
            {
                "character": name,
                "elo": latest_members[name].get("elo"),
                "values": [col["deltas"].get(name) for col in columns],
                "statuses": [col["statuses"].get(name) for col in columns],
            }
        )

    present_rows = [r for r in rows if r["status"] != "left"]
    gainers = sorted(
        [r for r in present_rows if r["status"] == "up"],
        key=lambda r: (-(r["delta"] or 0), r["character"].lower()),
    )
    losers = sorted(
        [r for r in present_rows if r["status"] == "down"],
        key=lambda r: (r["delta"] or 0, r["character"].lower()),
    )
    # Members with no measured gain (including any still-unmeasured new
    # member) count as sleeping so gainers+sleepers == members. New members
    # who gained since first appearing were reclassified to "up" above.
    sleepers = sorted(
        [r for r in present_rows if r["status"] in ("same", "new")],
        key=lambda r: (-(r["elo"] or 0), r["character"].lower()),
    )
    new_members = [r for r in present_rows if r.get("is_new_member") or r["status"] == "new"]
    left_members = [r for r in rows if r["status"] == "left"]

    total_gain_today = sum(int(r["delta"] or 0) for r in gainers)

    return {
        "date": date_str,
        "guild": latest.guild,
        "guild_url": latest.source_url,
        "has_data": True,
        "snapshots_count": len(today_snapshots),
        "first_at": today_snapshots[0].captured_at_local,
        "last_at": latest.captured_at_local,
        "last_local": latest.captured_at_local,
        "baseline_at": baseline.captured_at_local if baseline else None,
        "member_count": latest.member_count,
        "total_elo": latest.total_elo,
        "total_elo_delta": latest.total_elo - start.total_elo,
        "total_gain_today": total_gain_today,
        "total_item_points": latest.total_item_points,
        "gainers": gainers,
        "losers": losers,
        "sleepers": sleepers,
        "new_members": new_members,
        "left_members": left_members,
        "rows": rows,
        "timeline": {
            "labels": labels,
            "columns": columns,
            "rows": timeline_rows,
            "interval_totals": interval_totals,
        },
    }


def format_today_report(report: dict[str, Any]) -> str:
    if not report.get("has_data"):
        msg = f"=== {report.get('date')} ===\nNo snapshots recorded for this date yet."
        if report.get("last_local"):
            msg += f"\nLatest snapshot: {report['last_local'].replace('T', ' ')[:19]}"
        return msg

    def fmt_gain(r: dict[str, Any]) -> str:
        return f"  {_fmt_signed(r['delta']):>7}  {r['character']:<16} {r['elo']}"

    lines = [
        f"=== {report['guild']} — {report['date']} ===",
        f"Snapshots today: {report['snapshots_count']} | Last reading: {report['last_local'].replace('T', ' ')[:19]}",
        f"Guild ELO: {report['total_elo']} ({_fmt_signed(report['total_elo_delta'])} today)",
        f"Members: {report['member_count']} | Awake (gained ELO): {len(report['gainers'])} | Sleeping: {len(report['sleepers'])}",
        "",
        "Gained ELO today:",
    ]
    if report["gainers"]:
        for r in report["gainers"]:
            last = ""
            if r.get("last_gain_hours_ago") is not None:
                last = f"  (last +{r['last_gain_delta']} ~{r['last_gain_hours_ago']}h ago)"
            lines.append(fmt_gain(r) + last)
    else:
        lines.append("  Nobody gained ELO yet today.")

    if report["losers"]:
        lines.append("")
        lines.append("Lost ELO today:")
        for r in report["losers"]:
            lines.append(fmt_gain(r))

    lines.append("")
    lines.append("Sleeping today (no ELO change):")
    if report["sleepers"]:
        for r in report["sleepers"]:
            last = "never recorded"
            if r.get("last_gain_at"):
                last = f"last gain {r['last_gain_at'].replace('T', ' ')[:16]}"
                if r.get("last_gain_hours_ago") is not None:
                    last += f" (~{r['last_gain_hours_ago']}h ago)"
            lines.append(f"  {r['character']:<16} {str(r['elo']):>6}  {last}")
    else:
        lines.append("  Nobody is sleeping today.")

    if report["new_members"]:
        lines.append("")
        lines.append("New members today: " + ", ".join(r["character"] for r in report["new_members"]))
    if report["left_members"]:
        lines.append("")
        lines.append("Left today: " + ", ".join(r["character"] for r in report["left_members"]))

    totals = report["timeline"]["interval_totals"]
    if totals:
        lines.append("")
        lines.append("Hourly guild ELO gain:")
        for t in totals:
            lines.append(
                f"  {t['label']}: {_fmt_signed(t['guild_delta'])} (gross +{t['total_gain']}, {t['gainers_count']} gained)"
            )

    return "\n".join(lines)


def build_history(conn: sqlite3.Connection, limit: int = 48) -> list[dict[str, Any]]:
    snapshots = db.list_snapshots(conn)
    selected = snapshots[-limit:]
    out: list[dict[str, Any]] = []
    prev_id = None
    if snapshots and len(snapshots) > len(selected):
        prev_id = snapshots[-len(selected) - 1].id

    prev_snapshot = next((s for s in snapshots if s.id == prev_id), None) if prev_id else None

    for snap in selected:
        delta = None
        gain = None
        top_gainer = None
        if prev_snapshot is not None:
            prev_members = db.get_members(conn, prev_snapshot.id)
            curr_members = db.get_members(conn, snap.id)
            rows = diff_members(prev_members, curr_members)
            delta = snap.total_elo - prev_snapshot.total_elo
            up = [r for r in rows if r["status"] == "up"]
            gain = sum(int(r["delta"] or 0) for r in up)
            if up:
                top_gainer = max(up, key=lambda r: r["delta"] or 0)
        out.append(
            {
                "id": snap.id,
                "at_local": snap.captured_at_local,
                "local_date": snap.local_date,
                "local_hour": snap.local_hour,
                "total_elo": snap.total_elo,
                "member_count": snap.member_count,
                "delta": delta,
                "gain": gain,
                "top_gainer": top_gainer,
            }
        )
        prev_snapshot = snap

    return out


def build_daily_archive(conn: sqlite3.Connection, limit: int = 30) -> list[dict[str, Any]]:
    """Daily total Elo gained (gross positive gains) since the last reset.

    The baseline of each day is the last snapshot taken before that day, i.e. the
    state right before the daily reset. Days are returned newest first.
    """
    snapshots = db.list_snapshots(conn)
    dates: list[str] = []
    by_date: dict[str, list[db.SnapshotRow]] = {}
    for snap in snapshots:
        if snap.local_date not in by_date:
            by_date[snap.local_date] = []
            dates.append(snap.local_date)
        by_date[snap.local_date].append(snap)

    days: list[dict[str, Any]] = []
    prev_last: db.SnapshotRow | None = None
    for date_str in dates:
        day_snaps = by_date[date_str]
        has_baseline = prev_last is not None
        baseline = prev_last if prev_last is not None else day_snaps[0]
        latest = day_snaps[-1]
        baseline_members = db.get_members(conn, baseline.id)
        latest_members = db.get_members(conn, latest.id)
        rows = diff_members(baseline_members, latest_members)
        rows = _apply_first_seen_baseline(conn, rows, baseline.id, latest.id)
        up = [r for r in rows if r["status"] == "up"]
        down = [r for r in rows if r["status"] == "down"]
        same = [r for r in rows if r["status"] in ("same", "new")]
        top = max(up, key=lambda r: r["delta"] or 0) if up else None
        days.append(
            {
                "date": date_str,
                "total_gain": sum(int(r["delta"] or 0) for r in up),
                "net_delta": latest.total_elo - baseline.total_elo if has_baseline else 0,
                "gainers_count": len(up),
                "losers_count": len(down),
                "sleepers_count": len(same),
                "member_count": latest.member_count,
                "snapshots_count": len(day_snaps),
                "first_at": day_snaps[0].captured_at_local,
                "last_at": latest.captured_at_local,
                "top_gainer": top,
                "has_baseline": has_baseline,
            }
        )
        prev_last = latest

    return list(reversed(days[-limit:]))


def _period_rows(conn: sqlite3.Connection, start_snapshot: db.SnapshotRow, latest: db.SnapshotRow) -> list[dict[str, Any]]:
    """Diff rows between two snapshots, enriched with last-gain info."""
    start_members = db.get_members(conn, start_snapshot.id)
    latest_members = db.get_members(conn, latest.id)
    diff_rows = diff_members(start_members, latest_members)
    diff_rows = _apply_first_seen_baseline(conn, diff_rows, start_snapshot.id, latest.id)
    last_gain = _last_gain_map(conn, latest.id)
    latest_dt = datetime.fromisoformat(latest.captured_at)
    rows: list[dict[str, Any]] = []
    for r in diff_rows:
        gain_info = last_gain.get(r["character"])
        hours_ago = None
        if gain_info:
            try:
                gain_dt = datetime.fromisoformat(gain_info["captured_at"])
                hours_ago = round(max(0.0, (latest_dt - gain_dt).total_seconds() / 3600), 1)
            except ValueError:
                pass
        row = dict(r)
        row["last_gain_at"] = gain_info["at_local"] if gain_info else None
        row["last_gain_hours_ago"] = hours_ago
        row["last_gain_delta"] = gain_info["delta"] if gain_info else None
        rows.append(row)
    return rows


PERIOD_DEFS: list[tuple[str, tuple[str, int]]] = [
    ("1h", ("hours", 1)),
    ("3h", ("hours", 3)),
    ("6h", ("hours", 6)),
    ("12h", ("hours", 12)),
    ("18h", ("hours", 18)),
    ("1d", ("today", 1)),
    ("2d", ("days", 2)),
    ("3d", ("days", 3)),
    ("4d", ("days", 4)),
    ("5d", ("days", 5)),
    ("6d", ("days", 6)),
    ("7d", ("days", 7)),
    ("30d", ("days", 30)),
]


def build_period_report(conn: sqlite3.Connection, kind: str, amount: int) -> dict[str, Any]:
    """Elo gains over a trailing window: last N hours, today, or last N days.

    Baseline is the last snapshot taken before the window starts (state right
    before the window), matching the daily-reset semantics of
    build_today_report / build_daily_archive. Hour windows are anchored at
    the latest snapshot so the range always ends at the freshest data.
    """
    from datetime import timedelta

    key = f"{amount}h" if kind == "hours" else f"{amount}d"
    today_str = tz.local_now().strftime("%Y-%m-%d")
    snapshots = db.list_snapshots(conn)
    latest = db.latest_snapshot(conn)

    if kind == "hours":
        if latest is not None:
            latest_dt = datetime.fromisoformat(latest.captured_at)
            latest_local_dt = datetime.fromisoformat(latest.captured_at_local)
        else:
            latest_dt = latest_local_dt = datetime.now()
        window_start_dt = latest_dt - timedelta(hours=amount)
        window = [
            s for s in snapshots
            if datetime.fromisoformat(s.captured_at) >= window_start_dt
        ]
        baseline = next(
            (s for s in reversed(snapshots) if datetime.fromisoformat(s.captured_at) < window_start_dt),
            None,
        )
        from_str = (latest_local_dt - timedelta(hours=amount)).strftime("%Y-%m-%d %H:%M")
        to_str = latest_local_dt.strftime("%Y-%m-%d %H:%M")
    else:
        days = 1 if kind == "today" else amount
        start_date = (datetime.strptime(today_str, "%Y-%m-%d") - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        window = [s for s in snapshots if start_date <= s.local_date <= today_str]
        baseline = db.latest_snapshot(conn, before_date=start_date)
        from_str = start_date
        to_str = today_str

    empty = {
        "period": key,
        "from_date": from_str,
        "to_date": to_str,
        "total_gain": 0,
        "gainers": [],
        "losers": [],
        "sleepers": [],
        "rows": [],
        "member_count": latest.member_count if latest else 0,
        "total_elo": latest.total_elo if latest else 0,
        "snapshots_count": 0,
    }
    if not window or latest is None:
        return empty

    start = baseline or window[0]
    rows = _period_rows(conn, start, latest)

    present_rows = [r for r in rows if r["status"] != "left"]
    gainers = sorted(
        [r for r in present_rows if r["status"] == "up"],
        key=lambda r: (-(r["delta"] or 0), r["character"].lower()),
    )
    losers = sorted(
        [r for r in present_rows if r["status"] == "down"],
        key=lambda r: (r["delta"] or 0, r["character"].lower()),
    )
    # Members with no measured gain (including any still-unmeasured new
    # member) count as sleeping so gainers+sleepers == members.
    sleepers = sorted(
        [r for r in present_rows if r["status"] in ("same", "new")],
        key=lambda r: (-(r["elo"] or 0), r["character"].lower()),
    )

    return {
        "period": key,
        "from_date": from_str,
        "to_date": to_str,
        "total_gain": sum(int(r["delta"] or 0) for r in gainers),
        "gainers": gainers,
        "losers": losers,
        "sleepers": sleepers,
        "rows": rows,
        "member_count": latest.member_count,
        "total_elo": latest.total_elo,
        "snapshots_count": len(window),
        "baseline_at": start.captured_at_local,
    }


def build_player_daily(conn: sqlite3.Connection, limit: int = 7) -> dict[str, Any]:
    """Per-player Elo gain for each of the last `limit` recorded days.

    Each day's gain is measured against the last snapshot before that day
    (the pre-reset state), consistent with build_daily_archive.
    """
    snapshots = db.list_snapshots(conn)
    if not snapshots:
        return {"dates": [], "rows": []}

    by_date: dict[str, list[db.SnapshotRow]] = {}
    for snap in snapshots:
        by_date.setdefault(snap.local_date, []).append(snap)
    dates = sorted(by_date)[-limit:]

    # Index of each snapshot in the full chronological list, for baselines.
    position = {snap.id: i for i, snap in enumerate(snapshots)}

    def baseline_before(date_str: str) -> db.SnapshotRow | None:
        first_id = by_date[date_str][0].id
        idx = position[first_id]
        return snapshots[idx - 1] if idx > 0 else None

    gains_by_date: dict[str, dict[str, Any]] = {}
    for date_str in dates:
        baseline = baseline_before(date_str) or by_date[date_str][0]
        latest = by_date[date_str][-1]
        rows = diff_members(db.get_members(conn, baseline.id), db.get_members(conn, latest.id))
        rows = _apply_first_seen_baseline(conn, rows, baseline.id, latest.id)
        gains_by_date[date_str] = {r["character"]: r["delta"] for r in rows}

    latest_snap = snapshots[-1]
    latest_members = db.get_members(conn, latest_snap.id)
    player_rows: list[dict[str, Any]] = []
    for name, member in latest_members.items():
        days_map = {d: gains_by_date[d].get(name) for d in dates}
        total = sum(v for v in days_map.values() if v is not None)
        player_rows.append(
            {
                "character": name,
                "elo": member.get("elo"),
                "level": member.get("level"),
                "grant_name": member.get("grant_name") or "",
                "total_gain": total,
                "days": days_map,
            }
        )
    player_rows.sort(key=lambda r: (-r["total_gain"], r["character"].lower()))
    return {"dates": dates, "rows": player_rows}
