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
              <h2><span class="dot dot-gold"></span> حركة الزيادة مع كل قراءة</h2>
              <p class="panel-sub">كل عمود = قراءة جديدة (كل ~31 دقيقة)، والأرقام = قد إيه كل لاعب زاد عن القراءة اللي قبلها</p>
            </div>
            <div class="legend">
              <span><i class="lg lg-up"></i> زيادة</span>
              <span><i class="lg lg-down"></i> نقصان</span>
              <span><i class="lg lg-flat"></i> ثابت</span>
            </div>
          </div>
          <div class="interval-strip">{strip}</div>
          <div class="table-wrap matrix-wrap">
            <table class="matrix">
              <thead><tr><th class="sticky">اللاعب</th>{matrix_head}</tr></thead>
              <tbody>
                {matrix_body}
                <tr class="totals-row"><td class="sticky">إجمالي الزيادة</td>{total_cells}</tr>
                <tr class="totals-row"><td class="sticky">عدد اللي زادوا</td>{awake_cells}</tr>
              </tbody>
            </table>
          </div>
        </section>"""
    else:
        matrix_section = """
        <section class="panel" id="matrixPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> حركة الزيادة مع كل قراءة</h2>
              <p class="panel-sub">محتاج قراءتين على الأقل عشان يظهر الجدول</p>
            </div>
          </div>
          <div class="empty-state">سيب المراقبة شغالة كل ساعة والجدول هيتملي تلقائيًا.</div>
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
          <p>استنى المراقبة التلقائية كل ~31 دقيقة، أو اكتب اسم الجيلد فوق واعمل فحص مباشر.</p>
          <p class="muted">آخر قراءة موجودة: {_e(_time_short(report.get('last_local')))}</p>
        </section>"""
    else:
        body_main = f"""
        <div class="custom-banner" id="customBanner" style="display:none">
          <span id="customBannerText"></span>
          <a class="btn-ghost banner-back" href="./">رجوع لـ ChampionZ</a>
        </div>
        <div class="filters" role="group" aria-label="فلتر الفترة">
          <button type="button" class="filter-btn active" data-period="1">النهارده</button>
          <button type="button" class="filter-btn" data-period="3">آخر 3 أيام</button>
          <button type="button" class="filter-btn" data-period="7">آخر أسبوع</button>
          <span class="filter-note" id="periodNote">الفترة: من آخر ريسيت النهارده لحد دلوقتي</span>
        </div>
        <section class="cards">
          <div class="card card-gold">
            <div class="card-top"><span id="statTotalGainLabel">إجمالي الزيادة النهارده</span><span class="card-icon">👑</span></div>
            <div class="card-value" id="statTotalGain">+{_e(report.get('total_gain_today') or 0)}</div>
            <div class="card-sub muted" id="statTotalGainSub">مجموع زيادات اللاعبين من آخر ريسيت</div>
          </div>
          <div class="card card-warn">
            <div class="card-top"><span>إجمالي Elo الجيلد</span><span class="card-icon">⚠️</span></div>
            <div class="card-value" id="statTotalElo">{_e(report.get('total_elo'))}</div>
            <div class="card-sub warn-text">مش العدد الحقيقي — مجموع اللاعبين الظاهرين في الصفحة بس</div>
          </div>
          <div class="card card-green">
            <div class="card-top"><span id="statAwakeLabel">زادوا Elo النهارده</span><span class="card-icon">🔥</span></div>
            <div class="card-value green" id="statAwake">{len(gainers)}</div>
            <div class="card-sub muted">من <span id="statMembers">{_e(report.get('member_count'))}</span> عضو</div>
          </div>
          <div class="card card-amber">
            <div class="card-top"><span id="statSleepingLabel">نايمين النهارده</span><span class="card-icon">🌙</span></div>
            <div class="card-value amber" id="statSleeping">{len(sleepers)}</div>
            <div class="card-sub muted">مفيش Elo زيادة</div>
          </div>
          <div class="card card-blue">
            <div class="card-top"><span>آخر تحديث</span><span class="card-icon">🕒</span></div>
            <div class="card-value small" id="statUpdated">{_e(_time_short(report.get('last_local')))}</div>
            <div class="card-sub muted" id="statSnapshots">{_e(report.get('snapshots_count'))} قراءة النهارده</div>
          </div>
        </section>

        <section class="panel" id="livePanel" style="display:none">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-green"></span> نتيجة الفحص المباشر</h2>
              <p class="panel-sub" id="liveMeta">—</p>
            </div>
            <button class="btn-ghost" id="closeLiveBtn" type="button">إغلاق</button>
          </div>
          <div class="cards cards-mini" id="liveCards"></div>
          <div class="live-list" id="liveTableBody"></div>
        </section>

        <section class="panel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-green"></span> <span id="gainersTitle">اللي زادوا Elo النهارده</span></h2>
              <p class="panel-sub" id="gainersSub">ترتيب من الأكثر زيادة عن آخر ريسيت</p>
            </div>
            <span class="badge badge-green" id="gainersBadge">{len(gainers)} لاعب زاد</span>
          </div>
          <div class="table-wrap">
            <table class="leaderboard">
              <thead>
                <tr><th>#</th><th>اللاعب</th><th>الزيادة عن آخر ريسيت</th><th>آخر زيادة</th></tr>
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
                <p class="panel-sub" id="sleepersSub">موجودين في الجيلد لكن مازادوش أي Elo من آخر ريسيت</p>
              </div>
              <span class="badge badge-amber" id="sleepersBadge">{len(sleepers)} نايم</span>
            </div>
            <div class="sleepers-list" id="sleepersList">{"".join(sleepers_html)}</div>
          </section>
          <section class="panel panel-info">
            <div class="panel-head">
              <div>
                <h2><span class="dot dot-blue"></span> إزاي بنحسب؟</h2>
              </div>
            </div>
            <ul class="info-list">
              <li><b>الزيادة:</b> الفرق بين Elo اللاعب دلوقتي وآخر قراءة قبل بداية اليوم (آخر ريسيت).</li>
              <li><b>إجمالي الزيادة:</b> مجموع زيادات كل اللاعبين النهارده — مش إجمالي Elo الجيلد.</li>
              <li><b>نايم:</b> مازادش خالص من آخر ريسيت — والعضو الجديد اللي لسه منضم للجيلد بيتحسب نايم لأنه مفيش له قراءة قبل كده، فالعدد دايمًا = اللي زادوا + النايمين.</li>
              <li><b>إجمالي Elo الجيلد</b> المعروض <b>مش العدد الحقيقي</b> — ده مجموع اللاعبين اللي ظاهرين في صفحة الجيلد بس، وبيتأثر باللاعبين اللي مش أونلاين أو مش في الجيلد.</li>
              <li>المراقبة بتاخد قراءة تلقائيًا <b>كل ~31 دقيقة</b>.</li>
              <li>اكتب <b>اسم أي جيلد</b> في الخانة فوق واضغط 🔍 — الموقع كله بيتحول للجيلد ده (الكروت والقوائم والفلاتر)، وبياناته بتتحدث من متصفحك وتتحفظ محليًا كل مرة تفتحه. اكتب ChampionZ عشان ترجع للموقع الأصلي.</li>
              <li>فلاتر <b>النهارده / آخر 3 أيام / آخر أسبوع</b> فوق بتغيّر الكروت وقوائم اللي زادوا والنايمين للفترة المختارة — الزيادة محسوبة من آخر قراءة قبل بداية الفترة. وجدول <b>زيادة كل لاعب كل يوم</b> بيوريك زيادة كل واحد في كل يوم لوحده.</li>
              <li>آخر قراءة محفوظة: <b>{_e(_time_short(report.get('last_local')))}</b></li>
            </ul>
          </section>
        </div>

        <section class="panel" id="dailyArchivePanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> إجمالي اللي زاد كل يوم</h2>
              <p class="panel-sub">مجموع زيادات اللاعبين في كل يوم من آخر ريسيت — من غير إجمالي Elo الجيلد</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>اليوم</th><th>إجمالي الزيادة</th><th>لاعبين زادوا</th><th>نايمين</th><th>أعلى لاعب</th><th>قراءات</th></tr></thead>
              <tbody>{archive_body}</tbody>
            </table>
          </div>
        </section>

        <section class="panel" id="playerDailyPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-gold"></span> زيادة كل لاعب كل يوم</h2>
              <p class="panel-sub">كل خانة = زيادة اللاعب في اليوم ده عن آخر ريسيت (آخر قراءة قبل اليوم ده)</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>اللاعب</th><th>Elo الحالي</th><th>إجمالي الأسبوع</th>{pd_head}</tr></thead>
              <tbody>{player_daily_body}</tbody>
            </table>
          </div>
        </section>

        {matrix_section}

        <section class="panel" id="historyPanel">
          <div class="panel-head">
            <div>
              <h2><span class="dot dot-muted"></span> آخر القراءات</h2>
              <p class="panel-sub">آخر 24 قراءة مسجلة (كل ~31 دقيقة)</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead><tr><th>الوقت</th><th>الزيادة في الفترة</th><th>أعلى زيادة</th><th>الأعضاء</th></tr></thead>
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
        "__GUILD_INPUT__": _e(guild or "ChampionZ"),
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
    .guild-search {
      display: flex;
      align-items: center;
      gap: 6px;
      padding: 4px 6px 4px 12px;
      border-radius: 14px;
      border: 1px solid var(--border);
      background: rgba(0, 0, 0, .38);
      direction: ltr;
    }
    .guild-search:focus-within { border-color: var(--gold-dark); box-shadow: 0 0 0 3px rgba(245, 197, 66, .08); }
    .guild-search input {
      width: 150px;
      min-width: 0;
      background: transparent;
      border: 0;
      outline: none;
      color: var(--text);
      font-family: "Rajdhani", "Cairo", sans-serif;
      font-size: 14px;
      font-weight: 600;
      letter-spacing: .4px;
      padding: 7px 4px;
    }
    .guild-search input::placeholder { color: #8a8270; font-family: "Cairo", sans-serif; font-size: 12px; font-weight: 400; letter-spacing: 0; }
    .guild-search button {
      display: inline-grid;
      place-items: center;
      width: 32px;
      height: 32px;
      border: 0;
      border-radius: 10px;
      cursor: pointer;
      color: #1a1200;
      font-size: 14px;
      background: linear-gradient(135deg, var(--gold-2), #c9921a);
      box-shadow: 0 4px 12px rgba(245, 197, 66, .2);
    }
    .guild-search button:hover { filter: brightness(1.08); }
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
    .custom-banner {
      display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
      margin: 16px 0 0; padding: 12px 16px; border-radius: 14px;
      border: 1px solid rgba(245,197,66,.35); background: rgba(245,197,66,.07);
      color: var(--gold-2); font-size: 13px; font-weight: 700;
    }
    .custom-banner .banner-back { color: var(--gold-2); text-decoration: none; }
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

    /* Live guild search results */
    .live-list {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
      gap: 12px;
      margin-top: 6px;
    }
    .live-card {
      padding: 14px;
      border-radius: 16px;
      border: 1px solid var(--border-soft);
      background: linear-gradient(155deg, rgba(24, 21, 15, .96), rgba(11, 10, 8, .98));
      box-shadow: 0 12px 30px rgba(0,0,0,.25), inset 0 1px 0 rgba(255,255,255,.03);
    }
    .live-card-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding-bottom: 11px;
      margin-bottom: 9px;
      border-bottom: 1px solid rgba(255,255,255,.06);
    }
    .live-rows { display: grid; gap: 7px; }
    .live-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 8px 10px;
      border-radius: 11px;
      background: rgba(255,255,255,.025);
      border: 1px solid rgba(255,255,255,.045);
    }
    .live-row-label {
      color: var(--muted);
      font-size: 12px;
      font-weight: 600;
      white-space: nowrap;
    }
    .live-row-value {
      font-family: "Rajdhani", "Cairo", sans-serif;
      font-size: 18px;
      font-weight: 700;
      color: #f2e4bd;
      direction: ltr;
      text-align: left;
      font-variant-numeric: tabular-nums;
    }
    .live-row-value.delta-up { color: var(--green); }
    .live-row-value.delta-down { color: var(--red); }
    .live-row-value.delta-flat { color: var(--muted); }
    .live-row-value.grant-text {
      font-family: "Rajdhani", "Cairo", sans-serif;
      font-size: 13px;
      color: #e8d8ad;
    }
    @media (max-width: 560px) {
      .live-list { grid-template-columns: 1fr; }
    }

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
          <h1 id="brandGuild">CHAMPIONZ</h1>
          <div class="brand-sub"><b>ELO TRACKER</b> • GUILD MONITOR • __DATE__</div>
        </div>
      </div>
      <div class="top-actions">
        <span class="live-pill"><span class="live-dot"></span> LIVE • تحديث كل ~31 دقيقة</span>
        <form class="guild-search" id="guildForm" autocomplete="off" title="اكتب اسم الجيلد والموقع كله هيبقى بتاعه">
          <input type="text" id="guildInput" maxlength="32" placeholder="اسم الجيلد..." value="__GUILD_INPUT__" aria-label="اسم الجيلد" spellcheck="false">
          <button type="submit" id="guildCheckBtn" aria-label="فتح الجيلد" title="فتح الجيلد">🔍</button>
        </form>
      </div>
    </header>

    __BODY__

    <footer>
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
    var CURRENT_GUILD = report.guild || "ChampionZ";
    var GUILD_BASE = "https://electus.online/en/guild/";
    var TRANSLATE_BASE = "https://electus-online.translate.goog/en/guild/";
    var TRANSLATE_SUFFIX = "?_x_tr_sl=auto&_x_tr_tl=en&_x_tr_hl=en";
    var btn = document.getElementById("checkEloBtn");
    var label = document.getElementById("checkEloLabel");
    var guildForm = document.getElementById("guildForm");
    var guildInput = document.getElementById("guildInput");
    var toastEl = document.getElementById("toast");
    var livePanel = document.getElementById("livePanel");
    var liveMeta = document.getElementById("liveMeta");
    var liveCards = document.getElementById("liveCards");
    var liveBody = document.getElementById("liveTableBody");
    var closeLiveBtn = document.getElementById("closeLiveBtn");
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

    function parseMembers(htmlText) {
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

    function fetchText(url, timeoutMs) {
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

    function fetchLiveHtml(guildName) {
      var slug = encodeURIComponent(guildName);
      var directUrl = GUILD_BASE + slug;
      // Google Translate proxy renders the page reliably; wrap it with CORS proxies.
      var translateUrl = TRANSLATE_BASE + slug + TRANSLATE_SUFFIX;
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
        return fetchText(c.url, timeout).then(function (text) {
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
          var members = /eth-guild-members|box-bg-/.test(text) ? parseMembers(text) : [];
          if (members.length) return { html: text, members: members, via: c.via };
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

    function todayKey() {
      var d = new Date();
      return d.getFullYear() + "-" + ("0" + (d.getMonth() + 1)).slice(-2) + "-" + ("0" + d.getDate()).slice(-2);
    }

    function loadBaseline(guildName) {
      var isCurrent = String(guildName).toLowerCase() === String(CURRENT_GUILD).toLowerCase();
      if (isCurrent) {
        var map = {};
        var any = false;
        (report.rows || []).forEach(function (r) {
          if (r.prev_elo != null) { map[r.character] = Number(r.prev_elo); any = true; }
          else if (r.elo != null) { map[r.character] = Number(r.elo); any = true; }
        });
        if (any) return { map: map, fresh: false };
      }
      var key = "cz_baseline_v1:" + todayKey() + ":" + String(guildName).toLowerCase();
      try {
        var raw = localStorage.getItem(key);
        if (raw) return { map: JSON.parse(raw) || {}, fresh: false };
      } catch (e) {}
      return { map: null, fresh: true };
    }

    function saveBaseline(guildName, map) {
      try {
        localStorage.setItem("cz_baseline_v1:" + todayKey() + ":" + String(guildName).toLowerCase(), JSON.stringify(map));
      } catch (e) {}
    }

    function showLive(result, guildName) {
      if (!livePanel || !liveMeta || !liveCards || !liveBody) return;
      var baseInfo = loadBaseline(guildName);
      var base = baseInfo.map;
      var fresh = baseInfo.fresh;
      if (fresh) {
        base = {};
        result.members.forEach(function (m) { base[m.character] = m.elo; });
        saveBaseline(guildName, base);
      }
      var rows = result.members.map(function (m) {
        var start = base.hasOwnProperty(m.character) ? base[m.character] : m.elo;
        return {
          character: m.character,
          elo: m.elo,
          start_elo: start,
          delta: m.elo - start,
          level: m.level,
          grant_name: m.grant_name
        };
      }).sort(function (a, b) { return (b.delta - a.delta) || (b.elo - a.elo); });

      var gainers = rows.filter(function (r) { return r.delta > 0; });
      var sleepers = rows.filter(function (r) { return r.delta === 0; });
      var totalGain = gainers.reduce(function (s, r) { return s + r.delta; }, 0);
      var totalElo = rows.reduce(function (s, r) { return s + r.elo; }, 0);
      var now = new Date();
      var timeText = now.toLocaleTimeString("ar-EG", { hour: "2-digit", minute: "2-digit" });
      liveMeta.textContent = "الجيلد: " + guildName + " • آخر فحص مباشر: " + timeText + " • المصدر: " + result.via + " • " + rows.length + " عضو" +
        (fresh ? " • أول قراءة للجيلد ده النهارده (اتحفظت كبداية — افحص تاني بعد شوية)" : "");
      liveCards.innerHTML =
        '<div class="card card-gold"><div class="card-top"><span>إجمالي الزيادة النهارده</span><span class="card-icon">👑</span></div><div class="card-value">+' + esc(totalGain) + '</div><div class="card-sub muted">مجموع زيادات اللاعبين من آخر ريسيت</div></div>' +
        '<div class="card card-warn"><div class="card-top"><span>إجمالي Elo الجيلد</span><span class="card-icon">⚠️</span></div><div class="card-value">' + esc(totalElo) + '</div><div class="card-sub warn-text">مش العدد الحقيقي — مجموع اللاعبين الظاهرين بس</div></div>' +
        '<div class="card card-green"><div class="card-top"><span>زادوا Elo النهارده</span><span class="card-icon">🔥</span></div><div class="card-value green">' + gainers.length + '</div><div class="card-sub muted">من ' + rows.length + ' عضو</div></div>' +
        '<div class="card card-amber"><div class="card-top"><span>نايمين النهارده</span><span class="card-icon">🌙</span></div><div class="card-value amber">' + sleepers.length + '</div><div class="card-sub muted">مفيش Elo زيادة</div></div>';

      liveBody.innerHTML = rows.map(function (r) {
        var cls = r.delta > 0 ? "delta-up" : (r.delta < 0 ? "delta-down" : "delta-flat");
        var grant = r.grant_name ? esc(r.grant_name) : "—";
        return '<div class="live-card">' +
          '<div class="live-card-head"><div class="player-cell"><div class="avatar ' + (r.delta > 0 ? "" : "avatar-dim") + '">' + esc(String(r.character).slice(0, 2).toUpperCase()) + '</div><div class="player-meta"><div class="player-name">' + esc(r.character) + '</div><div class="player-sub">Lv. ' + esc(r.level || "—") + '</div></div></div></div>' +
          '<div class="live-rows">' +
            '<div class="live-row"><span class="live-row-label">Elo الحالي</span><span class="live-row-value">' + esc(r.elo) + '</span></div>' +
            '<div class="live-row"><span class="live-row-label">الزيادة عن آخر ريسيت</span><span class="live-row-value ' + cls + '">' + esc(signed(r.delta)) + '</span></div>' +
            '<div class="live-row"><span class="live-row-label">Grant</span><span class="live-row-value grant-text">' + grant + '</span></div>' +
          '</div>' +
        '</div>';
      }).join("");

      livePanel.style.display = "";
      livePanel.scrollIntoView({ behavior: "smooth", block: "nearest" });

      var isCurrentGuild = String(guildName).toLowerCase() === String(CURRENT_GUILD).toLowerCase();
      if (isCurrentGuild) {
        var elTotal = document.getElementById("statTotalGain");
        var elTotalElo = document.getElementById("statTotalElo");
        var elAwake = document.getElementById("statAwake");
        var elSleep = document.getElementById("statSleeping");
        var elMembers = document.getElementById("statMembers");
        var elUpdated = document.getElementById("statUpdated");
        if (elTotal) elTotal.textContent = "+" + totalGain;
        if (elTotalElo) elTotalElo.textContent = String(totalElo);
        if (elAwake) elAwake.textContent = String(gainers.length);
        if (elSleep) elSleep.textContent = String(sleepers.length);
        if (elMembers) elMembers.textContent = String(rows.length);
        if (elUpdated) elUpdated.textContent = timeText + " (مباشر)";
      }
    }

    var PERIOD_LABELS = {
      "1": { total: "إجمالي الزيادة النهارده", awake: "زادوا Elo النهارده", sleeping: "نايمين النهارده", gainers: "اللي زادوا Elo النهارده", sleepers: "نايمين النهارده" },
      "3": { total: "إجمالي الزيادة آخر 3 أيام", awake: "زادوا Elo آخر 3 أيام", sleeping: "نايمين آخر 3 أيام", gainers: "اللي زادوا Elo آخر 3 أيام", sleepers: "نايمين آخر 3 أيام" },
      "7": { total: "إجمالي الزيادة آخر أسبوع", awake: "زادوا Elo آخر أسبوع", sleeping: "نايمين آخر أسبوع", gainers: "اللي زادوا Elo آخر أسبوع", sleepers: "نايمين آخر أسبوع" }
    };

    function initials(name) {
      var clean = String(name || "").replace(/[^a-zA-Z0-9]/g, "");
      return (clean.slice(0, 2) || "?").toUpperCase();
    }

    function lastGainText(r) {
      if (!r.last_gain_at) return "—";
      var t = String(r.last_gain_at).replace("T", " ").slice(0, 16);
      if (r.last_gain_hours_ago != null) t += " (منذ " + r.last_gain_hours_ago + " س)";
      return t;
    }

    function renderPeriod(key) {
      var periods = report.periods || {};
      var p = periods[key];
      if (!p) return;
      var labels = PERIOD_LABELS[key] || PERIOD_LABELS["1"];
      var gainers = p.gainers || [];
      var sleepers = p.sleepers || [];
      var maxDelta = 0;
      gainers.forEach(function (r) { if ((r.delta || 0) > maxDelta) maxDelta = r.delta || 0; });

      function setText(id, value) {
        var el = document.getElementById(id);
        if (el) el.textContent = value;
      }
      setText("statTotalGainLabel", labels.total);
      setText("statTotalGainSub", "مجموع زيادات اللاعبين في الفترة");
      setText("statTotalGain", "+" + (p.total_gain || 0));
      setText("statAwakeLabel", labels.awake);
      setText("statAwake", String(gainers.length));
      setText("statSleepingLabel", labels.sleeping);
      setText("statSleeping", String(sleepers.length));
      var elMembers = document.getElementById("statMembers");
      if (elMembers) elMembers.textContent = String(p.member_count || 0);
      setText("statSnapshots", (p.snapshots_count || 0) + " قراءة في الفترة");
      setText("periodNote", "الفترة: من " + (p.from_date || "") + " إلى " + (p.to_date || ""));

      var body = document.getElementById("gainersBody");
      if (body) {
        if (gainers.length) {
          body.innerHTML = gainers.map(function (r, i) {
            var rankCls = i < 3 ? " rank-" + (i + 1) : "";
            var pct = maxDelta > 0 ? Math.round(((r.delta || 0) / maxDelta) * 100) : 0;
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : '<span class="muted">—</span>';
            return '<tr class="lb-row' + rankCls + '"><td class="rank-cell"><span class="medal">' + (i + 1) + '</span></td>' +
              '<td><div class="player-cell"><div class="avatar">' + esc(initials(r.character)) + '</div><div class="player-meta"><div class="player-name">' + esc(r.character) + '</div><div class="player-sub">Lv. ' + esc(r.level || "—") + " " + grant + "</div></div></div></td>" +
              '<td class="gain-cell"><div class="gain-value">+' + esc(r.delta || 0) + '</div><div class="gain-bar"><span style="width:' + pct + '%"></span></div></td>' +
              '<td class="last-cell">' + esc(lastGainText(r)) + "</td></tr>";
          }).join("");
        } else {
          body.innerHTML = '<tr><td colspan="4" class="empty-state">لسه محدش زاد Elo في الفترة دي</td></tr>';
        }
      }
      setText("gainersTitle", labels.gainers);
      setText("gainersBadge", gainers.length + " لاعب زاد");

      var list = document.getElementById("sleepersList");
      if (list) {
        if (sleepers.length) {
          list.innerHTML = sleepers.map(function (r) {
            var last = r.last_gain_at ? lastGainText(r) : "مفيش زيادة مسجلة";
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : "";
            return '<div class="sleeper-card"><div class="avatar avatar-dim">' + esc(initials(r.character)) + '</div><div class="sleeper-info"><div class="sleeper-name">' + esc(r.character) + " " + grant + '</div><div class="sleeper-last">آخر زيادة: ' + esc(last) + '</div></div><div class="sleeper-elo"><span class="delta-flat">0</span><small>زيادة</small></div></div>';
          }).join("");
        } else {
          list.innerHTML = '<div class="empty-state">مفيش حد نايم في الفترة دي — الجيلد كله شغال 🔥</div>';
        }
      }
      setText("sleepersTitle", labels.sleepers);
      setText("sleepersBadge", sleepers.length + " نايم");

      document.querySelectorAll(".filter-btn").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-period") === key);
      });
    }

    document.querySelectorAll(".filter-btn").forEach(function (b) {
      b.addEventListener("click", function () {
        var key = String(b.getAttribute("data-period"));
        if (customState.active) renderCustomPeriod(parseInt(key, 10));
        else renderPeriod(key);
      });
    });

    /* ---------- Custom guild mode (?guild=Name) ----------
       The whole dashboard becomes the typed guild: members are fetched live
       through the proxy rotation and every successful fetch is stored as a
       localStorage snapshot, so today/3-days/week gains accumulate per
       browser over time. ChampionZ (no param) keeps the server data. */
    var customState = { active: false, guild: null, members: [] };

    function customStoreKey(name) {
      return "cz_guildSnap_v1:" + String(name).toLowerCase();
    }

    function loadCustomStore(name) {
      try {
        var raw = localStorage.getItem(customStoreKey(name));
        var parsed = raw ? JSON.parse(raw) : null;
        if (parsed && Array.isArray(parsed.snapshots)) return parsed;
      } catch (e) {}
      return { snapshots: [] };
    }

    function saveCustomStore(name, store) {
      try {
        store.snapshots = store.snapshots.slice(-400);
        localStorage.setItem(customStoreKey(name), JSON.stringify(store));
      } catch (e) {}
    }

    function periodWindowStart(days) {
      var d = new Date();
      d.setHours(0, 0, 0, 0);
      d.setDate(d.getDate() - (days - 1));
      return d;
    }

    function fmtDateTime(ts) {
      var d = new Date(ts);
      function p(n) { return ("0" + n).slice(-2); }
      return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
    }

    function customBaseline(store, days) {
      var ts = periodWindowStart(days).getTime();
      var snaps = store.snapshots;
      for (var i = 0; i < snaps.length; i++) {
        if (snaps[i].t >= ts) return snaps[i].members || {};
      }
      return snaps.length ? (snaps[0].members || {}) : {};
    }

    function customWindowCount(store, days) {
      var ts = periodWindowStart(days).getTime();
      var n = 0;
      store.snapshots.forEach(function (s) { if (s.t >= ts) n++; });
      return n;
    }

    function customLastGain(store, name) {
      var snaps = store.snapshots;
      var result = null;
      for (var i = 1; i < snaps.length; i++) {
        var prev = snaps[i - 1].members[name];
        var cur = snaps[i].members[name];
        if (prev != null && cur != null && cur > prev) result = { t: snaps[i].t, delta: cur - prev };
      }
      return result;
    }

    function renderCustomPeriod(days) {
      var store = loadCustomStore(customState.guild);
      var base = customBaseline(store, days);
      var labels = PERIOD_LABELS[String(days)] || PERIOD_LABELS["1"];
      var rows = customState.members.map(function (m) {
        var has = base.hasOwnProperty(m.character);
        var startElo = has ? base[m.character] : m.elo;
        return {
          character: m.character, elo: m.elo, level: m.level,
          grant_name: m.grant_name || "", delta: m.elo - startElo, isNew: !has
        };
      });
      var gainers = rows.filter(function (r) { return r.delta > 0; }).sort(function (a, b) { return b.delta - a.delta; });
      var sleepers = rows.filter(function (r) { return r.delta <= 0; }).sort(function (a, b) { return b.elo - a.elo; });
      var totalGain = gainers.reduce(function (s, r) { return s + r.delta; }, 0);
      var totalElo = rows.reduce(function (s, r) { return s + r.elo; }, 0);
      var maxDelta = gainers.length ? gainers[0].delta : 0;

      function setText(id, value) {
        var el = document.getElementById(id);
        if (el) el.textContent = value;
      }
      setText("statTotalGainLabel", labels.total);
      setText("statTotalGainSub", "مجموع زيادات اللاعبين في الفترة");
      setText("statTotalGain", "+" + totalGain);
      var elTotalElo = document.getElementById("statTotalElo");
      if (elTotalElo) elTotalElo.textContent = String(totalElo);
      setText("statAwakeLabel", labels.awake);
      setText("statAwake", String(gainers.length));
      setText("statSleepingLabel", labels.sleeping);
      setText("statSleeping", String(sleepers.length));
      var elMembers = document.getElementById("statMembers");
      if (elMembers) elMembers.textContent = String(rows.length);
      setText("statSnapshots", customWindowCount(store, days) + " قراءة محفوظة في متصفحك بالفترة");
      var startD = periodWindowStart(days);
      function p2(n) { return ("0" + n).slice(-2); }
      var fromStr = startD.getFullYear() + "-" + p2(startD.getMonth() + 1) + "-" + p2(startD.getDate());
      var nowD = new Date();
      var toStr = nowD.getFullYear() + "-" + p2(nowD.getMonth() + 1) + "-" + p2(nowD.getDate());
      setText("periodNote", "الفترة: من " + fromStr + " إلى " + toStr + " • البيانات: فحوصات متصفحك المحفوظة");

      var body = document.getElementById("gainersBody");
      if (body) {
        if (gainers.length) {
          body.innerHTML = gainers.map(function (r, i) {
            var rankCls = i < 3 ? " rank-" + (i + 1) : "";
            var pct = maxDelta > 0 ? Math.round((r.delta / maxDelta) * 100) : 0;
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : '<span class="muted">—</span>';
            var lg = customLastGain(store, r.character);
            var lastText = lg ? fmtDateTime(lg.t) + " (+" + lg.delta + ")" : "—";
            return '<tr class="lb-row' + rankCls + '"><td class="rank-cell"><span class="medal">' + (i + 1) + '</span></td>' +
              '<td><div class="player-cell"><div class="avatar">' + esc(initials(r.character)) + '</div><div class="player-meta"><div class="player-name">' + esc(r.character) + '</div><div class="player-sub">Lv. ' + esc(r.level || "—") + " " + grant + "</div></div></div></td>" +
              '<td class="gain-cell"><div class="gain-value">+' + esc(r.delta) + '</div><div class="gain-bar"><span style="width:' + pct + '%"></span></div></td>' +
              '<td class="last-cell">' + esc(lastText) + "</td></tr>";
          }).join("");
        } else {
          body.innerHTML = '<tr><td colspan="4" class="empty-state">لسه محدش زاد Elo في الفترة دي — افحص تاني بعد شوية وهيتحسب من أول قراءة</td></tr>';
        }
      }
      setText("gainersTitle", labels.gainers);
      setText("gainersBadge", gainers.length + " لاعب زاد");

      var list = document.getElementById("sleepersList");
      if (list) {
        if (sleepers.length) {
          list.innerHTML = sleepers.map(function (r) {
            var lg = customLastGain(store, r.character);
            var last = r.isNew ? "لسه منضم للجيلد" : (lg ? fmtDateTime(lg.t) + " (+" + lg.delta + ")" : "مفيش زيادة مسجلة");
            var grant = r.grant_name ? '<span class="grant-pill">' + esc(r.grant_name) + "</span>" : "";
            return '<div class="sleeper-card"><div class="avatar avatar-dim">' + esc(initials(r.character)) + '</div><div class="sleeper-info"><div class="sleeper-name">' + esc(r.character) + " " + grant + '</div><div class="sleeper-last">آخر زيادة: ' + esc(last) + '</div></div><div class="sleeper-elo"><span class="delta-flat">0</span><small>زيادة</small></div></div>';
          }).join("");
        } else {
          list.innerHTML = '<div class="empty-state">مفيش حد نايم في الفترة دي — الجيلد كله شغال 🔥</div>';
        }
      }
      setText("sleepersTitle", labels.sleepers);
      setText("sleepersBadge", sleepers.length + " نايم");

      document.querySelectorAll(".filter-btn").forEach(function (b) {
        b.classList.toggle("active", String(b.getAttribute("data-period")) === String(days));
      });
    }

    function setBannerText(text) {
      var el = document.getElementById("customBannerText");
      if (el) el.textContent = text;
    }

    function runCustomGuild(name) {
      customState.active = true;
      customState.guild = name;
      var banner = document.getElementById("customBanner");
      if (banner) banner.style.display = "";
      setBannerText("وضع الجيلد المخصص: " + name + " — الموقع كله بقى بتاع الجيلد ده، والبيانات بتتحدث من متصفحك وتتحفظ محفوظة كل مرة تفتحه");
      var brand = document.getElementById("brandGuild");
      if (brand) brand.textContent = String(name).toUpperCase();
      document.title = name + " Elo Tracker — ChampionZ Monitor";
      ["dailyArchivePanel", "playerDailyPanel", "matrixPanel", "historyPanel"].forEach(function (id) {
        var el = document.getElementById(id);
        if (el) el.style.display = "none";
      });
      if (guildInput) guildInput.value = name;
      toast("جاري تحميل بيانات جيلد " + name + " من Electus...");

      fetchLiveHtml(name).then(function (result) {
        if (result && result.members.length) {
          customState.members = result.members;
          var store = loadCustomStore(name);
          var map = {};
          result.members.forEach(function (m) { map[m.character] = m.elo; });
          store.snapshots.push({ t: Date.now(), members: map });
          saveCustomStore(name, store);
          renderCustomPeriod(1);
          var latest = store.snapshots[store.snapshots.length - 1];
          var elUpdated = document.getElementById("statUpdated");
          if (elUpdated) elUpdated.textContent = fmtDateTime(latest.t);
          toast("تم تحميل جيلد " + name + " (" + result.members.length + " عضو) — كل الأرقام دلوقتي بتاعة الجيلد ده", "success");
          return;
        }
        var store2 = loadCustomStore(name);
        if (store2.snapshots.length) {
          var latest2 = store2.snapshots[store2.snapshots.length - 1];
          customState.members = Object.keys(latest2.members).map(function (n) {
            return { character: n, elo: latest2.members[n], level: null, grant_name: "" };
          });
          renderCustomPeriod(1);
          var elUpdated2 = document.getElementById("statUpdated");
          if (elUpdated2) elUpdated2.textContent = fmtDateTime(latest2.t);
          setBannerText("وضع الجيلد المخصص: " + name + " — البروكسيات مضغوطة دلوقتي، معروضة آخر قراءة محفوظة (" + fmtDateTime(latest2.t) + ")");
          toast("البروكسيات مضغوطة دلوقتي — معروضة آخر قراءة محفوظة", "error");
        } else {
          setBannerText("وضع الجيلد المخصص: " + name + " — تعذر جلب البيانات دلوقتي (البروكسيات المجانية مضغوطة)، جرب تاني بعد شوية");
          toast("تعذر تحميل جيلد " + name + " دلوقتي — جرب تاني بعد شوية", "error");
        }
      });
    }

    (function initGuildParam() {
      var params = new URLSearchParams(window.location.search);
      var g = String(params.get("guild") || "").trim();
      if (g && g.toLowerCase() !== String(CURRENT_GUILD).toLowerCase()) runCustomGuild(g);
    })();

    var liveBusy = false;

    function setSearchBusy(busy) {
      var searchBtn = document.getElementById("guildCheckBtn");
      if (searchBtn) {
        searchBtn.disabled = busy;
        searchBtn.style.opacity = busy ? ".5" : "";
      }
    }

    function currentGuildName() {
      var value = guildInput ? String(guildInput.value || "").trim() : "";
      value = value.replace(/[\\/\\\\?#]+/g, " ").replace(/\\s+/g, " ").trim();
      return value || CURRENT_GUILD;
    }

    function runLiveCheck() {
      if (liveBusy) return;
      var guildName = currentGuildName();
      liveBusy = true;
      setSearchBusy(true);
      toast("جاري فحص Elo جيلد " + guildName + " من موقع Electus...");

      fetchLiveHtml(guildName).then(function (result) {
        if (result) {
          showLive(result, guildName);
          toast("تم الفحص المباشر بنجاح — جيلد " + guildName + " (" + result.members.length + " عضو)", "success");
          return;
        }
        // Fallback: refresh the saved snapshot JSON next to the site.
        return fetchText("./data/today.json?t=" + Date.now(), 5000).then(function (text) {
          var saved = {};
          try { saved = JSON.parse(text) || {}; } catch (e) { saved = {}; }
          var when = saved.last_local ? String(saved.last_local).replace("T", " ").slice(0, 16) : "";
          var isCurrent = guildName.toLowerCase() === String(CURRENT_GUILD).toLowerCase();
          toast(isCurrent
            ? "الفحص المباشر مش متاح من المتصفح — آخر قراءة محفوظة" + (when ? " (" + when + ")" : "")
            : "الفحص المباشر مش متاح دلوقتي — جرب تاني بعد شوية", "error");
        }).catch(function () {
          toast("تعذر الفحص المباشر دلوقتي، حاول تاني بعد شوية", "error");
        });
      }).then(function () {
        liveBusy = false;
        setSearchBusy(false);
      });
    }

    if (guildForm) {
      guildForm.addEventListener("submit", function (ev) {
        ev.preventDefault();
        // Typing a guild name switches the whole site to that guild
        // (?guild=Name). ChampionZ returns to the server-tracked dashboard.
        var name = currentGuildName();
        if (name.toLowerCase() === String(CURRENT_GUILD).toLowerCase()) {
          window.location.href = window.location.pathname;
        } else {
          window.location.href = window.location.pathname + "?guild=" + encodeURIComponent(name);
        }
      });
    }

    if (closeLiveBtn) {
      closeLiveBtn.addEventListener("click", function () {
        if (livePanel) livePanel.style.display = "none";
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
    report["periods"] = {str(d): reports.build_period_report(conn, d) for d in (1, 3, 7)}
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
