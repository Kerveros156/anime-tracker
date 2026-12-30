"""Published chapter metadata from publisher links supplied by AniList."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import parse_qs, urlsplit


def publisher_page(raw: dict) -> tuple[str, str] | None:
    for link in raw.get("externalLinks") or []:
        if not isinstance(link, dict) or not isinstance(link.get("url"), str):
            continue
        try:
            url = urlsplit(link["url"])
        except ValueError:
            continue
        if url.scheme != "https":
            continue
        if url.netloc == "www.webtoons.com" and re.fullmatch(r"/en/[a-z0-9-]+/[a-z0-9-]+/list/?", url.path):
            title_id = parse_qs(url.query).get("title_no", [""])[0]
            if re.fullmatch(r"[0-9]+", title_id):
                return "WEBTOON (English)", f"https://www.webtoons.com{url.path}?title_no={title_id}"
        if url.netloc == "ganma.jp" and re.fullmatch(r"/(?:web/magazine/)?[a-zA-Z0-9_-]+/?", url.path):
            slug = url.path.rstrip("/").rsplit("/", 1)[-1]
            return "GANMA! (Japanese)", f"https://ganma.jp/web/magazine/{slug}"
    return None


def parse_chapter_listing(provider: str, markup: str) -> tuple[int | None, str | None, int | None]:
    """Return the latest numbered chapter, next date, and publisher listing count."""

    if provider.startswith("GANMA!"):
        match = re.search(r"全\s*([0-9]+)\s*話をアプリで見る", re.sub(r"<!--\s*-->", "", markup))
        return None, None, int(match[1]) if match else None

    latest = None
    upcoming = []
    today = datetime.now(timezone.utc).date()
    rows = re.findall(r'<li\b[^>]*\bdata-episode-no="[0-9]+"[^>]*>(.*?)</li>', markup, re.S)
    for row in rows:
        subject = re.search(r'<span class="subj">\s*(?:<span[^>]*>\s*)?([^<]+)', row)
        if not subject:
            continue
        chapter = re.match(
            r"\s*(?:episode|ep\.?|chapter|ch\.?)\s*#?([0-9]+)\b(?!\.\d)",
            unescape(subject[1]),
            re.IGNORECASE,
        )
        if not chapter:
            continue
        number = int(chapter[1])
        date_text = re.search(r'<span class="date">\s*([^<]+)\s*</span>', row)
        if date_text:
            try:
                date = datetime.strptime(date_text[1].strip(), "%b %d, %Y").date()
            except ValueError:
                date = today
            if date > today:
                upcoming.append(date)
                continue
        latest = max(latest or 0, number)
    return latest, min(upcoming).isoformat() if upcoming else None, None
