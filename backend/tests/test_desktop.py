"""Offline tests for the desktop-product features: model catalog, onboarding,
update checking helpers, in-app Ollama start and bundled static UI serving."""

from __future__ import annotations

import pytest

from app import models as model_catalog
from app import config, ollama_service, updates


@pytest.fixture(autouse=True)
def _reset_update_cache():
    updates.clear_update_cache()
    yield
    updates.clear_update_cache()


# ---------------------------------------------------------------------------
# Version comparison + checksum parsing
# ---------------------------------------------------------------------------


def test_version_comparison():
    assert updates.parse_version("v1.1.0") == ((1, 1, 0), None)
    assert updates.parse_version("1.2") == ((1, 2), None)
    assert updates.parse_version("not-a-version") is None
    assert updates.parse_version("") is None

    assert updates.is_newer_version("v1.1.1", "1.1.0") is True
    assert updates.is_newer_version("1.2.0", "1.1.9") is True
    assert updates.is_newer_version("1.1.0", "1.1.0") is False
    assert updates.is_newer_version("v1.0.9", "1.1.0") is False
    assert updates.is_newer_version("1.1.0", "1.1") is False
    assert updates.is_newer_version("1.1.0-beta.1", "1.1.0") is False
    assert updates.is_newer_version("1.1.0", "1.1.0-beta.1") is True
    assert updates.is_newer_version("1.10.0", "1.9.9") is True
    assert updates.is_newer_version("garbage", "1.1.0") is False


def test_parse_checksums():
    digest_a = "a" * 64
    digest_b = "b" * 64
    text = f"{digest_a}  AnimeTracker-Setup.exe\n{digest_b} *other-file.bin\n\n# comment\n"
    parsed = updates._parse_checksums(text)
    assert parsed["animetracker-setup.exe"] == digest_a
    assert parsed["other-file.bin"] == digest_b
    assert updates._parse_checksums(f"{digest_b}\n")["*"] == digest_b


# ---------------------------------------------------------------------------
# Model catalog + onboarding
# ---------------------------------------------------------------------------


def _fake_tags(installed: list[str]):
    async def fetch_tags():
        return {
            "online": True,
            "models": [{"name": name} for name in installed],
            "error": None,
        }

    return fetch_tags


def test_catalog_lists_three_models_and_install_state(client, monkeypatch):
    monkeypatch.setattr(model_catalog.ollama_client, "fetch_tags", _fake_tags(["qwen3.5:4b", "custom:7b"]))
    monkeypatch.setattr(
        model_catalog,
        "detect_hardware",
        lambda: {"gpu_name": "Test GPU", "vram_gb": 8.0, "ram_gb": 16.0, "recommended_tier": "medium", "detected": True},
    )

    body = client.get("/api/models/catalog").json()
    assert body["ollama_online"] is True
    assert body["onboarding_complete"] is False
    assert [item["model"] for item in body["models"]] == ["qwen3.5:4b", "qwen3.5:9b", "gemma4:12b"]
    assert [item["tier"] for item in body["models"]] == ["Small", "Medium", "Large"]
    assert [item["installed"] for item in body["models"]] == [True, False, False]
    assert body["other_installed"] == ["custom:7b"]
    assert body["hardware"]["recommended_tier"] == "medium"
    assert body["active_pull"] is None


def test_catalog_offline_marks_installed_unknown(client, monkeypatch):
    async def offline_tags():
        return {"online": False, "models": [], "error": "Ollama is offline."}

    monkeypatch.setattr(model_catalog.ollama_client, "fetch_tags", offline_tags)
    body = client.get("/api/models/catalog").json()
    assert body["ollama_online"] is False
    assert [item["installed"] for item in body["models"]] == [None, None, None]


def test_onboarding_complete_saves_choice_and_flag(client, monkeypatch):
    monkeypatch.setattr(model_catalog.ollama_client, "fetch_tags", _fake_tags(["qwen3.5:4b"]))

    response = client.post(
        "/api/onboarding/complete",
        json={"default_model": "qwen3.5:4b", "num_ctx": 16384},
    )
    assert response.status_code == 200, response.text
    assert response.json()["onboarding_complete"] is True
    assert response.json()["settings"]["default_model"] == "qwen3.5:4b"
    assert response.json()["settings"]["num_ctx"] == 16384

    settings = client.get("/api/settings").json()
    assert settings == {
        "default_model": "qwen3.5:4b",
        "num_ctx": 16384,
        "keep_alive": "5m",
        "ui_theme": "editorial",
        "romance_category": False,
        "separate_media_rankings": False,
    }
    catalog = client.get("/api/models/catalog").json()
    assert catalog["onboarding_complete"] is True

    bad = client.post("/api/onboarding/complete", json={"num_ctx": 999999})
    assert bad.status_code == 422


def test_model_pull_rejects_unknown_and_reports_offline(client, monkeypatch):
    unknown = client.post("/api/models/pull", json={"model": "not-a-real-model"})
    assert unknown.status_code == 422
    assert "catalog" in unknown.json()["error"].lower()

    monkeypatch.setattr("app.config.OLLAMA_URL", "http://127.0.0.1:9")
    response = client.post("/api/models/pull", json={"model": "qwen3.5:4b"})
    assert response.status_code == 200
    events = [line for line in response.text.splitlines() if line.strip()]
    assert any('"code": "ollama_offline"' in line or '"code":"ollama_offline"' in line for line in events)
    assert model_catalog.active_pull() is None


def test_concurrent_pull_is_rejected(client, monkeypatch):
    monkeypatch.setattr(model_catalog, "_active_pull", "qwen3.5:9b")
    response = client.post("/api/models/pull", json={"model": "qwen3.5:4b"})
    assert response.status_code == 409
    assert response.json()["code"] == "pull_in_progress"


# ---------------------------------------------------------------------------
# Hardware recommendation heuristics
# ---------------------------------------------------------------------------


def test_recommend_tier():
    assert model_catalog._recommend_tier(4.0, 16.0) == "small"
    assert model_catalog._recommend_tier(8.0, 16.0) == "medium"
    assert model_catalog._recommend_tier(12.0, 32.0) == "large"
    assert model_catalog._recommend_tier(None, 16.0) == "small"
    assert model_catalog._recommend_tier(None, 64.0) == "medium"
    assert model_catalog._recommend_tier(None, None) is None


# ---------------------------------------------------------------------------
# Update check + dismissal
# ---------------------------------------------------------------------------


def _fake_release(tag: str):
    return {
        "tag_name": tag,
        "name": f"Anime Tracker {tag}",
        "body": "## What's new\n- Shiny things",
        "html_url": f"https://github.com/Kerveros156/anime-tracker/releases/tag/{tag}",
        "published_at": "2026-12-30T10:00:00Z",
        "assets": [
            {
                "name": "AnimeTracker-Setup.exe",
                "size": 12345678,
                "browser_download_url": "https://example.invalid/AnimeTracker-Setup.exe",
                "digest": "sha256:" + "c" * 64,
            },
            {
                "name": "SHA256SUMS.txt",
                "size": 80,
                "browser_download_url": "https://example.invalid/SHA256SUMS.txt",
            },
        ],
    }


def test_update_check_reports_newer_release_and_dismissal(client, monkeypatch):
    major, minor, patch = (int(part) for part in config.APP_VERSION.split("."))
    next_version = f"{major}.{minor}.{patch + 1}"

    async def fake_fetch():
        return _fake_release(f"v{next_version}"), None, updates.CHECK_TTL

    monkeypatch.setattr(updates, "_fetch_latest_release", fake_fetch)
    body = client.get("/api/updates/check?force=true").json()
    assert body["current_version"] == config.APP_VERSION
    assert body["latest_version"] == next_version
    assert body["update_available"] is True
    assert body["asset_name"] == "AnimeTracker-Setup.exe"
    assert body["asset_sha256"] == "c" * 64
    assert body["checksums_url"] == "https://example.invalid/SHA256SUMS.txt"
    assert "Shiny things" in body["release_notes"]
    assert body["dismissed"] is False
    assert body["can_self_update"] is False

    dismissed = client.post("/api/updates/dismiss", json={"version": next_version})
    assert dismissed.status_code == 200

    again = client.get("/api/updates/check").json()
    assert again["dismissed"] is True
    assert again["dismissed_version"] == next_version


def test_update_check_ignores_same_or_older_release(client, monkeypatch):
    async def fake_fetch():
        return _fake_release("v1.1.0"), None, updates.CHECK_TTL

    monkeypatch.setattr(updates, "_fetch_latest_release", fake_fetch)
    body = client.get("/api/updates/check?force=true").json()
    assert body["latest_version"] == "1.1.0"
    assert body["update_available"] is False


def test_release_notes_use_standard_bullet_lines_without_install_footer():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    notes_path = root / "release-notes" / f"v{config.APP_VERSION}.md"
    assert notes_path.exists(), "curated patch notes are required for the current version"
    lines = [line for line in notes_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines
    assert all(re.match(r"^- (?:fixed|added) \S", line) for line in lines), lines
    workflow = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "release-notes" in workflow
    assert "Install (Windows)" not in workflow
    assert "SHA-256:" not in workflow


def test_update_check_handles_no_release_and_errors(client, monkeypatch):
    async def no_release():
        return {"__no_release__": True}, None, updates.CHECK_TTL

    monkeypatch.setattr(updates, "_fetch_latest_release", no_release)
    body = client.get("/api/updates/check?force=true").json()
    assert body["update_available"] is False
    assert body["latest_version"] is None
    assert body["error"] is None

    async def failing():
        return None, "Couldn't reach GitHub to check for updates.", updates.ERROR_TTL

    monkeypatch.setattr(updates, "_fetch_latest_release", failing)
    body = client.get("/api/updates/check?force=true").json()
    assert body["update_available"] is False
    assert "Couldn't reach GitHub" in body["error"]


def test_update_install_requires_desktop_mode(client, monkeypatch):
    monkeypatch.delenv("ANIME_TRACKER_ALLOW_SELF_UPDATE", raising=False)
    response = client.post("/api/updates/install", json={})
    assert response.status_code == 200
    text = response.text
    assert "self_update_unavailable" in text


# ---------------------------------------------------------------------------
# Ollama auto-start (no launch when missing)
# ---------------------------------------------------------------------------


def test_ollama_start_without_install_reports_friendly_error(client, monkeypatch):
    async def offline(timeout=2.0):
        return False

    async def online(timeout=2.0):
        return True

    monkeypatch.setattr(ollama_service, "is_online", offline)
    monkeypatch.setattr(ollama_service, "find_ollama", lambda: {"app": "", "cli": ""})
    response = client.post("/api/ollama/start")
    assert response.status_code == 200
    body = response.json()
    assert body["online"] is False
    assert body["started"] is False
    assert "install" in body["error"].lower()

    monkeypatch.setattr(ollama_service, "is_online", online)
    body = client.post("/api/ollama/start").json()
    assert body == {"online": True, "started": False, "error": None}


# ---------------------------------------------------------------------------
# Bundled static UI serving
# ---------------------------------------------------------------------------


def test_static_ui_serving_and_spa_fallback(client, tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>Anime Tracker UI</body></html>", encoding="utf-8")
    (dist / "assets" / "app-abc123.js").write_text("console.log('ok')", encoding="utf-8")
    monkeypatch.setenv("ANIME_TRACKER_STATIC_DIR", str(dist))

    root = client.get("/")
    assert root.status_code == 200
    assert "Anime Tracker UI" in root.text
    assert root.headers["cache-control"] == "no-cache"

    asset = client.get("/assets/app-abc123.js")
    assert asset.status_code == 200
    assert "immutable" in asset.headers["cache-control"]

    # Unknown client-side routes fall back to the SPA shell.
    spa = client.get("/library/anything")
    assert spa.status_code == 200
    assert "Anime Tracker UI" in spa.text

    missing = client.get("/assets/missing.js")
    assert missing.status_code == 404

    api_missing = client.get("/api/definitely-not-a-route")
    assert api_missing.status_code == 404
    assert api_missing.json()["detail"]["code"] == "not_found"

    traversal = client.get("/..%2f..%2fetc%2fpasswd")
    assert traversal.status_code == 404
