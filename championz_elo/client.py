"""HTTP client + parser for the Electus guild page."""

from __future__ import annotations

import html as html_lib
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


DEFAULT_URL = "https://electus.online/en/guild/ChampionZ"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
)

_CHALLENGE_RE = re.compile(
    r'a\s*=\s*toNumbers\("([0-9a-fA-F]+)"\)\s*,\s*'
    r'b\s*=\s*toNumbers\("([0-9a-fA-F]+)"\)\s*,\s*'
    r'c\s*=\s*toNumbers\("([0-9a-fA-F]+)"\)'
)


@dataclass
class Member:
    character: str
    level: int | None = None
    item_points: int | None = None
    elo: int | None = None
    grant_name: str = ""
    race: str = ""
    slug: str = ""


@dataclass
class GuildSnapshot:
    guild: str
    url: str
    members: list[Member] = field(default_factory=list)

    @property
    def member_count(self) -> int:
        return len(self.members)

    @property
    def total_elo(self) -> int:
        return sum(m.elo or 0 for m in self.members)

    @property
    def total_item_points(self) -> int:
        return sum(m.item_points or 0 for m in self.members)


def _to_int(value: Any) -> int | None:
    text = re.sub(r"[^0-9-]", "", html_lib.unescape(str(value or "")))
    if text in ("", "-"):
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _strip_tags(value: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", " ", value or "")).strip()


def parse_guild_page(page: str, url: str = DEFAULT_URL) -> GuildSnapshot:
    """Extract guild name and member rows from the Electus guild page."""
    if "slowAES.decrypt" in page or "eth-guild-members" not in page:
        raise ValueError("Guild page did not contain the member list (anti-bot challenge or layout change).")

    title_match = re.search(r'<h1[^>]*class="[^"]*eth-panel-title[^"]*"[^>]*>(.*?)</h1>', page, re.S)
    guild = _strip_tags(title_match.group(1)) if title_match else url.rstrip("/").split("/")[-1]
    if not guild:
        guild = url.rstrip("/").split("/")[-1]

    members: list[Member] = []
    seen: set[str] = set()
    # Every member row is a sibling <div class="box-bg-N mb-2"> block.
    parts = re.split(r'<div class="box-bg-\d+ mb-2">', page)[1:]

    for part in parts:
        link = re.search(
            r'<a\s+href="[^"]*?/character/([^"]+)"[^>]*>(.*?)</a>',
            part,
            re.S,
        )
        if not link:
            continue

        slug = html_lib.unescape(link.group(1)).strip()
        name = _strip_tags(link.group(2)) or slug
        if not name or name in seen:
            continue
        seen.add(name)

        race_match = re.search(r'/images/characters/([^"?]+)', part)
        race = html_lib.unescape(race_match.group(1)).strip() if race_match else ""

        col2 = re.findall(r'<div class="col-2">\s*(.*?)\s*</div>', part, re.S)
        col3 = re.findall(r'<div class="col-3">(.*?)</div>', part, re.S)

        level = _to_int(col2[0]) if len(col2) > 0 else None
        item_points = _to_int(col2[1]) if len(col2) > 1 else None
        elo = _to_int(col2[2]) if len(col2) > 2 else None

        grant_name = ""
        if len(col3) > 1:
            grant_name = _strip_tags(col3[1])

        members.append(
            Member(
                character=name,
                level=level,
                item_points=item_points,
                elo=elo,
                grant_name=grant_name,
                race=race,
                slug=slug,
            )
        )

    members.sort(key=lambda m: (-(m.elo or 0), m.character.lower()))

    declared = re.search(
        r'Members</span>\s*<span class="eth-guild-kv-value">\s*(\d+)',
        page,
        re.S,
    )
    # Accuracy guard: a truncated or layout-shifted page must never be saved
    # as a snapshot. If the page declares a member count, the parse must
    # match it exactly (after de-duplication); callers fall back to another
    # source instead of persisting wrong data.
    if declared is not None:
        declared_count = int(declared.group(1))
        if declared_count != len(members):
            raise ValueError(
                f"Member count mismatch: parsed {len(members)} but page declares {declared_count}."
            )
    elif not members:
        raise ValueError("Could not parse any guild members from the page.")

    return GuildSnapshot(guild=guild, url=url, members=members)


def solve_challenge(page: str) -> str:
    """Solve the hf-sys AES challenge and return the __HFUID cookie value."""
    match = _CHALLENGE_RE.search(page)
    if not match:
        raise ValueError("Anti-bot challenge found but its parameters could not be parsed.")

    key_hex, iv_hex, cipher_hex = match.groups()
    try:
        proc = subprocess.run(
            [
                "openssl",
                "enc",
                "-d",
                "-aes-128-cbc",
                "-K",
                key_hex.lower(),
                "-iv",
                iv_hex.lower(),
                "-nopad",
            ],
            input=bytes.fromhex(cipher_hex),
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:  # pragma: no cover - depends on machine
        raise RuntimeError("Anti-bot challenge detected and the openssl CLI is not available.") from exc

    if proc.returncode != 0 or len(proc.stdout) != 16:
        raise RuntimeError(f"Could not solve anti-bot challenge: {proc.stderr.decode(errors='replace').strip()}")

    return proc.stdout.hex()


class ElectusClient:
    """Small cookie-aware client for electus.online."""

    def __init__(
        self,
        url: str = DEFAULT_URL,
        cookie_file: str | Path | None = None,
        timeout: int = 30,
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.cookie_file = Path(cookie_file) if cookie_file else None
        self.cookie = self._load_cookie()

    def _load_cookie(self) -> str:
        if not self.cookie_file or not self.cookie_file.exists():
            return ""
        try:
            data = json.loads(self.cookie_file.read_text(encoding="utf-8"))
            return str(data.get("cookie", ""))
        except (OSError, ValueError):
            return ""

    def _save_cookie(self, cookie: str) -> None:
        if not self.cookie_file:
            return
        try:
            self.cookie_file.parent.mkdir(parents=True, exist_ok=True)
            self.cookie_file.write_text(
                json.dumps({"cookie": cookie, "url": self.url}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass

    def _get(self, cookie: str = "", url: str | None = None) -> str:
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        }
        if cookie:
            headers["Cookie"] = f"__HFUID={cookie}"

        target = url or self.url
        req = urllib.request.Request(target, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    import gzip

                    raw = gzip.decompress(raw)
                return raw.decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"HTTP {exc.code} while fetching {target}: {body[:200]}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Network error while fetching {target}: {exc.reason}") from exc

    def _fetch_direct(self) -> GuildSnapshot:
        page = self._get(self.cookie)

        # The site occasionally serves a small AES/JS challenge before the real page.
        if "slowAES.decrypt" in page:
            fresh = solve_challenge(page)
            page = self._get(fresh)
            if "slowAES.decrypt" in page:
                raise RuntimeError("Anti-bot challenge persisted after solving it.")
            self.cookie = fresh
            self._save_cookie(fresh)

        return parse_guild_page(page, self.url)

    def _fetch_translate(self) -> GuildSnapshot:
        slug = self.url.rstrip("/").split("/")[-1]
        target = (
            "https://electus-online.translate.goog/en/guild/"
            + slug
            + "?_x_tr_sl=auto&_x_tr_tl=en&_x_tr_hl=en"
        )
        page = self._get("", url=target)
        return parse_guild_page(page, self.url)

    def fetch(self) -> GuildSnapshot:
        """Fetch and validate a snapshot, falling back across sources.

        Order: direct Electus (authoritative, anti-bot solved) ->
        Google Translate mirror -> direct again. Every attempt must pass
        parse validation (including the declared member-count check), so a
        truncated or layout-shifted page is never saved as data.
        """
        attempts = [
            ("direct", self._fetch_direct),
            ("translate-mirror", self._fetch_translate),
            ("direct-retry", self._fetch_direct),
        ]
        last_error: Exception | None = None
        for name, fn in attempts:
            try:
                snapshot = fn()
                if not snapshot.members:
                    raise ValueError("Parsed snapshot has no members.")
                return snapshot
            except Exception as exc:
                last_error = exc
                print(f"[fetch] {name} attempt failed: {exc}", file=sys.stderr)
                time.sleep(1)
        raise RuntimeError(f"All fetch attempts failed; last error: {last_error}")
