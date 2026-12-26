"""Premium Arabic HTML dashboard + tiny HTTP server."""

from __future__ import annotations

import base64
import html
import json
import mimetypes
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import reports

BASE_DIR = Path(__file__).resolve().parent.parent
LOGO_PATH = BASE_DIR / "assets" / "championz-logo.jpg"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _signed(value: Any) -> str:
    if value is None:
        return "—"
    value = int(value)
    return f"+{value}" if value > 0 else str(value)


def _time_short(value: str | None) -> str:
    if not value:
        return "—"
    return value.replace("T", " ")[:16]


def _delta_class(value: Any, status: str | None = None) -> str:
    if status == "new":
        return "delta-new"
    if value is None:
        return "delta-none"
    if value > 0:
        return "delta-up"
    if value < 0:
        return "delta-down"
    return "delta-flat"


def _initials(name: str) -> str:
    clean = "".join(ch for ch in name if ch.isalnum())
    return (clean[:2] or "?").upper()


def _logo_data_uri() -> str:
    if not LOGO_PATH.exists():
        return ""
    mime = mimetypes.guess_type(str(LOGO_PATH))[0] or "image/jpeg"
    encoded = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _safe_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str).replace("</", "<\\/")


def _share_percent(delta: int, max_delta: int) -> int:
    if max_delta <= 0 or delta <= 0:
        return 0
    return max(8, int(round(delta / max_delta * 100)))


def render_dashboard(
    report: dict[str, Any],
    history: list[dict[str, Any]] | None = None,
    auto_refresh: bool = True,
) -> str:
    guild = report.get("guild") or "ChampionZ"
    date_str = report.get("date") or ""
    has_data = bool(report.get("has_data"))
    logo = _logo_data_uri()
    logo_tag = (
        f'<img src="{logo}" alt="ChampionZ Guild Logo" class="brand-logo">'
        if logo
        else '<div class="brand-logo brand-logo-fallback">C</div>'
    )

    gainers = report.get("gainers", [])
    sleepers = report.get("sleepers", [])
    losers = report.get("losers", [])
    max_delta = max([int(r.get("delta") or 0) for r in gainers] or [0])

    # ---- Leaderboard ----
    rows_html = []
    for idx, r in enumerate(gainers, start=1):
        rank_cls = f"rank-{idx}" if idx <= 3 else ""
        medal = f"<span class='medal'>{idx}</span>"
        pct = _share_percent(int(r.get("delta") or 0), max_delta)
        last = "—"
        if r.get("last_gain_at"):
            last = _time_short(r["last_gain_at"])
            if r.get("last_gain_hours_ago") is not None:
                last += f" <span class='muted'>(منذ {r['last_gain_hours_ago']} س)</span>"
        grant = (
            f"<span class='grant-pill'>{_e(r['grant_name'])}</span>"
            if r.get("grant_name")
            else "<span class='muted'>—</span>"
        )
        rows_html.append(
            f"""
            <tr class="lb-row {rank_cls}">
              <td class="rank-cell">{medal}</td>
              <td>
                <div class="player-cell">
                  <div class="avatar">{_e(_initials(r['character']))}</div>
                  <div class="player-meta">
                    <div class="player-name">{_e(r['character'])}</div>
                    <div class="player-sub">Lv. {_e(r.get('level') or '—')} {grant}</div>
                  </div>
                </div>
              </td>
              <td class="gain-cell">
                <div class="gain-value">+{_e(r.get('delta') or 0)}</div>
                <div class="gain-bar"><span style="width:{pct}%"></span></div>
              </td>
              <td class="last-cell">{last}</td>
            </tr>"""
        )
    if not rows_html:
        rows_html.append(
            "<tr><td colspan='4' class='empty-state'>لسه محدش زاد Elo النهارده — الكل نايم 😴</td></tr>"
        )

    # ---- Sleepers ----
    sleepers_html = []
    for r in sleepers:
        if r.get("last_gain_at"):
            last = _time_short(r["last_gain_at"])
            if r.get("last_gain_hours_ago") is not None:
                last += f" (منذ {r['last_gain_hours_ago']} س)"
        else:
            last = "مفيش زيادة مسجلة"
        grant = (
            f"<span class='grant-pill'>{_e(r['grant_name'])}</span>"
            if r.get("grant_name")
            else ""
        )
        sleepers_html.append(
            f"""
            <div class="sleeper-card">
              <div class="avatar avatar-dim">{_e(_initials(r['character']))}</div>
              <div class="sleeper-info">
                <div class="sleeper-name">{_e(r['character'])} {grant}</div>
                <div class="sleeper-last">آخر زيادة: {_e(last)}</div>
              </div>
              <div class="sleeper-elo">
                <span class="delta-flat">0</span>
                <small>زيادة</small>
              </div>
            </div>"""
        )
    if not sleepers_html:
        sleepers_html.append(
            "<div class='empty-state'>مفيش حد نايم النهارده — الجيلد كله شغال 🔥</div>"
        )

    # ---- Daily archive (total gain per day) ----
    archive = report.get("daily_archive") or []
    archive_rows = []
    for day in archive:
        top = day.get("top_gainer")
        top_text = f"{top['character']} (+{_e(top.get('delta') or 0)})" if top else "—"
        baseline_note = "" if day.get("has_baseline") else " <span class='muted'>(أول يوم)</span>"
        archive_rows.append(
            f"<tr><td>{_e(day.get('date'))}{baseline_note}</td>"
            f"<td class='num delta-up big-delta'>+{_e(day.get('total_gain') or 0)}</td>"
            f"<td class='num'>{_e(day.get('gainers_count') or 0)}</td>"
            f"<td class='num'>{_e(day.get('sleepers_count') or 0)}</td>"
            f"<td>{top_text}</td>"
            f"<td class='num muted'>{_e(day.get('snapshots_count') or 0)}</td></tr>"
        )
    archive_body = "\n".join(archive_rows) or (
        "<tr><td colspan='6' class='empty-state'>مفيش أيام مسجلة لسه</td></tr>"
    )

    # ---- Per-player gain each day ----
    player_daily = report.get("player_daily") or {}
    pd_dates = player_daily.get("dates") or []
    pd_rows = player_daily.get("rows") or []
    pd_head = "".join(f"<th class='num'>{_e(d[5:])}</th>" for d in pd_dates)
    pd_body_rows = []
    for r in pd_rows:
        grant = (
            f"<span class='grant-pill'>{_e(r['grant_name'])}</span>"
            if r.get("grant_name")
            else "<span class='muted'>—</span>"
        )
        cells = []
        for d in pd_dates:
            value = (r.get("days") or {}).get(d)
            if value is None:
                cells.append("<td class='num delta-none'>—</td>")
            elif value > 0:
                cells.append(f"<td class='num delta-up'>+{_e(value)}</td>")
            elif value < 0:
                cells.append(f"<td class='num delta-down'>{_e(value)}</td>")
            else:
                cells.append("<td class='num delta-flat'>0</td>")
        pd_body_rows.append(
            f"<tr><td><div class='player-cell'><div class='avatar'>{_e(_initials(r['character']))}</div>"
            f"<div class='player-meta'><div class='player-name'>{_e(r['character'])}</div>"
            f"<div class='player-sub'>Lv. {_e(r.get('level') or '—')} {grant}</div></div></div></td>"
            f"<td class='num'>{_e(r.get('elo') or 0)}</td>"
            f"<td class='num delta-up big-delta'>+{_e(r.get('total_gain') or 0)}</td>"
            f"{''.join(cells)}</tr>"
        )
    player_daily_body = "\n".join(pd_body_rows) or (
        "<tr><td colspan='4' class='empty-state'>مفيش بيانات لسه</td></tr>"
    )

    # ---- Hourly matrix ----
    timeline = report.get("timeline") or {}
    labels = timeline.get("labels") or []
    t_rows = timeline.get("rows") or []
    t_totals = timeline.get("interval_totals") or []

    if labels:
        strip = "".join(
            f"""
            <div class="interval-chip {'chip-up' if (t.get('total_gain') or 0) > 0 else ''}">
              <span class="chip-time">{_e(t.get('label'))}</span>
              <span class="chip-delta">+{_e(t.get('total_gain') or 0)}</span>
              <span class="chip-sub">{_e(t.get('gainers_count') or 0)} لاعب زاد</span>
            </div>"""
            for t in t_totals
        )
        matrix_head = "".join(f"<th class='num'>{_e(label)}</th>" for label in labels)
        matrix_rows = []
        for row in t_rows:
            values = row.get("values") or []
            statuses = row.get("statuses") or []
            cells = []
            for i, value in enumerate(values):
                status = statuses[i] if i < len(statuses) else None
                cells.append(
                    f"<td class='num heat {_delta_class(value, status)}'>{_signed(value)}</td>"
                )
            matrix_rows.append(
                f"<tr><td class='player sticky'><div class='matrix-name'>{_e(row['character'])}</div>"
                f"<div class='matrix-elo'>{_e(row.get('elo') or 0)}</div></td>"
                f"{''.join(cells)}</tr>"
            )
        matrix_body = "\n".join(matrix_rows) or (
            f"<tr><td colspan='{len(labels) + 1}' class='empty-state'>لا توجد قراءات كافية</td></tr>"
        )
        total_cells = "".join(
            f"<td class='num heat {_delta_class(t.get('total_gain'))}'>{_signed(t.get('total_gain'))}</td>"
            for t in t_totals
        )
        awake_cells = "".join(f"<td class='num'>{_e(t.get('gainers_count'))}</td>" for t in t_totals)
        matrix_section = f"""
        <section class="panel" id="matrixPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> <span data-ar="حركة الزيادة مع كل قراءة" data-en="Gain movement with every reading">حركة الزيادة مع كل قراءة</span></h2>
              <p class="panel-sub" data-ar="كل عمود = قراءة جديدة (كل ~31 دقيقة)، والأرقام = قد إيه كل لاعب زاد عن القراءة اللي قبلها" data-en="Each column = a new reading (every ~31 min); numbers = how much each player gained vs the previous reading">كل عمود = قراءة جديدة (كل ~31 دقيقة)، والأرقام = قد إيه كل لاعب زاد عن القراءة اللي قبلها</p>
            </div>
            <div class="legend">
              <span><i class="lg lg-up"></i> <span data-ar="زيادة" data-en="Up">زيادة</span></span>
              <span><i class="lg lg-down"></i> <span data-ar="نقصان" data-en="Down">نقصان</span></span>
              <span><i class="lg lg-flat"></i> <span data-ar="ثابت" data-en="Flat">ثابت</span></span>
            </div>
          </div>
          <div class="interval-strip">{strip}</div>
          <div class="table-wrap matrix-wrap">
            <table class="matrix">
              <thead><tr><th class="sticky">اللاعب</th>{matrix_head}</tr></thead>
              <tbody>
                {matrix_body}
                <tr class="totals-row"><td class="sticky" data-ar="إجمالي الزيادة" data-en="Total gain">إجمالي الزيادة</td>{total_cells}</tr>
                <tr class="totals-row"><td class="sticky" data-ar="عدد اللي زادوا" data-en="Players gained">عدد اللي زادوا</td>{awake_cells}</tr>
              </tbody>
            </table>
          </div>
        </section>"""
    else:
        matrix_section = """
        <section class="panel" id="matrixPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> <span data-ar="حركة الزيادة مع كل قراءة" data-en="Gain movement with every reading">حركة الزيادة مع كل قراءة</span></h2>
              <p class="panel-sub" data-ar="محتاج قراءتين على الأقل عشان يظهر الجدول" data-en="Needs at least two readings to appear">محتاج قراءتين على الأقل عشان يظهر الجدول</p>
            </div>
          </div>
          <div class="empty-state" data-ar="سيب المراقبة شغالة كل ساعة والجدول هيتملي تلقائيًا." data-en="Leave monitoring running and the table will fill automatically.">سيب المراقبة شغالة كل ساعة والجدول هيتملي تلقائيًا.</div>
        </section>"""

    # ---- History ----
    history_rows = []
    for h in (history or [])[-24:]:
        top = h.get("top_gainer")
        top_text = "—"
        if top:
            top_text = f"{top['character']} ({_signed(top['delta'])})"
        gain = h.get("gain")
        gain_text = f"+{int(gain)}" if gain else "0"
        history_rows.append(
            f"<tr><td>{_time_short(h['at_local'])}</td>"
            f"<td class='num {_delta_class(gain)}'>{gain_text}</td>"
            f"<td>{_e(top_text)}</td><td class='num'>{_e(h['member_count'])}</td></tr>"
        )
    history_html = "\n".join(history_rows) or (
        "<tr><td colspan='4' class='empty-state'>لا توجد قراءات لسه</td></tr>"
    )

    # ---- Main body ----
    if not has_data:
        body_main = f"""
        <section class="panel empty-panel">
          <div class="empty-icon">⏳</div>
          <h2>لسه مفيش قراءات النهارده ({_e(date_str)})</h2>
          <p data-ar="استنى المراقبة التلقائية كل ~31 دقيقة وهيظهر الجيلد هنا." data-en="Wait for the automatic monitoring every ~31 minutes and the guild will appear here.">استنى المراقبة التلقائية كل ~31 دقيقة وهيظهر الجيلد هنا.</p>
          <p class="muted"><span data-ar="آخر قراءة موجودة:" data-en="Latest saved reading:">آخر قراءة موجودة:</span> {_e(_time_short(report.get('last_local')))}</p>
        </section>"""
    else:
        body_main = f"""
        <div class="filters" role="group" aria-label="فلتر الفترة">
          <button type="button" class="filter-btn" data-period="1h" data-ar="آخر ساعة" data-en="Last hour">آخر ساعة</button>
          <button type="button" class="filter-btn" data-period="3h" data-ar="آخر 3 ساعات" data-en="Last 3 hours">آخر 3 ساعات</button>
          <button type="button" class="filter-btn" data-period="6h" data-ar="آخر 6 ساعات" data-en="Last 6 hours">آخر 6 ساعات</button>
          <button type="button" class="filter-btn" data-period="12h" data-ar="آخر 12 ساعة" data-en="Last 12 hours">آخر 12 ساعة</button>
          <button type="button" class="filter-btn" data-period="18h" data-ar="آخر 18 ساعة" data-en="Last 18 hours">آخر 18 ساعة</button>
          <button type="button" class="filter-btn active" data-period="1d" data-ar="النهارده" data-en="Today">النهارده</button>
          <button type="button" class="filter-btn" data-period="2d" data-ar="يومين" data-en="2 days">يومين</button>
          <button type="button" class="filter-btn" data-period="3d" data-ar="آخر 3 أيام" data-en="Last 3 days">آخر 3 أيام</button>
          <button type="button" class="filter-btn" data-period="4d" data-ar="آخر 4 أيام" data-en="Last 4 days">آخر 4 أيام</button>
          <button type="button" class="filter-btn" data-period="5d" data-ar="آخر 5 أيام" data-en="Last 5 days">آخر 5 أيام</button>
          <button type="button" class="filter-btn" data-period="6d" data-ar="آخر 6 أيام" data-en="Last 6 days">آخر 6 أيام</button>
          <button type="button" class="filter-btn" data-period="7d" data-ar="آخر أسبوع" data-en="Last week">آخر أسبوع</button>
          <button type="button" class="filter-btn" data-period="30d" data-ar="آخر شهر" data-en="Last month">آخر شهر</button>
          <span class="filter-note" id="periodNote">الفترة: من آخر ريسيت النهارده لحد دلوقتي</span>
        </div>
        <section class="cards">
          <div class="card card-gold">
            <div class="card-top"><span id="statTotalGainLabel" data-ar="إجمالي الزيادة النهارده" data-en="Total gain today">إجمالي الزيادة النهارده</span><span class="card-icon">👑</span></div>
            <div class="card-value" id="statTotalGain">+{_e(report.get('total_gain_today') or 0)}</div>
            <div class="card-sub muted" id="statTotalGainSub">مجموع زيادات اللاعبين من آخر ريسيت</div>
          </div>
          <div class="card card-warn">
            <div class="card-top"><span data-ar="إجمالي Elo الجيلد" data-en="Total guild Elo">إجمالي Elo الجيلد</span><span class="card-icon">⚠️</span></div>
            <div class="card-value" id="statTotalElo">{_e(report.get('total_elo'))}</div>
            <div class="card-sub warn-text" data-ar="مش العدد الحقيقي — مجموع اللاعبين الظاهرين في الصفحة بس" data-en="Not the real number — sum of players shown on the page only">مش العدد الحقيقي — مجموع اللاعبين الظاهرين في الصفحة بس</div>
          </div>
          <div class="card card-green">
            <div class="card-top"><span id="statAwakeLabel" data-ar="زادوا Elo النهارده" data-en="Gained Elo today">زادوا Elo النهارده</span><span class="card-icon">🔥</span></div>
            <div class="card-value green" id="statAwake">{len(gainers)}</div>
            <div class="card-sub muted" id="statAwakeSub">من <span id="statMembers">{_e(report.get('member_count'))}</span> عضو</div>
          </div>
          <div class="card card-amber">
            <div class="card-top"><span id="statSleepingLabel" data-ar="نايمين النهارده" data-en="Sleeping today">نايمين النهارده</span><span class="card-icon">🌙</span></div>
            <div class="card-value amber" id="statSleeping">{len(sleepers)}</div>
            <div class="card-sub muted" data-ar="مفيش Elo زيادة" data-en="No Elo gained">مفيش Elo زيادة</div>
          </div>
          <div class="card card-blue">
            <div class="card-top"><span data-ar="آخر تحديث" data-en="Last update">آخر تحديث</span><span class="card-icon">🕒</span></div>
            <div class="card-value small" id="statUpdated">{_e(_time_short(report.get('last_local')))}</div>
            <div class="card-sub muted" id="statSnapshots">{_e(report.get('snapshots_count'))} قراءة النهارده</div>
          </div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-green"></span> <span id="gainersTitle">اللي زادوا Elo النهارده</span></h2>
              <p class="panel-sub" id="gainersSub" data-ar="ترتيب من الأكثر زيادة عن آخر ريسيت" data-en="Ranked by most gain since the last reset">ترتيب من الأكثر زيادة عن آخر ريسيت</p>
            </div>
            <div class="lb-head-tools">
              <span class="badge badge-green" id="gainersBadge">{len(gainers)} لاعب زاد</span>
              <div class="sort-toggle" role="group" aria-label="ترتيب اللاعبين">
                <button type="button" class="sort-btn active" data-sort="desc" data-ar="الأعلى زيادة" data-en="Most gain">الأعلى زيادة</button>
                <button type="button" class="sort-btn" data-sort="asc" data-ar="الأقل زيادة" data-en="Least gain">الأقل زيادة</button>
              </div>
            </div>
          </div>
          <div class="table-wrap">
            <table class="leaderboard">
              <thead>
                <tr><th>#</th><th data-ar="اللاعب" data-en="Player">اللاعب</th><th data-ar="الزيادة عن آخر ريسيت" data-en="Gain since last reset">الزيادة عن آخر ريسيت</th><th data-ar="آخر زيادة" data-en="Last gain">آخر زيادة</th></tr>
              </thead>
              <tbody id="gainersBody">{"".join(rows_html)}</tbody>
            </table>
          </div>
        </section>

        <div class="two-col">
          <section class="panel">
            <div class="panel-head">
              <div>
                <h2><span class="dot dot-amber"></span> <span id="sleepersTitle">نايمين النهارده</span></h2>
                <p class="panel-sub" id="sleepersSub" data-ar="موجودين في الجيلد لكن مازادوش أي Elo من آخر ريسيت" data-en="In the guild but gained no Elo since the last reset">موجودين في الجيلد لكن مازادوش أي Elo من آخر ريسيت</p>
              </div>
              <span class="badge badge-amber" id="sleepersBadge">{len(sleepers)} نايم</span>
            </div>
            <div class="sleepers-list" id="sleepersList">{"".join(sleepers_html)}</div>
          </section>
          <section class="panel panel-info">
            <div class="panel-head">
              <div>
                <h2><span class="dot dot-blue"></span> <span data-ar="إزاي بنحسب؟" data-en="How do we calculate?">إزاي بنحسب؟</span></h2>
              </div>
            </div>
            <ul class="info-list">
              <li><b>الزيادة:</b> الفرق بين Elo اللاعب دلوقتي وآخر قراءة قبل بداية اليوم (آخر ريسيت).</li>
              <li><b>إجمالي الزيادة:</b> مجموع زيادات كل اللاعبين النهارده — مش إجمالي Elo الجيلد.</li>
              <li><b>نايم:</b> مازادش خالص من آخر ريسيت. والعضو الجديد بيتحسب من أول قراءة ظهر فيها: لو زاد Elo بعدها بيدخل في اللي زادوا، ولو ما زادش بيتحسب نايم — فالعدد دايمًا = اللي زادوا + النايمين.</li>
              <li><b>إجمالي Elo الجيلد</b> المعروض <b>مش العدد الحقيقي</b> — ده مجموع اللاعبين اللي ظاهرين في صفحة الجيلد بس، وبيتأثر باللاعبين اللي مش أونلاين أو مش في الجيلد.</li>
              <li>المراقبة بتاخد قراءة تلقائيًا <b>كل ~31 دقيقة</b>.</li>
              <li>فلاتر الفترة فوق (آخر ساعة و3 و6 و12 و18 ساعة، النهارده، وآخر 2 و3 و4 و5 و6 أيام وأسبوع وشهر) بتغيّر الكروت وقوائم اللي زادوا والنايمين للفترة المختارة — الزيادة محسوبة من آخر قراءة قبل بداية الفترة. وزرّي <b>الأعلى زيادة / الأقل زيادة</b> بيرتّبوا جدول اللاعبين. وجدول <b>زيادة كل لاعب كل يوم</b> بيوريك زيادة كل واحد في كل يوم لوحده.</li>
              <li>آخر قراءة محفوظة: <b>{_e(_time_short(report.get('last_local')))}</b></li>
            </ul>
          </section>
        </div>

        <section class="panel" id="dailyArchivePanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> <span data-ar="إجمالي اللي زاد كل يوم" data-en="Total gained each day">إجمالي اللي زاد كل يوم</span></h2>
              <p class="panel-sub" data-ar="مجموع زيادات اللاعبين في كل يوم من آخر ريسيت — من غير إجمالي Elo الجيلد" data-en="Sum of players' gains per day since the last reset — not total guild Elo">مجموع زيادات اللاعبين في كل يوم من آخر ريسيت — من غير إجمالي Elo الجيلد</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th data-ar="اليوم" data-en="Day">اليوم</th><th data-ar="إجمالي الزيادة" data-en="Total gain">إجمالي الزيادة</th><th data-ar="لاعبين زادوا" data-en="Players gained">لاعبين زادوا</th><th data-ar="نايمين" data-en="Sleeping">نايمين</th><th data-ar="أعلى لاعب" data-en="Top player">أعلى لاعب</th><th data-ar="قراءات" data-en="Readings">قراءات</th></tr></thead>
              <tbody>{archive_body}</tbody>
            </table>
          </div>
        </section>

        <section class="panel" id="playerDailyPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> <span data-ar="زيادة كل لاعب كل يوم" data-en="Each player's gain each day">زيادة كل لاعب كل يوم</span></h2>
              <p class="panel-sub" data-ar="كل خانة = زيادة اللاعب في اليوم ده عن آخر ريسيت (آخر قراءة قبل اليوم ده)" data-en="Each cell = the player's gain that day since the last reset (last reading before that day)">كل خانة = زيادة اللاعب في اليوم ده عن آخر ريسيت (آخر قراءة قبل اليوم ده)</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th data-ar="اللاعب" data-en="Player">اللاعب</th><th data-ar="Elo الحالي" data-en="Current Elo">Elo الحالي</th><th data-ar="إجمالي الأسبوع" data-en="Week total">إجمالي الأسبوع</th>{pd_head}</tr></thead>
              <tbody>{player_daily_body}</tbody>
            </table>
          </div>
        </section>

        {matrix_section}

        <section class="panel" id="historyPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-muted"></span> <span data-ar="آخر القراءات" data-en="Latest readings">آخر القراءات</span></h2>
              <p class="panel-sub" data-ar="آخر 24 قراءة مسجلة (كل ~31 دقيقة)" data-en="Last 24 recorded readings (every ~31 min)">آخر 24 قراءة مسجلة (كل ~31 دقيقة)</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th data-ar="الوقت" data-en="Time">الوقت</th><th data-ar="الزيادة في الفترة" data-en="Gain in interval">الزيادة في الفترة</th><th data-ar="أعلى زيادة" data-en="Top gain">أعلى زيادة</th><th data-ar="الأعضاء" data-en="Members">الأعضاء</th></tr></thead>
              <tbody>{history_html}</tbody>
            </table>
          </div>
        </section>"""

    refresh_tag = '<meta http-equiv="refresh" content="600">' if auto_refresh else ""
    report_json = _safe_json(report)
    favicon = logo if logo else ""

    template = _TEMPLATE
    replacements = {
        "__REFRESH__": refresh_tag,
        "__FAVICON__": favicon,
        "__LOGO_TAG__": logo_tag,
        "__GUILD__": _e(guild),
        "__DATE__": _e(date_str),
        "__BODY__": body_main,
        "__REPORT_JSON__": report_json,
    }
    for k, v in replacements.items():
        template = template.replace(k, v)
    return template


_TEMPLATE = """<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  __REFRESH__
  <title>ChampionZ Elo Tracker — __GUILD__</title>
  <meta name="description" content="متابعة زيادة الـ Elo اليومية لكل لاعب في جيلد ChampionZ على Electus Online كل ~31 دقيقة">
  <link rel="icon" href="__FAVICON__">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800;900&family=Cinzel:wght@700;900&family=Rajdhani:wght@500;600;700&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg: #050506;
      --bg-2: #0a0907;
      --panel: #0e0d0b;
      --panel-2: #14120e;
      --border: #2a2416;
      --border-soft: rgba(245, 197, 66, .14);
      --text: #f6f2e8;
      --muted: #a59d8b;
      --gold: #f5c542;
      --gold-2: #ffdd7a;
      --gold-dark: #a87912;
      --green: #3df58f;
      --red: #ff5d6c;
      --amber: #ffb84d;
      --blue: #6fd3ff;
      --shadow: 0 20px 60px rgba(0, 0, 0, .55);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      min-height: 100vh;
      color: var(--text);
      font-family: "Cairo", "Segoe UI", Tahoma, Arial, sans-serif;
      background:
        radial-gradient(900px 420px at 85% -5%, rgba(245, 197, 66, .16), transparent 60%),
        radial-gradient(800px 500px at 8% 10%, rgba(160, 110, 15, .12), transparent 55%),
        radial-gradient(700px 500px at 50% 110%, rgba(245, 197, 66, .08), transparent 60%),
        linear-gradient(180deg, #070706 0%, #050506 60%, #070605 100%);
      background-attachment: fixed;
    }
    body::before {
      content: "";
      position: fixed;
      inset: 0;
      pointer-events: none;
      background-image:
        linear-gradient(rgba(245, 197, 66, .028) 1px, transparent 1px),
        linear-gradient(90deg, rgba(245, 197, 66, .028) 1px, transparent 1px);
      background-size: 46px 46px;
      mask-image: radial-gradient(circle at 50% 20%, black, transparent 78%);
      -webkit-mask-image: radial-gradient(circle at 50% 20%, black, transparent 78%);
      z-index: 0;
    }
    .wrap { position: relative; z-index: 1; max-width: 1240px; margin: 0 auto; padding: 26px 18px 60px; }

    /* ---------- Header ---------- */
    .topbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      flex-wrap: wrap;
      padding: 18px 22px;
      border-radius: 22px;
      background: linear-gradient(135deg, rgba(22, 18, 11, .94), rgba(9, 8, 7, .96));
      border: 1px solid var(--border-soft);
      box-shadow: var(--shadow);
      position: relative;
      overflow: hidden;
    }
    .topbar::after {
      content: "";
      position: absolute;
      inset: 0 0 auto 0;
      height: 1px;
      background: linear-gradient(90deg, transparent, var(--gold), transparent);
      opacity: .75;
    }
    .brand { display: flex; align-items: center; gap: 16px; }
    .brand-logo {
      width: 92px;
      height: 92px;
      border-radius: 22px;
      object-fit: cover;
      border: 1px solid rgba(245, 197, 66, .55);
      box-shadow: 0 0 0 4px rgba(245, 197, 66, .07), 0 14px 40px rgba(245, 197, 66, .22);
      background: #000;
    }
    .brand-logo-fallback {
      display: grid; place-items: center; font-family: "Cinzel", serif; font-size: 42px; color: #000;
      background: linear-gradient(145deg, var(--gold-2), var(--gold-dark));
    }
    .brand-text h1 {
      margin: 0;
      font-family: "Cinzel", "Cairo", serif;
      font-size: clamp(22px, 3.2vw, 34px);
      letter-spacing: 1px;
      line-height: 1.05;
      background: linear-gradient(180deg, #fff6d8 0%, var(--gold-2) 45%, var(--gold) 70%, #a87912 100%);
      -webkit-background-clip: text;
      background-clip: text;
      color: transparent;
      filter: drop-shadow(0 3px 14px rgba(245, 197, 66, .18));
    }
    .brand-sub {
      margin-top: 5px;
      color: var(--muted);
      font-size: 12px;
      letter-spacing: 2.5px;
      font-family: "Rajdhani", sans-serif;
      text-transform: uppercase;
    }
    .brand-sub b { color: var(--gold-2); }
    .top-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
    .live-pill {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 9px 14px;
      border-radius: 999px;
      border: 1px solid rgba(61, 245, 143, .28);
      background: rgba(61, 245, 143, .07);
      color: #b8ffd8;
      font-size: 12px;
      font-weight: 700;
    }
    .live-dot {
      width: 8px; height: 8px; border-radius: 50%;
      background: var(--green);
      box-shadow: 0 0 0 0 rgba(61, 245, 143, .6);
      animation: pulse 1.8s infinite;
    }
    @keyframes pulse {
      0% { box-shadow: 0 0 0 0 rgba(61, 245, 143, .55); }
      70% { box-shadow: 0 0 0 9px rgba(61, 245, 143, 0); }
      100% { box-shadow: 0 0 0 0 rgba(61, 245, 143, 0); }
    }
    .btn-check {
      position: relative;
      display: inline-flex;
      align-items: center;
      gap: 10px;
      border: 0;
      cursor: pointer;
      padding: 13px 20px;
      border-radius: 14px;
      color: #1a1200;
      font-family: "Cairo", sans-serif;
      font-weight: 900;
      font-size: 14px;
      background: linear-gradient(135deg, #ffe7a1 0%, var(--gold) 45%, #c9921a 100%);
      box-shadow: 0 10px 28px rgba(245, 197, 66, .28), inset 0 1px 0 rgba(255,255,255,.55);
      transition: transform .18s ease, box-shadow .18s ease, filter .18s ease;
      overflow: hidden;
    }
    .btn-check::after {
      content: "";
      position: absolute;
      top: 0; left: -70%;
      width: 45%; height: 100%;
      background: linear-gradient(100deg, transparent, rgba(255,255,255,.65), transparent);
      transform: skewX(-20deg);
      animation: shine 3.8s infinite;
    }
    @keyframes shine {
      0%, 55% { left: -70%; }
      85%, 100% { left: 130%; }
    }
    .btn-check:hover { transform: translateY(-2px); box-shadow: 0 14px 34px rgba(245, 197, 66, .4); }
    .btn-check:active { transform: translateY(0) scale(.98); }
    .btn-check:disabled { cursor: progress; filter: saturate(.75); transform: none; }
    .btn-check .btn-icon { display: inline-flex; transition: transform .5s ease; }
    .btn-check.loading .btn-icon { animation: spin .9s linear infinite; }
    @keyframes spin { to { transform: rotate(360deg); } }
    .btn-ghost {
      background: transparent;
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 7px 12px;
      cursor: pointer;
      font-family: "Cairo", sans-serif;
      font-size: 12px;
    }
    .btn-ghost:hover { color: var(--text); border-color: var(--gold-dark); }
    .made-by {
      display: inline-block;
      margin-top: 8px;
      padding: 5px 14px;
      border-radius: 999px;
      border: 1px solid rgba(245, 197, 66, .22);
      background: rgba(245, 197, 66, .05);
      color: var(--gold-2);
      font-family: "Cinzel", "Cairo", serif;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 1.5px;
    }

    /* ---------- Cards ---------- */
    .cards {
      display: grid;
      grid-template-columns: repeat(5, minmax(0, 1fr));
      gap: 12px;
      margin: 20px 0;
    }
    .cards-mini { grid-template-columns: repeat(4, minmax(0, 1fr)); margin: 12px 0 18px; }
    .filters { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 18px 0 0; }
    .filter-btn {
      padding: 9px 18px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: rgba(0, 0, 0, .35);
      color: var(--muted);
      font-family: "Cairo", sans-serif;
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      transition: all .15s ease;
    }
    .filter-btn:hover { color: var(--text); border-color: var(--gold-dark); }
    .filter-btn.active {
      color: #1a1200;
      border-color: transparent;
      background: linear-gradient(135deg, var(--gold-2), #c9921a);
      box-shadow: 0 4px 14px rgba(245, 197, 66, .25);
    }
    .filter-note { color: var(--muted); font-size: 12px; margin-inline-start: 4px; }
    .lb-head-tools { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .sort-toggle { display: flex; gap: 6px; }
    .sort-btn {
      padding: 6px 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: rgba(0, 0, 0, .35);
      color: var(--muted);
      font-family: "Cairo", sans-serif;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
      transition: all .15s ease;
    }
    .sort-btn:hover { color: var(--text); border-color: var(--gold-dark); }
    .sort-btn.active {
      color: #1a1200;
      border-color: transparent;
      background: linear-gradient(135deg, var(--gold-2), #c9921a);
    }
    .lang-toggle { display: flex; gap: 6px; }
    .lang-btn {
      padding: 7px 14px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: rgba(0, 0, 0, .35);
      color: var(--muted);
      font-family: "Cairo", sans-serif;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
      transition: all .15s ease;
    }
    .lang-btn:hover { color: var(--text); border-color: var(--gold-dark); }
    .lang-btn.active {
      color: #1a1200;
      border-color: transparent;
      background: linear-gradient(135deg, var(--gold-2), #c9921a);
    }
    [dir="ltr"] th, [dir="ltr"] td { text-align: left; }
    [dir="ltr"] .num { text-align: right; }
    .card-warn::before { background: linear-gradient(90deg, transparent, var(--amber), transparent); }
    .warn-text { color: var(--amber); font-size: 11px; line-height: 1.6; }
    .card {
      position: relative;
      padding: 18px 18px 16px;
      border-radius: 18px;
      background: linear-gradient(155deg, rgba(24, 21, 15, .96), rgba(11, 10, 8, .98));
      border: 1px solid var(--border-soft);
      box-shadow: 0 16px 40px rgba(0,0,0,.32), inset 0 1px 0 rgba(255,255,255,.03);
      overflow: hidden;
    }
    .card::before {
      content: "";
      position: absolute; inset: auto 0 0 0; height: 2px;
      background: linear-gradient(90deg, transparent, var(--gold), transparent);
      opacity: .5;
    }
    .card-gold::before { background: linear-gradient(90deg, transparent, var(--gold), transparent); }
    .card-green::before { background: linear-gradient(90deg, transparent, var(--green), transparent); }
    .card-amber::before { background: linear-gradient(90deg, transparent, var(--amber), transparent); }
    .card-blue::before { background: linear-gradient(90deg, transparent, var(--blue), transparent); }
    .card-top { display: flex; justify-content: space-between; align-items: center; color: var(--muted); font-size: 13px; font-weight: 600; }
    .card-icon { font-size: 18px; opacity: .95; }
    .card-value {
      margin-top: 8px;
      font-family: "Rajdhani", "Cairo", sans-serif;
      font-size: clamp(28px, 3.5vw, 40px);
      font-weight: 700;
      line-height: 1;
      direction: ltr;
      text-align: right;
      color: #fff7dd;
      text-shadow: 0 0 28px rgba(245, 197, 66, .18);
    }
    .card-value.small { font-size: clamp(19px, 2.2vw, 24px); font-family: "Cairo", sans-serif; direction: rtl; }
    .card-value.green { color: var(--green); text-shadow: 0 0 26px rgba(61, 245, 143, .2); }
    .card-value.amber { color: var(--amber); text-shadow: 0 0 26px rgba(255, 184, 77, .2); }
    .card-sub { margin-top: 7px; font-size: 12px; font-weight: 700; }
    .card-sub.muted { color: var(--muted); font-weight: 500; }

    /* ---------- Panels ---------- */
    .panel {
      background: linear-gradient(160deg, rgba(18, 16, 12, .96), rgba(9, 8, 7, .98));
      border: 1px solid var(--border-soft);
      border-radius: 20px;
      padding: 20px;
      margin-bottom: 18px;
      box-shadow: 0 18px 50px rgba(0,0,0,.34), inset 0 1px 0 rgba(255,255,255,.025);
    }
    .panel-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }
    .panel h2 { margin: 0; font-size: 18px; font-weight: 800; color: #fff4d6; display: flex; align-items: center; gap: 8px; }
    .panel-sub { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
    .dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }
    .dot-green { background: var(--green); box-shadow: 0 0 12px rgba(61,245,143,.8); }
    .dot-amber { background: var(--amber); box-shadow: 0 0 12px rgba(255,184,77,.8); }
    .dot-red { background: var(--red); box-shadow: 0 0 12px rgba(255,93,108,.8); }
    .dot-gold { background: var(--gold); box-shadow: 0 0 12px rgba(245,197,66,.8); }
    .dot-blue { background: var(--blue); box-shadow: 0 0 12px rgba(111,211,255,.8); }
    .dot-muted { background: var(--muted); }
    .badge { padding: 6px 11px; border-radius: 999px; font-size: 11px; font-weight: 800; border: 1px solid transparent; }
    .badge-green { color: #a9ffd2; background: rgba(61,245,143,.08); border-color: rgba(61,245,143,.25); }
    .badge-amber { color: #ffe0a8; background: rgba(255,184,77,.08); border-color: rgba(255,184,77,.25); }
    .two-col { display: grid; grid-template-columns: 1.05fr .95fr; gap: 18px; align-items: stretch; }
    .two-col .panel { margin-bottom: 18px; }
    .panel-danger { border-color: rgba(255, 93, 108, .22); }
    .panel-info { border-color: rgba(111, 211, 255, .16); }

    /* ---------- Tables ---------- */
    .table-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; }
    th, td { padding: 11px 10px; border-bottom: 1px solid rgba(255,255,255,.05); text-align: right; white-space: nowrap; }
    th { color: var(--muted); font-size: 11px; font-weight: 700; letter-spacing: .3px; text-transform: uppercase; }
    tbody tr { transition: background .15s ease; }
    tbody tr:hover { background: rgba(245, 197, 66, .035); }
    .num { direction: ltr; text-align: left; font-family: "Rajdhani", "Cairo", sans-serif; font-size: 16px; font-variant-numeric: tabular-nums; }
    .muted { color: var(--muted); }
    .delta-up { color: var(--green); }
    .delta-down { color: var(--red); }
    .delta-flat { color: var(--muted); }
    .delta-none { color: #5d5748; }
    .delta-new { color: var(--blue); font-weight: 700; }

    /* Leaderboard */
    table.leaderboard th:first-child { width: 52px; text-align: center; }
    .rank-cell { text-align: center; }
    .medal {
      display: inline-grid; place-items: center;
      width: 30px; height: 30px; border-radius: 50%;
      font-family: "Rajdhani", sans-serif; font-weight: 700; font-size: 15px;
      color: var(--muted); background: rgba(255,255,255,.04); border: 1px solid rgba(255,255,255,.07);
    }
    .rank-1 .medal { color: #231600; background: linear-gradient(145deg, #fff0b8, var(--gold) 55%, #b07c10); border-color: #ffe9a6; box-shadow: 0 0 18px rgba(245,197,66,.4); }
    .rank-2 .medal { color: #141414; background: linear-gradient(145deg, #ffffff, #c9ced6 55%, #7c838d); border-color: #eef2f7; }
    .rank-3 .medal { color: #221006; background: linear-gradient(145deg, #ffc48d, #cf7a32 60%, #8a4a17); border-color: #ffd3a8; }
    .rank-1 .player-name { color: var(--gold-2); }
    .player-cell { display: flex; align-items: center; gap: 11px; }
    .avatar {
      width: 38px; height: 38px; flex: 0 0 38px;
      display: grid; place-items: center;
      border-radius: 12px;
      font-family: "Rajdhani", sans-serif; font-weight: 700; font-size: 15px;
      color: #241800;
      background: linear-gradient(145deg, #ffe9a8, var(--gold) 55%, #b17d12);
      box-shadow: inset 0 1px 0 rgba(255,255,255,.5), 0 6px 16px rgba(245,197,66,.15);
    }
    .avatar-dim {
      color: #c9c2b2;
      background: linear-gradient(145deg, #2a2822, #171611);
      border: 1px solid rgba(255,255,255,.08);
      box-shadow: none;
    }
    .player-name { font-weight: 800; font-size: 14px; color: #fff8e8; }
    .player-sub { margin-top: 3px; font-size: 11px; color: var(--muted); display: flex; align-items: center; gap: 6px; }
    .grant-pill {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 6px;
      font-size: 10px;
      color: #e8d8ad;
      background: rgba(245,197,66,.08);
      border: 1px solid rgba(245,197,66,.16);
      direction: ltr;
      font-family: "Rajdhani", sans-serif;
    }
    .elo-now { color: #f2e4bd; font-weight: 700; }
    .gain-cell { min-width: 130px; direction: ltr; text-align: left; }
    .gain-value { color: var(--green); font-family: "Rajdhani", sans-serif; font-weight: 700; font-size: 20px; line-height: 1; }
    .gain-bar { margin-top: 6px; height: 5px; border-radius: 99px; background: rgba(255,255,255,.06); overflow: hidden; }
    .gain-bar span { display: block; height: 100%; border-radius: 99px; background: linear-gradient(90deg, #1e9d5e, var(--green)); box-shadow: 0 0 12px rgba(61,245,143,.45); }
    .last-cell { color: var(--muted); font-size: 12px; }
    .big-delta { font-weight: 700; font-size: 20px; }

    /* Sleepers */
    .sleepers-list { display: grid; gap: 9px; max-height: 430px; overflow-y: auto; padding-inline-end: 4px; }
    .sleeper-card {
      display: flex; align-items: center; gap: 11px;
      padding: 10px 12px;
      background: rgba(255,255,255,.022);
      border: 1px solid rgba(255,255,255,.055);
      border-radius: 14px;
    }
    .sleeper-info { min-width: 0; flex: 1; }
    .sleeper-name { font-size: 13px; font-weight: 700; color: #eee7d6; display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
    .sleeper-last { margin-top: 3px; font-size: 11px; color: var(--muted); }
    .sleeper-elo { text-align: left; direction: ltr; font-family: "Rajdhani", sans-serif; line-height: 1; }
    .sleeper-elo span { display: block; font-size: 18px; font-weight: 700; color: #d6cfbe; }
    .sleeper-elo small { font-size: 9px; letter-spacing: 1.2px; color: var(--muted); }
    .info-list { margin: 0; padding: 0; list-style: none; display: grid; gap: 12px; }
    .info-list li { position: relative; padding-inline-start: 18px; color: #cfc7b6; font-size: 13px; line-height: 1.8; }
    .info-list li::before { content: "◆"; position: absolute; inset-inline-start: 0; top: 0; color: var(--gold); font-size: 9px; }
    .info-list b { color: var(--gold-2); }

    /* Matrix */
    .legend { display: flex; gap: 12px; color: var(--muted); font-size: 11px; align-items: center; }
    .legend span { display: inline-flex; align-items: center; gap: 5px; }
    .lg { width: 9px; height: 9px; border-radius: 3px; display: inline-block; }
    .lg-up { background: rgba(61,245,143,.55); }
    .lg-down { background: rgba(255,93,108,.55); }
    .lg-flat { background: rgba(255,255,255,.12); }
    .interval-strip { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 12px; margin-bottom: 6px; }
    .interval-chip {
      flex: 0 0 auto;
      display: grid;
      grid-template-columns: auto auto;
      gap: 2px 8px;
      padding: 8px 12px;
      border-radius: 12px;
      background: rgba(255,255,255,.025);
      border: 1px solid rgba(255,255,255,.06);
      direction: ltr;
      font-family: "Rajdhani", sans-serif;
    }
    .interval-chip.chip-up { border-color: rgba(61,245,143,.22); background: rgba(61,245,143,.045); }
    .chip-time { color: var(--muted); font-size: 12px; }
    .chip-delta { color: var(--text); font-weight: 700; font-size: 14px; text-align: right; }
    .chip-sub { grid-column: 1 / -1; color: var(--muted); font-size: 10px; direction: rtl; font-family: "Cairo", sans-serif; }
    .matrix-wrap { max-height: 66vh; overflow: auto; border: 1px solid rgba(255,255,255,.05); border-radius: 14px; }
    table.matrix { width: auto; min-width: 100%; border-collapse: separate; border-spacing: 0; }
    table.matrix th, table.matrix td { min-width: 74px; text-align: center; }
    table.matrix .sticky {
      position: sticky; right: 0; z-index: 3;
      min-width: 158px; text-align: right;
      background: #0d0c0a;
      border-inline-end: 1px solid rgba(255,255,255,.06);
    }
    table.matrix thead th { position: sticky; top: 0; z-index: 4; background: #0d0c0a; }
    table.matrix thead th.sticky { z-index: 5; }
    .matrix-name { font-size: 13px; font-weight: 700; color: #f1ead9; direction: rtl; }
    .matrix-elo { margin-top: 2px; font-family: "Rajdhani", sans-serif; font-size: 12px; color: var(--muted); direction: ltr; text-align: right; }
    td.heat { font-weight: 700; }
    td.heat.delta-up { background: rgba(61,245,143,.075); }
    td.heat.delta-down { background: rgba(255,93,108,.075); }
    td.heat.delta-flat { color: #5e584a; }
    table.matrix .totals-row td { background: rgba(245,197,66,.045); font-weight: 700; border-top: 1px solid rgba(245,197,66,.14); }
    table.matrix .totals-row td.sticky { background: #15120b; color: var(--gold-2); font-family: "Cairo", sans-serif; font-size: 12px; }

    /* Empty / misc */
    .empty-state { text-align: center; color: var(--muted); padding: 26px 12px; font-size: 13px; }
    .empty-panel { text-align: center; padding: 40px 20px; }
    .empty-icon { font-size: 40px; margin-bottom: 8px; }
    code { background: #0b0a08; border: 1px solid var(--border); border-radius: 6px; padding: 2px 6px; color: var(--gold); }
    .toast {
      position: fixed; inset-inline: 0; bottom: 24px; margin: auto; width: fit-content; max-width: 92vw;
      padding: 12px 18px; border-radius: 14px; z-index: 99;
      background: #17130b; border: 1px solid rgba(245,197,66,.35);
      color: #ffedbd; font-size: 13px; font-weight: 700;
      box-shadow: 0 18px 50px rgba(0,0,0,.6);
      opacity: 0; transform: translateY(12px); transition: opacity .25s ease, transform .25s ease;
      pointer-events: none;
    }
    .toast.show { opacity: 1; transform: translateY(0); }
    .toast.error { border-color: rgba(255,93,108,.45); color: #ffc4ca; }
    .toast.success { border-color: rgba(61,245,143,.4); color: #bfffd9; }

    footer { text-align: center; color: #7f7868; font-size: 12px; margin-top: 26px; line-height: 1.9; }
    footer b { color: var(--gold); }

    @media (max-width: 900px) {
      .cards { grid-template-columns: repeat(3, minmax(0, 1fr)); }
      .two-col { grid-template-columns: 1fr; }
      .cards-mini { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 560px) {
      .wrap { padding: 14px 10px 40px; }
      .topbar { padding: 14px; border-radius: 18px; }
      .brand-logo { width: 70px; height: 70px; border-radius: 18px; }
      .top-actions { width: 100%; }
      .btn-check { flex: 1; justify-content: center; }
      .panel { padding: 14px; border-radius: 16px; }
      .cards { grid-template-columns: 1fr 1fr; gap: 10px; }
      .card { padding: 14px; }
      .card-value { font-size: 26px; }
      .avatar { width: 32px; height: 32px; flex-basis: 32px; font-size: 13px; }
      th, td { padding: 9px 7px; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header class="topbar">
      <div class="brand">
        __LOGO_TAG__
        <div class="brand-text">
          <h1>CHAMPIONZ</h1>
          <div class="brand-sub"><b>ELO TRACKER</b> • GUILD MONITOR • __DATE__</div>
        </div>
      </div>
      <div class="top-actions">
        <span class="live-pill"><span class="live-dot"></span> <span id="pillText" data-ar="LIVE • تحديث كل ~31 دقيقة" data-en="LIVE • updates every ~31 min">LIVE • تحديث كل ~31 دقيقة</span></span>
        <button class="btn-check" id="refreshNowBtn" type="button" title="يجيب أحدث Elo من Electus دلوقتي من غير انتظار">
          <span class="btn-icon">🔄</span>
          <span class="btn-label" id="refreshNowLabel" data-ar="حدث دلوقتي" data-en="Update now">حدث دلوقتي</span>
        </button>
        <div class="lang-toggle" role="group" aria-label="Language / اللغة">
          <button type="button" class="lang-btn active" data-lang="ar">عربي</button>
          <button type="button" class="lang-btn" data-lang="en">EN</button>
        </div>
      </div>
    </header>

    __BODY__

    <footer id="siteFooter">
      <b>CHAMPIONZ ELO TRACKER</b> — بيانات جيلد ChampionZ من Electus Online<br>
      المراقبة التلقائية كل ~31 دقيقة • كل أرقام الزيادة = زيادة كل لاعب عن آخر ريسيت • إجمالي Elo الجيلد المعروض <b>مش العدد الحقيقي</b>
      <div class="made-by">Made by Reaper</div>
    </footer>
  </div>

  <div class="toast" id="toast"></div>
  <script id="report-data" type="application/json">__REPORT_JSON__</script>
  <script>
  (function () {
    "use strict";
    var report = {};
    try { report = JSON.parse(document.getElementById("report-data").textContent); } catch (e) { report = {}; }
    var toastEl = document.getElementById("toast");
    var toastTimer = null;

    function toast(msg, kind) {
      if (!toastEl) return;
      toastEl.textContent = msg;
      toastEl.className = "toast show " + (kind || "");
      clearTimeout(toastTimer);
      toastTimer = setTimeout(function () { toastEl.className = "toast " + (kind || ""); }, 4200);
    }

    function esc(s) {
      return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
      });
    }

    function signed(n) {
      if (n == null || isNaN(n)) return "—";
      n = Number(n);
      return n > 0 ? "+" + n : String(n);
    }

    var LABELS = {
      ar: {
        "1h": { total: "إجمالي الزيادة آخر ساعة", awake: "زادوا Elo آخر ساعة", sleeping: "نايمين آخر ساعة", gainers: "اللي زادوا Elo آخر ساعة", sleepers: "نايمين آخر ساعة" },
        "3h": { total: "إجمالي الزيادة آخر 3 ساعات", awake: "زادوا Elo آخر 3 ساعات", sleeping: "نايمين آخر 3 ساعات", gainers: "اللي زادوا Elo آخر 3 ساعات", sleepers: "نايمين آخر 3 ساعات" },
        "6h": { total: "إجمالي الزيادة آخر 6 ساعات", awake: "زادوا Elo آخر 6 ساعات", sleeping: "نايمين آخر 6 ساعات", gainers: "اللي زادوا Elo آخر 6 ساعات", sleepers: "نايمين آخر 6 ساعات" },
        "12h": { total: "إجمالي الزيادة آخر 12 ساعة", awake: "زادوا Elo آخر 12 ساعة", sleeping: "نايمين آخر 12 ساعة", gainers: "اللي زادوا Elo آخر 12 ساعة", sleepers: "نايمين آخر 12 ساعة" },
        "18h": { total: "إجمالي الزيادة آخر 18 ساعة", awake: "زادوا Elo آخر 18 ساعة", sleeping: "نايمين آخر 18 ساعة", gainers: "اللي زادوا Elo آخر 18 ساعة", sleepers: "نايمين آخر 18 ساعة" },
        "1d": { total: "إجمالي الزيادة النهارده", awake: "زادوا Elo النهارده", sleeping: "نايمين النهارده", gainers: "اللي زادوا Elo النهارده", sleepers: "نايمين النهارده" },
        "2d": { total: "إجمالي الزيادة آخر يومين", awake: "زادوا Elo آخر يومين", sleeping: "نايمين آخر يومين", gainers: "اللي زادوا Elo آخر يومين", sleepers: "نايمين آخر يومين" },
        "3d": { total: "إجمالي الزيادة آخر 3 أيام", awake: "زادوا Elo آخر 3 أيام", sleeping: "نايمين آخر 3 أيام", gainers: "اللي زادوا Elo آخر 3 أيام", sleepers: "نايمين آخر 3 أيام" },
        "4d": { total: "إجمالي الزيادة آخر 4 أيام", awake: "زادوا Elo آخر 4 أيام", sleeping: "نايمين آخر 4 أيام", gainers: "اللي زادوا Elo آخر 4 أيام", sleepers: "نايمين آخر 4 أيام" },
        "5d": { total: "إجمالي الزيادة آخر 5 أيام", awake: "زادوا Elo آخر 5 أيام", sleeping: "نايمين آخر 5 أيام", gainers: "اللي زادوا Elo آخر 5 أيام", sleepers: "نايمين آخر 5 أيام" },
        "6d": { total: "إجمالي الزيادة آخر 6 أيام", awake: "زادوا Elo آخر 6 أيام", sleeping: "نايمين آخر 6 أيام", gainers: "اللي زادوا Elo آخر 6 أيام", sleepers: "نايمين آخر 6 أيام" },
        "7d": { total: "إجمالي الزيادة آخر أسبوع", awake: "زادوا Elo آخر أسبوع", sleeping: "نايمين آخر أسبوع", gainers: "اللي زادوا Elo آخر أسبوع", sleepers: "نايمين آخر أسبوع" },
        "30d": { total: "إجمالي الزيادة آخر شهر", awake: "زادوا Elo آخر شهر", sleeping: "نايمين آخر شهر", gainers: "اللي زادوا Elo آخر شهر", sleepers: "نايمين آخر شهر" }
      },
      en: {
        "1h": { total: "Total gain in the last hour", awake: "Gained Elo in the last hour", sleeping: "Sleeping in the last hour", gainers: "Gained Elo in the last hour", sleepers: "Sleeping in the last hour" },
        "3h": { total: "Total gain in the last 3 hours", awake: "Gained Elo in the last 3 hours", sleeping: "Sleeping in the last 3 hours", gainers: "Gained Elo in the last 3 hours", sleepers: "Sleeping in the last 3 hours" },
        "6h": { total: "Total gain in the last 6 hours", awake: "Gained Elo in the last 6 hours", sleeping: "Sleeping in the last 6 hours", gainers: "Gained Elo in the last 6 hours", sleepers: "Sleeping in the last 6 hours" },
        "12h": { total: "Total gain in the last 12 hours", awake: "Gained Elo in the last 12 hours", sleeping: "Sleeping in the last 12 hours", gainers: "Gained Elo in the last 12 hours", sleepers: "Sleeping in the last 12 hours" },
        "18h": { total: "Total gain in the last 18 hours", awake: "Gained Elo in the last 18 hours", sleeping: "Sleeping in the last 18 hours", gainers: "Gained Elo in the last 18 hours", sleepers: "Sleeping in the last 18 hours" },
        "1d": { total: "Total gain today", awake: "Gained Elo today", sleeping: "Sleeping today", gainers: "Gained Elo today", sleepers: "Sleeping today" },
        "2d": { total: "Total gain in the last 2 days", awake: "Gained Elo in the last 2 days", sleeping: "Sleeping in the last 2 days", gainers: "Gained Elo in the last 2 days", sleepers: "Sleeping in the last 2 days" },
        "3d": { total: "Total gain in the last 3 days", awake: "Gained Elo in the last 3 days", sleeping: "Sleeping in the last 3 days", gainers: "Gained Elo in the last 3 days", sleepers: "Sleeping in the last 3 days" },
        "4d": { total: "Total gain in the last 4 days", awake: "Gained Elo in the last 4 days", sleeping: "Sleeping in the last 4 days", gainers: "Gained Elo in the last 4 days", sleepers: "Sleeping in the last 4 days" },
        "5d": { total: "Total gain in the last 5 days", awake: "Gained Elo in the last 5 days", sleeping: "Sleeping in the last 5 days", gainers: "Gained Elo in the last 5 days", sleepers: "Sleeping in the last 5 days" },
        "6d": { total: "Total gain in the last 6 days", awake: "Gained Elo in the last 6 days", sleeping: "Sleeping in the last 6 days", gainers: "Gained Elo in the last 6 days", sleepers: "Sleeping in the last 6 days" },
        "7d": { total: "Total gain last week", awake: "Gained Elo last week", sleeping: "Sleeping last week", gainers: "Gained Elo last week", sleepers: "Sleeping last week" },
        "30d": { total: "Total gain last month", awake: "Gained Elo last month", sleeping: "Sleeping last month", gainers: "Gained Elo last month", sleepers: "Sleeping last month" }
      }
    };

    var currentPeriod = "1d";
    var currentSort = "desc";
    var currentLang = "ar";
    try { currentLang = localStorage.getItem("cz_lang") || "ar"; } catch (e) {}
    if (currentLang !== "en" && currentLang !== "ar") currentLang = "ar";

    var footerEl = document.getElementById("siteFooter");
    var arFooterHtml = footerEl ? footerEl.innerHTML : "";
    var infoItems = Array.prototype.slice.call(document.querySelectorAll(".info-list li"));
    var arInfoHtmls = infoItems.map(function (li) { return li.innerHTML; });
    var lastReadingText = "";
    if (infoItems.length) {
      var __parts = infoItems[infoItems.length - 1].textContent.split("محفوظة:");
      lastReadingText = __parts.length > 1 ? __parts.slice(1).join(":").trim() : "";
    }
    var EN_FOOTER = "<b>CHAMPIONZ ELO TRACKER</b> — ChampionZ guild data from Electus Online<br>Automatic monitoring every ~31 minutes • All gain numbers = each player's gain since the last reset • Displayed total guild Elo is <b>not the real number</b><br><div class='made-by'>Made by Reaper</div>";
    var EN_INFO = [
      "<b>Gain:</b> the difference between a player's Elo now and the last reading before the period started (last reset).",
      "<b>Total gain:</b> the sum of all players' gains in the period — not total guild Elo.",
      "<b>Sleeping:</b> gained nothing since the last reset. New members count from their first recorded reading: if they gained after that they join the gainers, otherwise they count as sleeping — so the count always equals gainers + sleepers.",
      "<b>Total guild Elo</b> shown is <b>not the real number</b> — it sums only the players visible on the guild page and is affected by players who are offline or not in the guild.",
      "Monitoring takes a reading automatically <b>every ~31 minutes</b>.",
      "<b>Period filters</b> above (last hour and 3/6/12/18 hours, today, and last 2/3/4/5/6 days, week and month) switch the cards and gainer/sleeper lists to the chosen period — gains are measured from the last reading before the period started. The <b>Most gain / Least gain</b> buttons sort the player table. The <b>each player's gain each day</b> table shows every player's gain per day individually.",
      "Latest saved reading: <b>" + lastReadingText + "</b>"
    ];

    function applyLang(lang) {
      currentLang = lang === "en" ? "en" : "ar";
      try { localStorage.setItem("cz_lang", currentLang); } catch (e) {}
      document.documentElement.setAttribute("lang", currentLang);
      document.documentElement.setAttribute("dir", currentLang === "en" ? "ltr" : "rtl");
      document.querySelectorAll("[data-en]").forEach(function (el) {
        var v = currentLang === "en" ? el.getAttribute("data-en") : el.getAttribute("data-ar");
        if (v != null) el.textContent = v;
      });
      infoItems.forEach(function (li, i) {
        li.innerHTML = currentLang === "en" ? (EN_INFO[i] || li.innerHTML) : arInfoHtmls[i];
      });
      if (footerEl) footerEl.innerHTML = currentLang === "en" ? EN_FOOTER : arFooterHtml;
      var awakeSub = document.getElementById("statAwakeSub");
      var membersEl = document.getElementById("statMembers");
      var memberCount = membersEl ? membersEl.textContent : "0";
      if (awakeSub) {
        awakeSub.innerHTML = currentLang === "en"
          ? 'of <span id="statMembers">' + memberCount + "</span> members"
          : 'من <span id="statMembers">' + memberCount + "</span> عضو";
      }
      document.querySelectorAll(".lang-btn").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-lang") === currentLang);
      });
      var refreshBtnTitle = document.getElementById("refreshNowBtn");
      if (refreshBtnTitle) {
        refreshBtnTitle.title = currentLang === "en"
          ? "Fetch the latest Elo from Electus right now"
          : "يجيب أحدث Elo من Electus دلوقتي من غير انتظار";
      }
      renderPeriod(currentPeriod);
    }

    document.querySelectorAll(".lang-btn").forEach(function (b) {
      b.addEventListener("click", function () { applyLang(b.getAttribute("data-lang")); });
    });

    applyLang(currentLang);

    function initials(name) {
      var clean = String(name || "").replace(/[^a-zA-Z0-9]/g, "");
      return (clean.slice(0, 2) || "?").toUpperCase();
    }

    function lastGainText(r) {
      if (!r.last_gain_at) return "—";
      var t = String(r.last_gain_at).replace("T", " ").slice(0, 16);
      if (r.last_gain_hours_ago != null) t += currentLang === "en" ? " (" + r.last_gain_hours_ago + " h ago)" : " (منذ " + r.last_gain_hours_ago + " س)";
      return t;
    }

    function renderPeriod(key) {
      var periods = report.periods || {};
      var p = periods[key];
      if (!p) return;
      currentPeriod = key;
      var L = currentLang === "en";
      var labels = (LABELS[currentLang] || LABELS.ar)[key] || (LABELS[currentLang] || LABELS.ar)["1d"];
      var gainers = p.gainers || [];
      var sleepers = p.sleepers || [];
      var maxDelta = 0;
      gainers.forEach(function (r) { if ((r.delta || 0) > maxDelta) maxDelta = r.delta || 0; });

      function setText(id, value) {
        var el = document.getElementById(id);
        if (el) el.textContent = value;
      }
      setText("statTotalGainLabel", labels.total);
      setText("statTotalGainSub", L ? "Sum of all players' gains in this period" : "مجموع زيادات اللاعبين في الفترة");
      setText("statTotalGain", "+" + (p.total_gain || 0));
      setText("statAwakeLabel", labels.awake);
      setText("statAwake", String(gainers.length));
      setText("statSleepingLabel", labels.sleeping);
      setText("statSleeping", String(sleepers.length));
      var elMembers = document.getElementById("statMembers");
      if (elMembers) elMembers.textContent = String(p.member_count || 0);
      setText("statSnapshots", (p.snapshots_count || 0) + (L ? " readings in this period" : " قراءة في الفترة"));
      setText("periodNote", L ? "Period: " + (p.from_date || "") + " to " + (p.to_date || "") : "الفترة: من " + (p.from_date || "") + " إلى " + (p.to_date || ""));

      var asc = currentSort === "asc";
      var displayRows;
      if (asc) {
        displayRows = (p.rows || []).filter(function (r) { return r.status !== "left"; }).map(function (r) {
          return {
            character: r.character, level: r.level, grant_name: r.grant_name,
            delta: r.delta == null ? 0 : Number(r.delta),
            last_gain_at: r.last_gain_at, last_gain_hours_ago: r.last_gain_hours_ago
          };
        }).sort(function (a, b) { return (a.delta - b.delta) || a.character.toLowerCase().localeCompare(b.character.toLowerCase()); });
      } else {
        displayRows = gainers;
      }
      var maxAbs = 0;
      displayRows.forEach(function (r) { var a = Math.abs(r.delta || 0); if (a > maxAbs) maxAbs = a; });

      var body = document.getElementById("gainersBody");
      if (body) {
        if (displayRows.length) {
          body.innerHTML = displayRows.map(function (r, i) {
            var rankCls = (!asc && i < 3) ? " rank-" + (i + 1) : "";
            var pct = maxAbs > 0 ? Math.round((Math.abs(r.delta || 0) / maxAbs) * 100) : 0;
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : '<span class="muted">—</span>';
            var gainHtml;
            if ((r.delta || 0) > 0) gainHtml = '<div class="gain-value">+' + esc(r.delta) + "</div>";
            else if ((r.delta || 0) < 0) gainHtml = '<div class="gain-value delta-down">' + esc(r.delta) + "</div>";
            else gainHtml = '<div class="gain-value delta-flat">0</div>';
            return '<tr class="lb-row' + rankCls + '"><td class="rank-cell"><span class="medal">' + (i + 1) + '</span></td>' +
              '<td><div class="player-cell"><div class="avatar">' + esc(initials(r.character)) + '</div><div class="player-meta"><div class="player-name">' + esc(r.character) + '</div><div class="player-sub">Lv. ' + esc(r.level || "—") + " " + grant + "</div></div></div></td>" +
              '<td class="gain-cell">' + gainHtml + '<div class="gain-bar"><span style="width:' + pct + '%"></span></div></td>' +
              '<td class="last-cell">' + esc(lastGainText(r)) + "</td></tr>";
          }).join("");
        } else {
          body.innerHTML = '<tr><td colspan="4" class="empty-state">' + (L ? "Nobody gained Elo in this period yet" : "لسه محدش زاد Elo في الفترة دي") + "</td></tr>";
        }
      }
      setText("gainersTitle", labels.gainers);
      setText("gainersBadge", asc
        ? displayRows.length + (L ? " members — lowest to highest" : " عضو — من الأقل للأعلى")
        : gainers.length + (L ? " players gained" : " لاعب زاد"));
      setText("gainersSub", asc
        ? (L ? "Ranked by least gain — sleepers and new members first" : "ترتيب من الأقل زيادة — النايمين والجدد في الأول")
        : (L ? "Ranked by most gain since the last reset" : "ترتيب من الأكثر زيادة عن آخر ريسيت"));

      var list = document.getElementById("sleepersList");
      if (list) {
        if (sleepers.length) {
          list.innerHTML = sleepers.map(function (r) {
            var last = r.last_gain_at ? lastGainText(r) : (L ? "No recorded gain" : "مفيش زيادة مسجلة");
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : "";
            return '<div class="sleeper-card"><div class="avatar avatar-dim">' + esc(initials(r.character)) + '</div><div class="sleeper-info"><div class="sleeper-name">' + esc(r.character) + " " + grant + '</div><div class="sleeper-last">' + esc((L ? "Last gain: " : "آخر زيادة: ") + last) + '</div></div><div class="sleeper-elo"><span class="delta-flat">0</span><small>زيادة</small></div></div>';
          }).join("");
        } else {
          list.innerHTML = '<div class="empty-state">' + (L ? "Nobody is sleeping in this period — the whole guild is active 🔥" : "مفيش حد نايم في الفترة دي — الجيلد كله شغال 🔥") + "</div>";
        }
      }
      setText("sleepersTitle", labels.sleepers);
      setText("sleepersBadge", sleepers.length + (L ? " sleeping" : " نايم"));

      document.querySelectorAll(".filter-btn").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-period") === key);
      });
    }

    document.querySelectorAll(".filter-btn").forEach(function (b) {
      b.addEventListener("click", function () { renderPeriod(b.getAttribute("data-period")); });
    });

    document.querySelectorAll(".sort-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        currentSort = b.getAttribute("data-sort");
        document.querySelectorAll(".sort-btn").forEach(function (x) {
          x.classList.toggle("active", x === b);
        });
        renderPeriod(currentPeriod);
      });
    });

    /* ---------- Update-now button: instant live fetch of ChampionZ ---------- */
    function parseMembersLive(htmlText) {
      var doc = new DOMParser().parseFromString(htmlText, "text/html");
      var boxes = doc.querySelectorAll('div[class*="box-bg-"][class*="mb-2"]');
      var members = [];
      boxes.forEach(function (box) {
        var link = box.querySelector('a[href*="/character/"]');
        if (!link) return;
        var cols2 = Array.prototype.slice.call(box.querySelectorAll(".col-2")).map(function (el) { return el.textContent.trim(); });
        var cols3 = Array.prototype.slice.call(box.querySelectorAll(".col-3"));
        if (cols2.length < 3) return;
        var name = link.textContent.trim();
        if (!name) return;
        members.push({
          character: name,
          level: parseInt(cols2[0], 10) || null,
          item_points: parseInt(cols2[1], 10) || null,
          elo: parseInt(cols2[2], 10) || 0,
          grant_name: cols3.length > 1 ? cols3[1].textContent.trim() : ""
        });
      });
      return members;
    }

    function fetchTextLive(url, timeoutMs) {
      return new Promise(function (resolve, reject) {
        var ctrl = new AbortController();
        var timer = setTimeout(function () { ctrl.abort(); }, timeoutMs || 9000);
        fetch(url, { cache: "no-store", signal: ctrl.signal, headers: { "Accept": "text/html,application/json,*/*" } })
          .then(function (res) {
            clearTimeout(timer);
            if (!res.ok) throw new Error("HTTP " + res.status);
            return res.text();
          })
          .then(resolve)
          .catch(function (err) { clearTimeout(timer); reject(err); });
      });
    }

    function fetchChampionZLive() {
      var slug = encodeURIComponent(report.guild || "ChampionZ");
      var directUrl = "https://electus.online/en/guild/" + slug;
      var translateUrl = "https://electus-online.translate.goog/en/guild/" + slug + "?_x_tr_sl=auto&_x_tr_tl=en&_x_tr_hl=en";
      var encoded = encodeURIComponent(directUrl);
      var encodedT = encodeURIComponent(translateUrl);
      function microlink(target) {
        return "https://api.microlink.io/?url=" + encodeURIComponent(target)
          + "&meta=false&data.html.selector=" + encodeURIComponent("body");
      }
      var candidates = [
        { url: directUrl, via: "direct" },
        { url: microlink(translateUrl), extract: "microlink", via: "translate-proxy" },
        { url: "https://api.allorigins.win/raw?url=" + encodedT, via: "translate-proxy", retry: true },
        { url: "https://api.codetabs.com/v1/proxy?quest=" + encodedT, via: "translate-proxy" },
        { url: "https://test.cors.workers.dev/?" + translateUrl, via: "translate-proxy" },
        { url: "https://api.allorigins.win/get?url=" + encodedT, extract: "allorigins", via: "translate-proxy" },
        { url: microlink(directUrl), extract: "microlink", via: "microlink" },
        { url: "https://cors.eu.org/" + translateUrl, via: "translate-proxy" },
        { url: "https://api.allorigins.win/raw?url=" + encoded, via: "allorigins", retry: true },
        { url: "https://api.allorigins.win/get?url=" + encoded, extract: "allorigins", via: "allorigins" },
        { url: "https://api.codetabs.com/v1/proxy?quest=" + encoded, via: "codetabs" }
      ];
      var i = 0;
      var deadline = Date.now() + 45000;
      function next() {
        if (i >= candidates.length || Date.now() > deadline) return Promise.resolve(null);
        var c = candidates[i++];
        return attempt(c, c.retry ? 2 : 1);
      }
      function attempt(c, left) {
        var timeout = Math.min(c.extract === "microlink" ? 11000 : 7000, Math.max(1500, deadline - Date.now()));
        return fetchTextLive(c.url, timeout).then(function (text) {
          if (c.extract === "microlink") {
            try {
              var data = (JSON.parse(text).data || {});
              var html = data.html;
              if (Array.isArray(html)) html = html.map(function (x) { return x && x.html ? x.html : ""; }).join("");
              text = typeof html === "string" ? html : "";
            } catch (e) { text = ""; }
          } else if (c.extract === "allorigins") {
            try { text = JSON.parse(text).contents || ""; } catch (e) { text = ""; }
          }
          var members = /eth-guild-members|box-bg-/.test(text) ? parseMembersLive(text) : [];
          if (members.length) return { members: members, via: c.via };
          if (left > 1) return attempt(c, left - 1);
          return next();
        }).catch(function () {
          if (left > 1 && Date.now() < deadline) {
            return new Promise(function (res) { setTimeout(res, 700); }).then(function () { return attempt(c, left - 1); });
          }
          return next();
        });
      }
      return next();
    }

    function applyLiveNow(members) {
      var L = currentLang === "en";
      var base = {};
      (report.rows || []).forEach(function (r) {
        if (r.prev_elo != null) base[r.character] = Number(r.prev_elo);
        else if (r.elo != null) base[r.character] = Number(r.elo);
      });
      var rows = members.map(function (m) {
        var start = base.hasOwnProperty(m.character) ? base[m.character] : m.elo;
        return { character: m.character, elo: m.elo, level: m.level, grant_name: m.grant_name || "", delta: m.elo - start };
      });
      var gainers = rows.filter(function (r) { return r.delta > 0; }).sort(function (a, b) { return b.delta - a.delta; });
      var sleepers = rows.filter(function (r) { return r.delta <= 0; }).sort(function (a, b) { return b.elo - a.elo; });
      var totalGain = gainers.reduce(function (s, r) { return s + r.delta; }, 0);
      var totalElo = rows.reduce(function (s, r) { return s + r.elo; }, 0);
      var labels = (LABELS[currentLang] || LABELS.ar)["1d"];

      function setText(id, value) {
        var el = document.getElementById(id);
        if (el) el.textContent = value;
      }
      currentPeriod = "1d";
      document.querySelectorAll(".filter-btn").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-period") === "1d");
      });
      setText("statTotalGainLabel", labels.total);
      setText("statTotalGainSub", L ? "Live now — sum of gains since the last reset" : "مباشر دلوقتي — مجموع الزيادات من آخر ريسيت");
      setText("statTotalGain", "+" + totalGain);
      var elTotalElo = document.getElementById("statTotalElo");
      if (elTotalElo) elTotalElo.textContent = String(totalElo);
      setText("statAwakeLabel", labels.awake);
      setText("statAwake", String(gainers.length));
      setText("statSleepingLabel", labels.sleeping);
      setText("statSleeping", String(sleepers.length));
      var elMembers = document.getElementById("statMembers");
      if (elMembers) elMembers.textContent = String(rows.length);
      var nowT = new Date().toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
      setText("statUpdated", nowT + (L ? " (live)" : " (مباشر)"));
      setText("periodNote", L ? "Live now — fetched straight from Electus" : "مباشر دلوقتي — اتجاب من Electus على طول");

      var asc = currentSort === "asc";
      var displayRows = asc
        ? rows.slice().sort(function (a, b) { return a.delta - b.delta; })
        : gainers;
      var maxAbs = 0;
      displayRows.forEach(function (r) { var a = Math.abs(r.delta || 0); if (a > maxAbs) maxAbs = a; });
      var body = document.getElementById("gainersBody");
      if (body) {
        if (displayRows.length) {
          body.innerHTML = displayRows.map(function (r, i) {
            var rankCls = (!asc && i < 3) ? " rank-" + (i + 1) : "";
            var pct = maxAbs > 0 ? Math.round((Math.abs(r.delta || 0) / maxAbs) * 100) : 0;
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : '<span class="muted">—</span>';
            var gainHtml = r.delta > 0
              ? '<div class="gain-value">+' + esc(r.delta) + "</div>"
              : (r.delta < 0 ? '<div class="gain-value delta-down">' + esc(r.delta) + "</div>" : '<div class="gain-value delta-flat">0</div>');
            return '<tr class="lb-row' + rankCls + '"><td class="rank-cell"><span class="medal">' + (i + 1) + '</span></td>' +
              '<td><div class="player-cell"><div class="avatar">' + esc(initials(r.character)) + '</div><div class="player-meta"><div class="player-name">' + esc(r.character) + '</div><div class="player-sub">Lv. ' + esc(r.level || "—") + " " + grant + "</div></div></div></td>" +
              '<td class="gain-cell">' + gainHtml + '<div class="gain-bar"><span style="width:' + pct + '%"></span></div></td>' +
              '<td class="last-cell">' + esc(L ? "live now" : "دلوقتي مباشر") + "</td></tr>";
          }).join("");
        } else {
          body.innerHTML = '<tr><td colspan="4" class="empty-state">' + (L ? "Nobody gained Elo in this period yet" : "لسه محدش زاد Elo في الفترة دي") + "</td></tr>";
        }
      }
      setText("gainersTitle", labels.gainers);
      setText("gainersBadge", asc
        ? displayRows.length + (L ? " members — lowest to highest" : " عضو — من الأقل للأعلى")
        : gainers.length + (L ? " players gained" : " لاعب زاد"));
      setText("gainersSub", asc
        ? (L ? "Ranked by least gain — sleepers and new members first" : "ترتيب من الأقل زيادة — النايمين والجدد في الأول")
        : (L ? "Ranked by most gain since the last reset" : "ترتيب من الأكثر زيادة عن آخر ريسيت"));

      var list = document.getElementById("sleepersList");
      if (list) {
        if (sleepers.length) {
          list.innerHTML = sleepers.map(function (r) {
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : "";
            return '<div class="sleeper-card"><div class="avatar avatar-dim">' + esc(initials(r.character)) + '</div><div class="sleeper-info"><div class="sleeper-name">' + esc(r.character) + " " + grant + '</div><div class="sleeper-last">' + esc((L ? "Last gain: " : "آخر زيادة: ") + (L ? "live now" : "دلوقتي مباشر")) + '</div></div><div class="sleeper-elo"><span class="delta-flat">0</span><small>' + (L ? "gain" : "زيادة") + "</small></div></div>";
          }).join("");
        } else {
          list.innerHTML = '<div class="empty-state">' + (L ? "Nobody is sleeping in this period — the whole guild is active 🔥" : "مفيش حد نايم في الفترة دي — الجيلد كله شغال 🔥") + "</div>";
        }
      }
      setText("sleepersTitle", labels.sleepers);
      setText("sleepersBadge", sleepers.length + (L ? " sleeping" : " نايم"));
    }

    var refreshBusy = false;
    var refreshNowBtn = document.getElementById("refreshNowBtn");
    var refreshNowLabel = document.getElementById("refreshNowLabel");

    function resetRefreshBtn() {
      if (!refreshNowBtn) return;
      refreshNowBtn.disabled = false;
      refreshNowBtn.classList.remove("loading");
      if (refreshNowLabel) {
        refreshNowLabel.textContent = currentLang === "en"
          ? refreshNowLabel.getAttribute("data-en")
          : refreshNowLabel.getAttribute("data-ar");
      }
    }

    if (refreshNowBtn) {
      refreshNowBtn.addEventListener("click", function () {
        if (refreshBusy) return;
        refreshBusy = true;
        refreshNowBtn.disabled = true;
        refreshNowBtn.classList.add("loading");
        if (refreshNowLabel) refreshNowLabel.textContent = currentLang === "en" ? "Updating..." : "جاري التحديث...";
        toast(currentLang === "en" ? "Fetching the latest Elo from Electus now..." : "جاري جلب أحدث Elo من Electus دلوقتي...");
        fetchChampionZLive().then(function (result) {
          if (result && result.members.length) {
            applyLiveNow(result.members);
            toast(currentLang === "en"
              ? "Updated live — " + result.members.length + " members via " + result.via
              : "اتحدث مباشر — " + result.members.length + " عضو من " + result.via, "success");
          } else {
            toast(currentLang === "en"
              ? "Live fetch is unavailable right now (proxies busy) — scheduled updates keep running"
              : "التحديث المباشر مش متاح دلوقتي (البروكسيات مضغوطة) — التحديثات المجدولة شغالة", "error");
          }
        }, function () {
          toast(currentLang === "en"
            ? "Live fetch failed — scheduled updates keep running"
            : "التحديث المباشر وقع — التحديثات المجدولة شغالة", "error");
        }).then(function () {
          refreshBusy = false;
          resetRefreshBtn();
        });
      });
    }

  })();
  </script>
</body>
</html>
"""


def build_full_report(conn: sqlite3.Connection, date_str: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    report = reports.build_today_report(conn, date_str=date_str)
    report["daily_archive"] = reports.build_daily_archive(conn, limit=30)
    report["periods"] = {key: reports.build_period_report(conn, kind, amount) for key, (kind, amount) in reports.PERIOD_DEFS}
    report["player_daily"] = reports.build_player_daily(conn, limit=7)
    history = reports.build_history(conn, limit=72)
    return report, history


def make_handler(db_path: str):
    from . import db

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send(self, code: int, body: bytes, content_type: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            try:
                conn = db.connect(db_path)
                try:
                    report, history = build_full_report(conn)
                finally:
                    conn.close()

                if path == "/api/today":
                    payload = json.dumps(report, ensure_ascii=False, default=str).encode("utf-8")
                    self._send(200, payload, "application/json; charset=utf-8")
                    return
                if path in ("/", "/index.html"):
                    body = render_dashboard(report, history, auto_refresh=True).encode("utf-8")
                    self._send(200, body, "text/html; charset=utf-8")
                    return
                self._send(404, b"Not found", "text/plain; charset=utf-8")
            except Exception as exc:  # pragma: no cover
                self._send(500, f"Error: {exc}".encode("utf-8"), "text/plain; charset=utf-8")

    return Handler


def serve(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    handler = make_handler(db_path)
    server = ThreadingHTTPServer((host, port), handler)
    print(f"Championz Elo dashboard: http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
    finally:
        server.server_close()
        time.sleep(0.1)
