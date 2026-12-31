"""Published chapter metadata from publisher links supplied by AniList."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from html import unescape
from unicodedata import normalize
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx


_MANGADEX_API = "https://api.mangadex.org"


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
        webtoon = re.fullmatch(r"(/en/[a-z0-9-]+/[a-z0-9-]+)/(?:list|viewer)/?", url.path)
        if (url.netloc == "webtoons.com" or url.netloc.endswith(".webtoons.com")) and webtoon:
            title_id = parse_qs(url.query).get("title_no", [""])[0]
            if re.fullmatch(r"[0-9]+", title_id):
                return "WEBTOON (English)", f"https://www.webtoons.com{webtoon[1]}/list?title_no={title_id}"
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
            r"\s*(?:season\s+\d+\s*[-:]?\s*)?(?:episode|ep\.?|chapter|ch\.?|#)\s*([0-9]+)\b(?!\.\d)",
            normalize("NFKC", unescape(subject[1])),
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


def _title_key(title: str) -> str:
    return " ".join(re.findall(r"\w+", normalize("NFKC", title).casefold()))


def _catalog_match(candidates: list, raw: dict, titles: list[str]) -> UUID | None:
    title_keys = {_title_key(title) for title in titles}
    primary_matches = set()
    alternate_matches = set()
    for candidate in candidates:
        attributes = candidate.get("attributes") or {}
        if attributes.get("chapterNumbersResetOnNewVolume"):
            continue
        links = attributes.get("links") or {}
        anilist_id = str(raw["id"])
        mal_id = str(raw.get("idMal") or "")
        linked_anilist = str(links.get("al") or "")
        linked_mal = str(links.get("mal") or "")
        if linked_anilist:
            if linked_anilist != anilist_id:
                continue
        elif not mal_id or linked_mal != mal_id:
            continue
        if mal_id and linked_mal and linked_mal != mal_id:
            continue
        try:
            media_id = UUID(candidate["id"])
        except (KeyError, TypeError, ValueError):
            continue
        names = attributes.get("title") or {}
        if any(isinstance(name, str) and _title_key(name) in title_keys for name in names.values()):
            primary_matches.add(media_id)
        else:
            for names in attributes.get("altTitles") or []:
                if any(isinstance(name, str) and _title_key(name) in title_keys for name in names.values()):
                    alternate_matches.add(media_id)
                    break
    matches = primary_matches or alternate_matches
    return next(iter(matches)) if len(matches) == 1 else None


def _published_number(chapter: dict, now: datetime) -> int | None:
    attributes = chapter.get("attributes") or {}
    number = re.fullmatch(r"([1-9][0-9]{0,5})(?:\.0+)?", str(attributes.get("chapter")))
    if not number or re.match(r"\s*(?:afterword|omake|bonus chapter|extra chapter)\b",
                              attributes.get("title") or "", re.IGNORECASE):
        return None
    for key in ("publishAt", "readableAt"):
        timestamp = attributes.get(key)
        if timestamp:
            try:
                published = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                if published.tzinfo is None or published > now:
                    return None
            except ValueError:
                return None
    return int(number[1])


async def fetch_catalog_chapters(client: httpx.AsyncClient, raw: dict) -> tuple[int, str] | None:
    """Find a confidently matched series and its highest listed published chapter."""

    block = raw.get("title") or {}
    titles = list(dict.fromkeys(
        title.strip() for key in ("romaji", "english", "native")
        if isinstance(title := block.get(key), str) and title.strip()
    ))
    for title in titles:
        response = await client.get(
            f"{_MANGADEX_API}/manga", params={"title": title, "limit": 20},
            timeout=5.0, follow_redirects=False,
        )
        response.raise_for_status()
        media_id = _catalog_match(response.json().get("data") or [], raw, titles)
        if media_id:
            break
    else:
        return None

    response = await client.get(
        f"{_MANGADEX_API}/manga/{media_id}/feed",
        params={"limit": 32, "order[chapter]": "desc", "includeFuturePublishAt": "0"},
        timeout=5.0, follow_redirects=False,
    )
    response.raise_for_status()
    now = datetime.now(timezone.utc)
    numbers = (
        number for chapter in response.json().get("data") or []
        if (number := _published_number(chapter, now)) is not None
    )
    highest = max(numbers, default=None)
    return (highest, f"https://mangadex.org/title/{media_id}") if highest is not None else None
