"""Small EasyList-style network filter for the managed tracking browser.

The prototype intentionally focuses on domain rules (``||ads.example^``) from
EasyList + EasyPrivacy.  That covers most ad/tracker hosts without needing an
embedded copy of uBlock Origin.  Filter files are only downloaded after the
optional tracking feature is enabled and live under the app data folder so
they can be removed with the feature.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

FILTER_URLS = (
    ("easylist.txt", "https://easylist.to/easylist/easylist.txt"),
    ("easyprivacy.txt", "https://easylist.to/easylist/easyprivacy.txt"),
)
FILTER_TTL_SECONDS = 5 * 24 * 3600
USER_AGENT = "AnimeTracker/1.2 (local ad filter for the optional managed browser)"

# A tiny seed so ad blocking works immediately even before the first list
# download finishes.  The real lists add tens of thousands of domains.
SEED_DOMAINS = frozenset(
    {
        "doubleclick.net",
        "googlesyndication.com",
        "googleadservices.com",
        "adservice.google.com",
        "googletagservices.com",
        "googletagmanager.com",
        "amazon-adsystem.com",
        "popads.net",
        "popcash.net",
        "propellerads.com",
        "onclickads.net",
        "adsterra.com",
        "monetag.com",
        "highperformanceformat.com",
        "exoclick.com",
        "juicyads.com",
        "trafficjunky.net",
        "mgid.com",
        "taboola.com",
        "outbrain.com",
        "revcontent.com",
        "criteo.com",
        "criteo.net",
        "pubmatic.com",
        "rubiconproject.com",
        "openx.net",
        "adnxs.com",
        "quantserve.com",
        "scorecardresearch.com",
        "media.net",
    }
)

PARSER_VERSION = 2

# Whole-host network rules only: ``||ads.example^``, ``||ads.example^$third-party``
# or ``||ads.example$script``.  Path-scoped rules (``||cdn.example/lib.js``),
# wildcard tails and cosmetic rules are intentionally skipped: this prototype
# blocks at hostname granularity, and treating a path rule as a host block
# would wrongly break shared CDNs (jsdelivr, googleapis, ...).
_DOMAIN_RULE_RE = re.compile(
    r"^\|\|([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?:\^)?(?:\$.*)?$"
)


@dataclass
class FilterSet:
    domains: set[str] = field(default_factory=set)
    updated_at: float = 0.0
    downloaded: bool = False

    def is_blocked(self, url: str) -> bool:
        host = _host_of(url)
        if not host:
            return False
        return self._host_matches(host)

    def _host_matches(self, host: str) -> bool:
        parts = host.split(".")
        for index in range(len(parts)):
            candidate = ".".join(parts[index:])
            if candidate in self.domains:
                return True
        return False


def _host_of(url: str) -> str:
    match = re.match(r"^[a-z][a-z0-9+.-]*://([^/:?#]+)", url or "", re.I)
    if not match:
        return ""
    return match.group(1).lower().rstrip(".")


def parse_domain_rules(text: str) -> set[str]:
    domains: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "[", "#", "@@")):
            continue
        # Cosmetic rules are not network rules.
        if "##" in line or "#@#" in line or "#?#" in line:
            continue
        match = _DOMAIN_RULE_RE.match(line)
        if not match:
            continue
        options = line.split("$", 1)[1] if "$" in line else ""
        # Site-scoped exceptions/overrides, CSP header filters and badfilter
        # rules are not needed for this prototype; skipping them avoids
        # blocking an entire host for one site only.
        if (
            "domain=" in options
            or "badfilter" in options
            or "csp=" in options
            or "redirect=" in options
        ):
            continue
        domain = match.group(1).lower().strip(".")
        if "." not in domain:
            continue
        domains.add(domain)
    return domains


def filter_cache_paths(cache_dir: Path) -> list[Path]:
    return [cache_dir / name for name, _url in FILTER_URLS]


def load_filters(cache_dir: Path, *, download: bool = True) -> FilterSet:
    """Load cached ad filters, refreshing them when stale and online."""

    cache_dir = Path(cache_dir)
    domains_path = cache_dir / "domains.json"
    result = FilterSet()
    result.domains.update(SEED_DOMAINS)

    meta_path = cache_dir / "meta.json"
    meta: dict = {}
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}

    list_files = filter_cache_paths(cache_dir)
    have_cache = all(path.is_file() for path in list_files)
    fresh = (
        have_cache
        and meta.get("parser_version") == PARSER_VERSION
        and time.time() - float(meta.get("updated_at") or 0) < FILTER_TTL_SECONDS
    )

    loaded_cache = False
    if have_cache and domains_path.is_file() and meta.get("parser_version") == PARSER_VERSION:
        try:
            cached = json.loads(domains_path.read_text(encoding="utf-8"))
            if isinstance(cached, list):
                result.domains.update(str(item) for item in cached if item)
                result.updated_at = float(meta.get("updated_at") or 0)
                result.downloaded = True
                loaded_cache = True
        except (OSError, ValueError):
            pass
    if have_cache and not loaded_cache:
        try:
            for path in list_files:
                result.domains.update(parse_domain_rules(path.read_text(encoding="utf-8")))
            result.updated_at = float(meta.get("updated_at") or 0)
            result.downloaded = True
        except OSError:
            pass

    if download and not fresh:
        downloaded_domains: set[str] = set()
        ok = True
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            with httpx.Client(
                timeout=15.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}
            ) as client:
                for name, url in FILTER_URLS:
                    response = client.get(url)
                    response.raise_for_status()
                    text = response.text
                    if len(text) < 1000:
                        raise ValueError("Filter list looks empty")
                    (cache_dir / name).write_text(text, encoding="utf-8")
                    downloaded_domains.update(parse_domain_rules(text))
        except Exception:
            ok = False
        if ok and downloaded_domains:
            now = time.time()
            result.domains.update(downloaded_domains)
            result.updated_at = now
            result.downloaded = True
            try:
                domains_path.write_text(
                    json.dumps(sorted(downloaded_domains)), encoding="utf-8"
                )
                meta_path.write_text(
                    json.dumps(
                        {
                            "updated_at": now,
                            "parser_version": PARSER_VERSION,
                            "sources": [u for _, u in FILTER_URLS],
                        }
                    ),
                    encoding="utf-8",
                )
            except OSError:
                pass
    return result
