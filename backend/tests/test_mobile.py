"""Offline tests for the optional phone tracking API and extension protocol."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import entries, mobile, tracking

WEEB_SERIES_KEY = "01J76XY7E9FNDZ1DBBM6PBJPFK"
WEEB_SERIES_URL = f"https://weebcentral.com/series/{WEEB_SERIES_KEY}"
ANIME_KEY = "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
ANIME_SERIES_URL = f"https://animepahe.pw/anime/{ANIME_KEY}"


class FakeProcess:
    def __init__(self, cmd, **kwargs):
        self.cmd = cmd
        self.kwargs = kwargs
        self.terminated = False
        self.killed = False

    def poll(self):
        return 0 if (self.terminated or self.killed) else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


@pytest.fixture()
def mobile_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("ANIME_TRACKER_DATA_DIR", str(data_dir))
    monkeypatch.setattr(tracking, "browser_available", lambda: True)
    spawned: list[FakeProcess] = []

    def fake_spawn(session_id, api_base):
        proc = FakeProcess([session_id, api_base])
        spawned.append(proc)
        return proc

    monkeypatch.setattr(tracking, "_spawn_browser", fake_spawn)
    # Metadata lookups are explicitly opted into by the tests that need them;
    # everything else stays offline and deterministic.
    monkeypatch.setattr(mobile, "_lookup_anilist_media", lambda title, media_type: None)
    with mobile._ANILIST_STATE_LOCK:
        mobile._ANILIST_LOOKUP_FAILED.clear()
    tracking.reset_runtime_for_tests()
    with mobile._LOCK:
        mobile._SESSIONS.clear()
        mobile._TAB_CONTEXT.clear()
        mobile._RATE_LIMITS.clear()
        mobile._LAST_ERROR = None
    yield {"data_dir": data_dir, "spawned": spawned}
    mobile._wait_for_anilist_enrichment(5.0)
    tracking.reset_runtime_for_tests()
    with mobile._ANILIST_STATE_LOCK:
        mobile._ANILIST_LOOKUP_FAILED.clear()
    with mobile._LOCK:
        mobile._SESSIONS.clear()
        mobile._TAB_CONTEXT.clear()
        mobile._RATE_LIMITS.clear()
        mobile._LAST_ERROR = None


@pytest.fixture()
def mobile_client(mobile_env):
    with TestClient(mobile.create_mobile_app(), base_url="http://127.0.0.1:8765") as client:
        yield client


def add_entry(client, title, media_type="MANGA", **extra):
    response = client.post(
        "/api/entries", json={"title": title, "media_type": media_type, **extra}
    )
    assert response.status_code == 201, response.text
    return response.json()


def enable_tracking(client):
    response = client.post("/api/tracking/feature", json={"action": "enable"})
    assert response.status_code == 200, response.text
    return response.json()


def enable_mobile(client, monkeypatch):
    """Enable phone tracking without binding a real TCP port."""

    enable_tracking(client)
    monkeypatch.setattr(
        mobile,
        "start_listener",
        lambda **kwargs: {"running": True, "host": "0.0.0.0", "port": 8765, "error": None},
    )
    monkeypatch.setattr(mobile, "stop_listener", lambda: None)
    monkeypatch.setattr(mobile, "_listener_running", lambda: True)
    response = client.post("/api/tracking/mobile/feature", json={"action": "enable"})
    assert response.status_code == 200, response.text
    return response.json()


def create_code(client):
    response = client.post("/api/tracking/mobile/pairing")
    assert response.status_code == 200, response.text
    return response.json()


def pair(mobile_client, code, name="Test phone"):
    response = mobile_client.post(
        "/api/mobile/v1/pair", json={"code": code, "device_name": name}
    )
    assert response.status_code == 200, response.text
    return response.json()


def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def new_event_id():
    return str(uuid.uuid4())


def observe(
    mobile_client,
    token,
    *,
    event_id=None,
    tab_id="tab-1",
    href,
    facts,
    seq=0,
    title="",
    visibility="visible",
    snapshots=None,
    epochs=None,
    reader=None,
):
    payload_facts = dict(facts or {})
    if reader is not None:
        # The extension keeps reader state inside facts so it rides along with
        # top-frame observations.
        payload_facts["reader"] = reader
    payload = {
        "event_id": event_id or new_event_id(),
        "tab_id": tab_id,
        "seq": seq,
        "href": href,
        "title": title,
        "visibility": visibility,
        "facts": payload_facts,
        "snapshots": snapshots or [],
        "epochs": epochs or {},
    }
    response = mobile_client.post(
        "/api/mobile/v1/observe", json=payload, headers=auth_headers(token)
    )
    return response, payload


def action(mobile_client, token, *, action_id, value=None, tab_id="tab-1", epochs=None, event_id=None):
    payload = {
        "event_id": event_id or new_event_id(),
        "tab_id": tab_id,
        "seq": 0,
        "action": action_id,
        "value": value,
        "epochs": epochs or {},
    }
    response = mobile_client.post(
        "/api/mobile/v1/action", json=payload, headers=auth_headers(token)
    )
    return response


def weeb_chapter_facts(number=1, title="One Piece", key=WEEB_SERIES_KEY):
    return {
        "pageUnit": {
            "number": number,
            "label": f"Chapter {number}",
            "seriesKey": key,
            "seriesUrl": f"https://weebcentral.com/series/{key}",
            "seriesTitle": title,
        }
    }


def weeb_chapter_url(chapter_id="CH0001"):
    return f"https://weebcentral.com/chapters/{chapter_id}"


def anime_play_facts(number=1, title="Show", key=ANIME_KEY):
    return {
        "pageUnit": {
            "number": number,
            "label": f"Episode {number}",
            "seriesKey": key,
            "seriesUrl": f"https://animepahe.pw/anime/{key}",
            "seriesTitle": title,
        }
    }


def set_entry_seasons(entry_id, seasons):
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        conn.execute(
            "UPDATE media_entries SET seasons = ?, total_units = ? WHERE id = ?",
            (json.dumps(seasons), sum(int(row["episodes"]) for row in seasons), int(entry_id)),
        )


def make_season(anilist_id, title, episodes, progress, *, format="TV", year=2020):
    return {
        "anilist_id": anilist_id,
        "title": title,
        "format": format,
        "episodes": episodes,
        "latest_aired_unit": episodes,
        "season_year": year,
        "status": "FINISHED",
        "progress": progress,
        "completed": progress >= episodes,
    }


# ---------------------------------------------------------------------------
# Security gates / pairing / device lifecycle
# ---------------------------------------------------------------------------


def test_host_origin_and_auth_gates(mobile_client, mobile_env):
    bad_host = mobile_client.get("/api/mobile/v1/health", headers={"Host": "evil.example.com"})
    assert bad_host.status_code == 403
    assert bad_host.json()["detail"]["code"] == "mobile_bad_host"

    bad_origin = mobile_client.get(
        "/api/mobile/v1/health", headers={"Origin": "https://evil.example.com"}
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["detail"]["code"] == "mobile_bad_origin"

    ok = mobile_client.get("/api/mobile/v1/health")
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    assert ok.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in ok.headers

    ext_origin = mobile_client.get(
        "/api/mobile/v1/health", headers={"Origin": "moz-extension://abc-def"}
    )
    assert ext_origin.status_code == 200

    no_token = mobile_client.post(
        "/api/mobile/v1/observe",
        json={"event_id": new_event_id(), "tab_id": "t", "href": "https://weebcentral.com/"},
    )
    assert no_token.status_code == 401
    assert no_token.json()["detail"]["code"] == "mobile_unauthorized"

    big = mobile_client.post(
        "/api/mobile/v1/pair",
        content=b"{" + b" " * (mobile.MAX_BODY_BYTES + 10) + b"}",
        headers={"Content-Type": "application/json"},
    )
    assert big.status_code == 413


def test_pairing_is_one_time_expiring_and_tokens_are_hashed(client, mobile_client, mobile_env, monkeypatch):
    status = enable_mobile(client, monkeypatch)
    assert status["enabled"] is True
    assert status["running"] is True
    assert status["urls"]

    pairing = create_code(client)
    code = pairing["code"]
    assert len(code) == 9 and code[4] == "-"
    assert mobile.PAIRING_TTL_SECONDS == 600

    # Only hashes are stored for both the one-time code and the issued token.
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        pairing_rows = conn.execute("SELECT code_hash FROM mobile_pairing_codes").fetchall()
        assert pairing_rows and pairing_rows[0][0] != code
        assert pairing_rows[0][0] == mobile._sha256(mobile._normalize_pairing_code(code))

    wrong = mobile_client.post("/api/mobile/v1/pair", json={"code": "AAAA-BBBB"})
    assert wrong.status_code == 401

    paired = pair(mobile_client, code, "Pixel 9")
    token = paired["token"]
    device_id = paired["device_id"]
    assert paired["device_name"] == "Pixel 9"

    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        device_row = conn.execute(
            "SELECT token_hash FROM mobile_devices WHERE id = ?", (device_id,)
        ).fetchone()
        assert device_row and device_row[0] != token
        assert device_row[0] == mobile._sha256(token)

    reused = mobile_client.post("/api/mobile/v1/pair", json={"code": code})
    assert reused.status_code == 401

    expired = create_code(client)
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        conn.execute(
            "UPDATE mobile_pairing_codes SET expires_at = '2000-01-01T00:00:00+00:00' WHERE used_at IS NULL"
        )
    expired_res = mobile_client.post("/api/mobile/v1/pair", json={"code": expired["code"]})
    assert expired_res.status_code == 401

    status_res = mobile_client.get("/api/mobile/v1/status", headers=auth_headers(token))
    assert status_res.status_code == 200
    assert status_res.json()["device"]["name"] == "Pixel 9"

    desktop_status = client.get("/api/tracking/mobile").json()
    assert [item["id"] for item in desktop_status["devices"]] == [device_id]

    revoked = client.delete(f"/api/tracking/mobile/devices/{device_id}")
    assert revoked.status_code == 200
    assert revoked.json()["devices"] == []

    after_revoke = mobile_client.get("/api/mobile/v1/status", headers=auth_headers(token))
    assert after_revoke.status_code == 401

    missing = client.delete(f"/api/tracking/mobile/devices/{device_id}")
    assert missing.status_code == 404


def test_cross_device_event_id_conflict(client, mobile_client, mobile_env, monkeypatch):
    enable_mobile(client, monkeypatch)
    token_a = pair(mobile_client, create_code(client)["code"], "Phone A")["token"]
    token_b = pair(mobile_client, create_code(client)["code"], "Phone B")["token"]

    event_id = new_event_id()
    res_a, _ = observe(
        mobile_client,
        token_a,
        event_id=event_id,
        href="https://weebcentral.com/",
        facts={},
    )
    assert res_a.status_code == 200

    payload = {
        "event_id": event_id,
        "tab_id": "tab-2",
        "seq": 0,
        "href": "https://weebcentral.com/",
        "title": "",
        "visibility": "visible",
        "facts": {},
        "snapshots": [],
        "epochs": {},
    }
    res_b = mobile_client.post(
        "/api/mobile/v1/observe", json=payload, headers=auth_headers(token_b)
    )
    assert res_b.status_code == 409
    assert res_b.json()["detail"]["code"] == "mobile_event_conflict"


# ---------------------------------------------------------------------------
# Observation, progress, dedupe, undo epoch
# ---------------------------------------------------------------------------


def test_manga_observe_confirm_forward_only_dedupe_and_manual_mark(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    other = add_entry(client, "Berserk", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]

    # First confident match opens a provisional link and asks for confirmation
    # before saving it or applying progress.
    first_res, first_payload = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert first_res.status_code == 200
    first = first_res.json()
    assert first["tracked"] is True
    assert first["entry_id"] == entry["id"]
    assert first["linked"] is False and first["link_pending"] is True
    assert first["overlay"]["title"] == "Is this the right series?"
    assert entries.get_entry(entry["id"])["progress"] == 0

    rejected = action(mobile_client, token, action_id="reject_candidate").json()
    assert rejected["tracked"] is False
    assert rejected["overlay"]["title"] == "Pick the right title"

    # Re-observing the rejected page offers the picker (with the candidate
    # excluded from the list), not the same confident prompt.
    picker_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    picker = picker_res.json()
    assert picker["tracked"] is False
    assert picker["overlay"]["title"] == "Which list title is this?"
    assert picker["overlay"]["actions"][0]["id"] == "choose_entry"
    assert picker["overlay"]["actions"][0]["value"] == other["id"]

    chosen = action(
        mobile_client, token, action_id="choose_entry", value=other["id"]
    ).json()
    assert chosen["tracked"] is True
    assert chosen["linked"] is True
    assert chosen["entry_id"] == other["id"]
    assert entries.get_entry(other["id"])["progress"] == 0

    # Reaching the end of the chapter advances progress.
    done_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    assert done_res.json()["entry"]["progress"] == 1

    # Retrying the exact same event id returns the cached response and does
    # not log a second event for that observation.
    retry = mobile_client.post(
        "/api/mobile/v1/observe", json=first_payload, headers=auth_headers(token)
    )
    assert retry.status_code == 200
    assert retry.json() == first
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM tracking_events WHERE action = 'progress'"
            ).fetchone()[0]
            == 1
        )

    # Forward only: reading chapter 1 again or an earlier chapter does not undo
    # progress 1, and reading chapter 2 advances to 2.
    prev, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH2"),
        facts=weeb_chapter_facts(2),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert prev.json()["entry"]["progress"] == 1
    # The chapter is already on screen; manual mark reports the current unit.
    manual = action(mobile_client, token, action_id="manual_mark").json()
    assert manual["ok"] is True
    assert manual["entry"]["progress"] == 2
    assert "Chapter 2" in manual["entry"]["current_label"]

    # Older/earlier observations cannot lower progress.
    earlier, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    assert earlier.json()["entry"]["progress"] == 2
    assert entries.get_entry(other["id"])["progress"] == 2
    assert entries.get_entry(entry["id"])["progress"] == 0


def test_explicit_next_unit_action_returns_navigation(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    units = [
        {"url": weeb_chapter_url("CH1"), "number": 1, "label": "Chapter 1"},
        {"url": weeb_chapter_url("CH2"), "number": 2, "label": "Chapter 2"},
    ]
    series_res, _ = observe(
        mobile_client,
        token,
        href=WEEB_SERIES_URL,
        facts={
            "series": {"key": WEEB_SERIES_KEY, "url": WEEB_SERIES_URL, "title": "One Piece"},
            "unitsBusy": False,
            "units": units,
        },
    )
    assert series_res.json()["link_pending"] is True
    confirmed = action(mobile_client, token, action_id="confirm_candidate").json()
    assert confirmed["linked"] is True

    done_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    done = done_res.json()
    assert done["entry"]["progress"] == 1
    assert done["navigate"] is None
    assert done["overlay"]["actions"][0]["id"] == "next_unit"
    next_value = done["overlay"]["actions"][0]["value"]

    nxt = action(
        mobile_client, token, action_id="next_unit", value=next_value
    ).json()
    assert nxt["ok"] is True
    assert nxt["navigate"] == weeb_chapter_url("CH2")


def test_mobile_library_lists_entries_and_launches_target_unit(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    unlinked = add_entry(client, "Unlinked Manga", "MANGA", total_units=12, cover_image="https://example.com/cover.jpg")
    entry = add_entry(client, "One Piece", "MANGA", progress=1, total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]

    assert mobile_client.get("/api/mobile/v1/library").status_code == 401
    listed = mobile_client.get("/api/mobile/v1/library", headers=auth_headers(token))
    assert listed.status_code == 200, listed.text
    payload = listed.json()
    assert payload["ok"] is True and payload["count"] == 2
    by_id = {item["id"]: item for item in payload["entries"]}
    assert by_id[entry["id"]]["next_label"] == "Chapter 2"
    assert by_id[entry["id"]]["progress_label"] == "1/100"
    assert by_id[entry["id"]]["linked"] is False
    assert by_id[entry["id"]]["next_url"].startswith("https://weebcentral.com/search?text=")
    assert by_id[unlinked["id"]]["next_label"] == "Chapter 1"
    assert by_id[unlinked["id"]]["cover_url"] == "https://example.com/cover.jpg"

    tracking.upsert_link(entry["id"], tracking.MANGA_SOURCE, WEEB_SERIES_URL, "One Piece")
    listed = mobile_client.get("/api/mobile/v1/library", headers=auth_headers(token)).json()
    item = next(row for row in listed["entries"] if row["id"] == entry["id"])
    assert item["linked"] is True
    assert item["next_url"] == WEEB_SERIES_URL + "#at-launch=1"

    units = [
        {"url": weeb_chapter_url("CH1"), "number": 1, "label": "Chapter 1"},
        {"url": weeb_chapter_url("CH2"), "number": 2, "label": "Chapter 2"},
    ]
    launched_res, _ = observe(
        mobile_client,
        token,
        href=item["next_url"],
        facts={
            "series": {"key": WEEB_SERIES_KEY, "url": WEEB_SERIES_URL, "title": "One Piece"},
            "unitsBusy": False,
            "units": units,
        },
    )
    launched = launched_res.json()
    assert launched["ok"] is True
    assert launched["tracked"] is True
    assert launched["entry_id"] == entry["id"]
    assert launched["navigate"] == weeb_chapter_url("CH2")
    assert launched["entry"]["progress"] == 1

    # The redirect lands on the unit page; it must not keep redirecting to
    # the same/next unit on subsequent observations.
    unit_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH2"),
        facts=weeb_chapter_facts(2),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    unit = unit_res.json()
    assert unit["ok"] is True
    assert unit["tracked"] is True
    assert unit["navigate"] is None


def test_android_update_metadata_and_apk_download(
    client, mobile_client, mobile_env, monkeypatch, tmp_path
):
    enable_mobile(client, monkeypatch)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    apk = tmp_path / "app-debug.apk"
    apk_bytes = b"fake android apk payload"
    apk.write_bytes(apk_bytes)
    sidecar = apk.with_suffix(".json")
    sidecar.write_text(
        json.dumps(
            {
                "version_code": 220000001,
                "version_name": "0.2.20270102.1530",
                "size": len(apk_bytes),
                "sha256": hashlib.sha256(apk_bytes).hexdigest(),
                "built_at": "2027-01-02T15:30:00Z",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ANIME_TRACKER_ANDROID_APK", str(apk))

    assert mobile_client.get("/api/mobile/v1/android/latest").status_code == 401
    assert mobile_client.get("/api/mobile/v1/android/app.apk").status_code == 401

    latest_res = mobile_client.get(
        "/api/mobile/v1/android/latest", headers=auth_headers(token)
    )
    assert latest_res.status_code == 200, latest_res.text
    latest = latest_res.json()
    assert latest["available"] is True
    assert latest["version_code"] == 220000001
    assert latest["version_name"] == "0.2.20270102.1530"
    assert latest["size"] == len(apk_bytes)
    assert latest["sha256"] == hashlib.sha256(apk_bytes).hexdigest()
    assert latest["apk_url"].startswith("/api/mobile/v1/android/app.apk")

    apk_res = mobile_client.get(latest["apk_url"], headers=auth_headers(token))
    assert apk_res.status_code == 200
    assert apk_res.content == apk_bytes
    assert apk_res.headers["content-type"].startswith(
        "application/vnd.android.package-archive"
    )
    assert apk_res.headers.get("x-update-version-code") == "220000001"

    resumed = mobile_client.get(
        latest["apk_url"],
        headers={**auth_headers(token), "Range": "bytes=5-"},
    )
    assert resumed.status_code == 206
    assert resumed.content == apk_bytes[5:]

    sidecar.unlink()
    missing = mobile_client.get(
        "/api/mobile/v1/android/latest", headers=auth_headers(token)
    ).json()
    assert missing["available"] is False


def test_unmatched_series_can_be_added_as_new_entry_and_tracked(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "NEWMANGAKEY0000000000000000"
    title = "Brand New Manga"
    chapter_url = weeb_chapter_url("NEWCH1")

    first_res, _ = observe(
        mobile_client,
        token,
        href=chapter_url,
        facts=weeb_chapter_facts(1, title=title, key=key),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    first = first_res.json()
    assert first["tracked"] is False
    assert first["overlay"]["title"] == "Which list title is this?"
    action_ids = [item["id"] for item in first["overlay"]["actions"]]
    assert "add_entry" in action_ids
    assert any("new manga" in item["label"].lower() for item in first["overlay"]["actions"])

    added = action(mobile_client, token, action_id="add_entry").json()
    assert added["ok"] is True
    assert added["tracked"] is True
    assert added["linked"] is True
    new_entry = entries.get_entry(added["entry_id"])
    assert new_entry["title"] == title
    assert new_entry["media_type"] == "MANGA"
    assert new_entry["progress"] == 0
    link = tracking.get_link(new_entry["id"])
    assert link is not None and link["source"] == "weebcentral"
    assert link["series_key"] == key

    done_res, _ = observe(
        mobile_client,
        token,
        href=chapter_url,
        facts=weeb_chapter_facts(1, title=title, key=key),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    done = done_res.json()
    assert done["tracked"] is True
    assert done["entry_id"] == new_entry["id"]
    assert done["entry"]["progress"] == 1


def test_unmatched_only_series_offers_add_new_action(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    # No list entries at all -> the "not in your list" overlay still lets the
    # phone add the series straight from the site page.
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "SOLONEWMANGA000000000000000"
    res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("SOLO1"),
        facts=weeb_chapter_facts(4, title="Solo Manga", key=key),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    payload = res.json()
    assert payload["tracked"] is False
    assert payload["overlay"]["title"] == "Not in your list yet"
    assert payload["overlay"]["actions"][0]["id"] == "add_entry"
    added = action(mobile_client, token, action_id="add_entry").json()
    assert added["ok"] is True and added["linked"] is True
    created = entries.get_entry(added["entry_id"])
    assert created["title"] == "Solo Manga"
    assert created["media_type"] == "MANGA"


def test_add_entry_stores_cover_latest_chapter_and_site_status(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "SOLORAGNAROK000000000000000"
    title = "Solo Leveling: Ragnarok"
    chapter_url = weeb_chapter_url("SOLO6")
    facts = weeb_chapter_facts(6, title=title, key=key)
    facts["seriesMeta"] = {
        "cover": "https://cdn.example.test/covers/solo-ragnarok.jpg",
        "latestUnit": 57,
        "status": "RELEASING",
    }
    res, _ = observe(
        mobile_client,
        token,
        href=chapter_url,
        facts=facts,
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, action_id="add_entry").json()
    assert added["ok"] is True and added["linked"] is True
    created = entries.get_entry(added["entry_id"])
    assert created["title"] == title
    assert created["cover_image"] == "https://cdn.example.test/covers/solo-ragnarok.jpg"
    assert created["latest_aired_unit"] == 57
    assert created["total_units"] is None
    assert created["status"] == "RELEASING"
    assert created["progress"] == 0

    done_res, _ = observe(
        mobile_client,
        token,
        href=chapter_url,
        facts=facts,
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    done = done_res.json()
    assert done["entry"]["progress"] == 6
    assert done["entry"]["total_units"] is None
    assert entries.get_entry(added["entry_id"])["latest_aired_unit"] == 57


def test_add_entry_falls_back_to_units_and_enriches_linked_entry(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "UNITFALLBACK000000000000000"
    series_url = f"https://weebcentral.com/series/{key}"
    facts = {
        "series": {"key": key, "url": series_url, "title": "Units Manga"},
        "unitsBusy": False,
        "units": [
            {"url": weeb_chapter_url("U1"), "number": 1, "label": "Chapter 1"},
            {"url": weeb_chapter_url("U2"), "number": 2, "label": "Chapter 2"},
            {"url": weeb_chapter_url("U65"), "number": 6.5, "label": "Chapter 6.5"},
            {"url": weeb_chapter_url("U7"), "number": 7, "label": "Chapter 7"},
        ],
    }
    res, _ = observe(mobile_client, token, href=series_url, facts=facts)
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, action_id="add_entry").json()
    created = entries.get_entry(added["entry_id"])
    assert created["latest_aired_unit"] == 7
    assert created["total_units"] is None

    # An existing linked entry missing cover art/chapter info is filled from
    # later site metadata without lowering a higher known chapter count.
    existing = add_entry(client, "Old Manga", "MANGA", total_units=None)
    old_key = "OLDMOBILEENTRY0000000000000"
    old_series_url = f"https://weebcentral.com/series/{old_key}"
    first_res, _ = observe(
        mobile_client,
        token,
        tab_id="tab-old",
        href=old_series_url,
        facts={
            "series": {"key": old_key, "url": old_series_url, "title": "Old Manga"},
            "unitsBusy": False,
            "units": [],
        },
    )
    assert first_res.json()["overlay"]["title"] == "Is this the right series?"
    action(mobile_client, token, tab_id="tab-old", action_id="confirm_candidate")

    meta_facts = {
        "series": {"key": old_key, "url": old_series_url, "title": "Old Manga"},
        "seriesMeta": {
            "cover": "https://cdn.example.test/covers/old-manga.jpg",
            "latestUnit": 42,
            "status": "RELEASING",
        },
        "units": [],
    }
    observe(mobile_client, token, tab_id="tab-old", href=old_series_url, facts=meta_facts)
    enriched = entries.get_entry(existing["id"])
    assert enriched["cover_image"] == "https://cdn.example.test/covers/old-manga.jpg"
    assert enriched["latest_aired_unit"] == 42
    assert enriched["status"] == "RELEASING"

    lower_facts = dict(meta_facts)
    lower_facts["seriesMeta"] = {
        "cover": "https://cdn.example.test/covers/other.jpg",
        "latestUnit": 40,
    }
    observe(mobile_client, token, tab_id="tab-old", href=old_series_url, facts=lower_facts)
    still = entries.get_entry(existing["id"])
    assert still["cover_image"] == "https://cdn.example.test/covers/old-manga.jpg"
    assert still["latest_aired_unit"] == 42


def test_anime_cover_uses_working_cdn_and_repairs_legacy_entries(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "8d62c4ccc28ccfe08c5d124c5882be14"
    title = "More than a Married Couple, but Not Lovers."
    play_url = f"https://animepahe.pw/play/{key}/ep4"
    facts = anime_play_facts(4, title=title, key=key)
    facts["seriesMeta"] = {
        "cover": "https://i.animepahe.pw/uploads/posters/32f/poster.webp",
        "latestUnit": 12,
        "status": "FINISHED",
    }
    res, _ = observe(mobile_client, token, href=play_url, facts=facts)
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, action_id="add_entry").json()
    created = entries.get_entry(added["entry_id"])
    assert created["media_type"] == "ANIME"
    assert created["cover_image"] == "https://i.animepahe.com/uploads/posters/32f/poster.webp"
    assert created["latest_aired_unit"] == 12
    assert created["status"] == "FINISHED"

    # Entries saved by older builds with a dead poster host are repaired on
    # the next linked observation even if only the stored URL needs fixing.
    legacy = add_entry(
        client,
        "Legacy Anime",
        "ANIME",
        cover_image="https://i.animepahe.pw/uploads/posters/old/legacy.webp",
        latest_aired_unit=12,
        status="FINISHED",
    )
    legacy_key = "11111111-2222-3333-4444-555555555555"
    legacy_url = f"https://animepahe.pw/anime/{legacy_key}"
    first_res, _ = observe(
        mobile_client,
        token,
        tab_id="tab-legacy",
        href=legacy_url,
        facts={
            "series": {"key": legacy_key, "url": legacy_url, "title": "Legacy Anime"},
            "unitsBusy": False,
            "units": [],
        },
    )
    assert first_res.json()["overlay"]["title"] == "Is this the right series?"
    action(mobile_client, token, tab_id="tab-legacy", action_id="confirm_candidate")
    observe(
        mobile_client,
        token,
        tab_id="tab-legacy",
        href=legacy_url,
        facts={
            "series": {"key": legacy_key, "url": legacy_url, "title": "Legacy Anime"},
            "seriesMeta": {},
            "units": [],
        },
    )
    repaired = entries.get_entry(legacy["id"])
    assert repaired["cover_image"] == "https://i.animepahe.com/uploads/posters/old/legacy.webp"


def test_undo_epoch_rejects_stale_queued_observation(client, mobile_client, mobile_env, monkeypatch):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    # Confirm the link first with a non-completing page.
    setup_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert setup_res.json()["link_pending"] is True
    confirmed = action(mobile_client, token, action_id="confirm_candidate").json()
    assert confirmed["linked"] is True

    first, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    first_data = first.json()
    assert first_data["entry"]["progress"] == 1
    assert first_data["entry_epoch"] == 0
    event_id = first_data["entry"]["id"]

    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        progress_event = conn.execute(
            "SELECT id FROM tracking_events WHERE entry_id = ? AND action = 'progress'",
            (entry["id"],),
        ).fetchone()[0]
    undo = client.post(f"/api/tracking/events/{progress_event}/undo")
    assert undo.status_code == 200, undo.text
    assert entries.get_entry(entry["id"])["progress"] == 0
    assert tracking.progress_epoch(entry["id"]) == 1

    # A queued completion captured before the undo carries epoch 0 and must not
    # reapply progress.
    stale_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
        epochs={str(entry["id"]): 0},
    )
    stale = stale_res.json()
    assert stale["stale"] is True
    assert stale["entry_epoch"] == 1
    assert stale["entry"]["progress"] == 0
    assert entries.get_entry(entry["id"])["progress"] == 0

    # Manual mark with a stale epoch is refused with an explanatory overlay.
    stale_mark = action(
        mobile_client,
        token,
        action_id="manual_mark",
        epochs={str(entry["id"]): 0},
    ).json()
    assert stale_mark["stale"] is True
    assert stale_mark["overlay"]["title"] == "Progress changed"
    assert entries.get_entry(entry["id"])["progress"] == 0

    # A fresh observation with the current epoch can apply the progress again.
    fresh_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
        epochs={str(entry["id"]): 1},
    )
    fresh = fresh_res.json()
    assert fresh["stale"] is False
    assert fresh["entry"]["progress"] == 1


def test_manga_requires_reaching_chapter_end(client, mobile_client, mobile_env, monkeypatch):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    setup_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH5"),
        facts=weeb_chapter_facts(5),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    setup = setup_res.json()
    assert setup["link_pending"] is True
    action(mobile_client, token, action_id="confirm_candidate")

    # Opening/reading the start or middle of a chapter must not count.
    for scrolled, at_end in [(False, False), (False, True), (True, False)]:
        res, _ = observe(
            mobile_client,
            token,
            href=weeb_chapter_url("CH5"),
            facts=weeb_chapter_facts(5),
            reader={
                "available": True,
                "ready": True,
                "atEnd": at_end,
                "scrolled": scrolled,
                "mode": "strip",
            },
        )
        assert res.json()["entry"]["progress"] == 0
    assert entries.get_entry(entry["id"])["progress"] == 0

    # Reaching the end after scrolling marks chapter 5.
    end_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH5"),
        facts=weeb_chapter_facts(5),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    end = end_res.json()
    assert end["entry"]["progress"] == 5
    assert end["entry"]["completed"] is True


def test_manga_short_chapter_waits_for_extensions_dwell_before_marking(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    setup_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert setup_res.json()["link_pending"] is True
    action(mobile_client, token, action_id="confirm_candidate")

    # A short chapter reports atEnd immediately, but the client marks dwelled
    # only after the reader stayed at the end for long enough.
    not_dwelled_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={
            "available": True,
            "ready": True,
            "atEnd": True,
            "scrolled": False,
            "dwelled": False,
            "short": True,
            "mode": "strip",
        },
    )
    assert not_dwelled_res.json()["entry"]["progress"] == 0

    dwelled_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={
            "available": True,
            "ready": True,
            "atEnd": True,
            "scrolled": False,
            "dwelled": True,
            "short": True,
            "mode": "strip",
        },
    )
    assert dwelled_res.json()["entry"]["progress"] == 1
    assert entries.get_entry(entry["id"])["progress"] == 1


def test_undo_after_coalesced_progress_jump_steps_back_one(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", progress=3, total_units=24)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    setup_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH24"),
        facts=weeb_chapter_facts(24),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert setup_res.json()["link_pending"] is True
    confirmed = action(mobile_client, token, action_id="confirm_candidate").json()
    assert confirmed["linked"] is True

    # One coalesced observation carries "finished through chapter 24".
    done_res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH24"),
        facts=weeb_chapter_facts(24),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    done = done_res.json()
    assert done["entry"]["progress"] == 24
    assert done["entry"]["user_completed"] is True

    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        progress_event = conn.execute(
            "SELECT id, previous_progress, new_progress FROM tracking_events "
            "WHERE entry_id = ? AND action = 'progress' ORDER BY id DESC LIMIT 1",
            (entry["id"],),
        ).fetchone()
    assert progress_event[1] == 3
    assert progress_event[2] == 24

    # Undo decrements one unit (24 -> 23) instead of jumping back to 3.
    undo = client.post(f"/api/tracking/events/{progress_event[0]}/undo")
    assert undo.status_code == 200, undo.text
    updated = entries.get_entry(entry["id"])
    assert updated["progress"] == 23
    assert updated["user_completed"] is False
    assert tracking.progress_epoch(entry["id"]) == 1


def test_anime_video_progress_and_season_absolute_numbering(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    seasons = [
        make_season(9001, "Show", 12, 0, year=2020),
        make_season(9002, "Show Season 2", 12, 0, year=2022),
    ]
    entry = add_entry(client, "Show", "ANIME", progress=0, total_units=24)
    set_entry_seasons(entry["id"], seasons)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    season2_key = "b2c3d4e5-f6a7-8901-bcde-f12345678901"
    season2_url = f"https://animepahe.pw/anime/{season2_key}"
    # Absolute AnimePahe numbering continuing across seasons: episodes 13-24.
    units = [
        {
            "url": f"https://animepahe.pw/play/{season2_key}/ep{n}",
            "number": n,
            "label": f"Episode {n}",
        }
        for n in range(13, 25)
    ]
    series_res, _ = observe(
        mobile_client,
        token,
        href=season2_url,
        facts={
            "series": {"key": season2_key, "url": season2_url, "title": "Show Season 2"},
            "unitsBusy": False,
            "units": units,
        },
    )
    series = series_res.json()
    assert series["tracked"] is True
    assert series["link_pending"] is True
    assert series["season_title"] == "Show Season 2"
    confirmed = action(mobile_client, token, action_id="confirm_candidate").json()
    assert confirmed["linked"] is True

    # Episode 13 on that season page is local episode 1 / global episode 13.
    play_url = f"https://animepahe.pw/play/{season2_key}/ep13"
    not_done, _ = observe(
        mobile_client,
        token,
        href=play_url,
        facts=anime_play_facts(13, "Show Season 2", season2_key),
        snapshots=[
            {
                "frameId": "2",
                "href": "https://player.example/embed",
                "videos": [{"duration": 100, "currentTime": 20, "ended": False, "paused": False}],
            }
        ],
    )
    nd = not_done.json()
    assert nd["entry"]["progress"] == 0
    assert nd["entry"]["current_unit"] == 13
    assert nd["entry"]["current_global"] == 13
    assert nd["current_unit"]["label"].startswith("Episode 1")
    assert "Show Season 2" in nd["current_unit"]["label"]

    done, _ = observe(
        mobile_client,
        token,
        href=play_url,
        facts=anime_play_facts(13, "Show Season 2", season2_key),
        snapshots=[
            {
                "frameId": "2",
                "href": "https://player.example/embed",
                "videos": [{"duration": 100, "currentTime": 100, "ended": True, "paused": True}],
            }
        ],
    )
    data = done.json()
    assert data["entry"]["progress"] == 13
    assert data["entry"]["completed"] is True
    assert entries.get_entry(entry["id"])["progress"] == 13


def test_multi_season_row_absolute_page_offset(client, mobile_client, mobile_env, monkeypatch):
    """A page listing absolute numbers across several season rows maps locally."""

    enable_mobile(client, monkeypatch)
    seasons = [
        make_season(9101, "Show", 12, 0, year=2020),
        make_season(9102, "Show Season 2", 12, 0, year=2022),
    ]
    entry = add_entry(client, "Show", "ANIME", progress=12, total_units=24)
    set_entry_seasons(entry["id"], seasons)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "c3d4e5f6-a7b8-9012-cdef-123456789012"
    url = f"https://animepahe.pw/anime/{key}"
    # Site lists 26-37 for the second season while the row offset is 12.
    units = [
        {
            "url": f"https://animepahe.pw/play/{key}/ep{n}",
            "number": n,
            "label": f"Episode {n}",
        }
        for n in range(26, 38)
    ]
    res, _ = observe(
        mobile_client,
        token,
        href=url,
        facts={
            "series": {"key": key, "url": url, "title": "Show Season 2"},
            "unitsBusy": False,
            "units": units,
        },
    )
    assert res.json()["link_pending"] is True
    action(mobile_client, token, action_id="confirm_candidate")
    res, _ = observe(
        mobile_client,
        token,
        href=url,
        facts={
            "series": {"key": key, "url": url, "title": "Show Season 2"},
            "unitsBusy": False,
            "units": units,
        },
    )
    assert res.json()["entry"]["progress"] == 12

    # Episode 26 on the site is local episode 1 of season 2, global 13.
    done, _ = observe(
        mobile_client,
        token,
        href=f"https://animepahe.pw/play/{key}/ep26",
        facts=anime_play_facts(26, "Show Season 2", key),
        snapshots=[
            {"videos": [{"duration": 60, "currentTime": 60, "ended": True, "paused": True}]}
        ],
    )
    data = done.json()
    assert data["entry"]["current_unit"] == 26
    assert data["entry"]["current_global"] == 13
    assert data["current_unit"]["label"].startswith("Episode 1")
    assert data["entry"]["progress"] == 13
    assert entries.get_entry(entry["id"])["progress"] == 13


def test_uninstall_removes_mobile_pairing_devices_events_and_epochs_but_keeps_list(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    entry = add_entry(client, "One Piece", "MANGA", total_units=100)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert res.json()["tracked"] is True
    action(mobile_client, token, action_id="confirm_candidate")
    res, _ = observe(
        mobile_client,
        token,
        href=weeb_chapter_url("CH1"),
        facts=weeb_chapter_facts(1),
        reader={"available": True, "ready": True, "atEnd": True, "scrolled": True, "mode": "strip"},
    )
    assert res.json()["entry"]["progress"] == 1
    # Trigger an epoch row.
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO tracking_progress_epochs (entry_id, epoch) VALUES (?, 2)",
            (entry["id"],),
        )
        assert conn.execute("SELECT COUNT(*) FROM mobile_events").fetchone()[0] >= 1

    removed = client.post("/api/tracking/feature", json={"action": "uninstall"})
    assert removed.status_code == 200, removed.text

    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        for table in (
            "mobile_devices",
            "mobile_pairing_codes",
            "mobile_events",
            "tracking_progress_epochs",
        ):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
    assert mobile.mobile_status()["devices"] == []
    assert mobile.mobile_status()["preference_enabled"] is False
    kept = entries.get_entry(entry["id"])
    assert kept["title"] == "One Piece"
    assert kept["progress"] == 1
    assert mobile.authenticate_token(token) is None


def test_device_heartbeat_is_throttled_and_cleanup_prunes_old_events(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    token = pair(mobile_client, create_code(client)["code"])["token"]
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(seconds=10)).isoformat(timespec="seconds")
    old = (now - timedelta(seconds=180)).isoformat(timespec="seconds")
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        conn.execute("UPDATE mobile_devices SET last_seen_at = ?", (recent,))
    assert mobile.authenticate_token(token)["last_seen_at"] == recent
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        stored = conn.execute("SELECT last_seen_at FROM mobile_devices").fetchone()[0]
        assert stored == recent
        conn.execute("UPDATE mobile_devices SET last_seen_at = ?", (old,))
        stale_time = (now - timedelta(days=8)).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO mobile_events (event_id, device_id, response_json, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("old-event", "device", "{}", stale_time),
        )
    refreshed = mobile.authenticate_token(token)
    assert refreshed["last_seen_at"] != old
    with mobile._LOCK:
        mobile._EVENT_CLEANUP_STATE["stores"] = 199
        mobile._EVENT_CLEANUP_STATE["at"] = time.monotonic()
    mobile._maybe_cleanup_old_events()
    with sqlite3.connect(os.environ["TRACKER_DB_PATH"]) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM mobile_events WHERE event_id = ?", ("old-event",)
        ).fetchone()[0]
    assert remaining == 0


def test_real_listener_starts_and_stops(mobile_env):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    started = mobile.start_listener(host="127.0.0.1", port=port)
    try:
        assert started["running"] is True, started
        response = httpx.get(f"http://127.0.0.1:{port}/api/mobile/v1/health", timeout=5.0)
        assert response.status_code == 200
        assert response.json()["ok"] is True
        blocked = httpx.get(
            f"http://127.0.0.1:{port}/api/mobile/v1/health",
            headers={"Host": "public.example.com"},
            timeout=5.0,
        )
        assert blocked.status_code == 403
    finally:
        mobile.stop_listener()
    assert mobile._listener_running() is False


def _fake_romance_metadata():
    return {
        ("Fuufu Ijou, Koibito Miman.", "MANGA"): {
            "anilist_id": 105011,
            "title": "Fuufu Ijou, Koibito Miman.",
            "media_type": "MANGA",
            "genres": ["Comedy", "Drama", "Ecchi", "Romance"],
            "cover_image": "https://s4.anilist.co/file/anilistcdn/media/manga/cover/fuufu.jpg",
            "status": "RELEASING",
            "total_units": None,
            "latest_aired_unit": 90,
            "seasons": [],
            "season_ids": [105011],
            "next_release": {"kind": "chapter", "date": "2027-01-05"},
        },
        ("More than a Married Couple, but Not Lovers.", "ANIME"): {
            "anilist_id": 141949,
            "title": "More than a Married Couple, but Not Lovers.",
            "media_type": "ANIME",
            "genres": ["Comedy", "Drama", "Ecchi", "Romance"],
            "cover_image": "https://s4.anilist.co/file/anilistcdn/media/anime/cover/married.jpg",
            "status": "FINISHED",
            "total_units": 12,
            "latest_aired_unit": 12,
            "seasons": [],
            "season_ids": [141949],
            "next_release": None,
        },
    }


def test_mobile_added_entries_get_anilist_metadata_and_romance_category(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    table = _fake_romance_metadata()
    monkeypatch.setattr(
        mobile,
        "_lookup_anilist_media",
        lambda title, media_type: table.get((title, media_type)),
    )
    set_split = client.put("/api/settings", json={"romance_category": True})
    assert set_split.status_code == 200, set_split.text
    token = pair(mobile_client, create_code(client)["code"])["token"]

    # Manga added straight from a WeebCentral chapter page.
    manga_title = "Fuufu Ijou, Koibito Miman."
    manga_key = "ROMANCEMANGA000000000000000"
    manga_url = weeb_chapter_url("ROMCH1")
    res, _ = observe(
        mobile_client,
        token,
        href=manga_url,
        facts=weeb_chapter_facts(1, title=manga_title, key=manga_key),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, action_id="add_entry").json()
    assert added["ok"] is True
    manga = entries.get_entry(added["entry_id"])
    assert manga["media_type"] == "MANGA"
    assert manga["anilist_id"] == 105011
    assert "Romance" in manga["genres"]
    assert manga["category"] == "ROMANCE"
    assert manga["cover_image"] == table[(manga_title, "MANGA")]["cover_image"]
    assert manga["latest_aired_unit"] == 90
    assert manga["status"] == "RELEASING"

    # Anime added straight from an AnimePahe play page.
    anime_title = "More than a Married Couple, but Not Lovers."
    anime_key = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
    anime_url = f"https://animepahe.pw/play/{anime_key}/ep1"
    res, _ = observe(
        mobile_client,
        token,
        tab_id="tab-anime",
        href=anime_url,
        facts=anime_play_facts(1, title=anime_title, key=anime_key),
    )
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, tab_id="tab-anime", action_id="add_entry").json()
    assert added["ok"] is True
    anime = entries.get_entry(added["entry_id"])
    assert anime["media_type"] == "ANIME"
    assert anime["anilist_id"] == 141949
    assert "Romance" in anime["genres"]
    assert anime["category"] == "ROMANCE"
    assert anime["cover_image"] == table[(anime_title, "ANIME")]["cover_image"]
    assert anime["total_units"] == 12
    assert anime["latest_aired_unit"] == 12
    assert anime["status"] == "FINISHED"

    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert {item["title"] for item in romance} == {manga_title, anime_title}
    non_romance = client.get("/api/entries?media_type=NON_ROMANCE").json()
    assert non_romance == []


def test_existing_genreless_mobile_entry_is_repaired_on_observation(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    table = _fake_romance_metadata()
    monkeypatch.setattr(
        mobile,
        "_lookup_anilist_media",
        lambda title, media_type: table.get((title, media_type)),
    )
    assert client.put("/api/settings", json={"romance_category": True}).status_code == 200

    title = "Fuufu Ijou, Koibito Miman."
    site_cover = "https://temp.compsci88.com/cover/fallback/fuufu.jpg"
    existing = add_entry(
        client,
        title,
        "MANGA",
        progress=5,
        total_units=None,
        latest_aired_unit=81,
        status="RELEASING",
        cover_image=site_cover,
    )
    assert existing["genres"] == []
    assert existing["category"] == "NON_ROMANCE"

    token = pair(mobile_client, create_code(client)["code"])["token"]
    key = "OLDFUUFUENTRY000000000000000"
    series_url = f"https://weebcentral.com/series/{key}"
    first, _ = observe(
        mobile_client,
        token,
        href=series_url,
        facts={
            "series": {"key": key, "url": series_url, "title": title},
            "unitsBusy": False,
            "units": [],
        },
    )
    assert first.json()["overlay"]["title"] == "Is this the right series?"
    confirmed = action(mobile_client, token, action_id="confirm_candidate").json()
    assert confirmed["linked"] is True

    observe(
        mobile_client,
        token,
        href=weeb_chapter_url("OLDCH6"),
        facts=weeb_chapter_facts(6, title=title, key=key),
        reader={"available": True, "ready": True, "atEnd": False, "scrolled": False, "mode": "strip"},
    )
    mobile._wait_for_anilist_enrichment(3.0)
    repaired = entries.get_entry(existing["id"])
    assert repaired["anilist_id"] == 105011
    assert "Romance" in repaired["genres"]
    assert repaired["category"] == "ROMANCE"
    assert repaired["title"] == title
    assert repaired["cover_image"] == site_cover
    assert repaired["progress"] == 5
    assert repaired["latest_aired_unit"] == 90
    assert repaired["status"] == "RELEASING"
    assert repaired["romance_override"] is None

    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [item["title"] for item in romance] == [title]


def test_lookup_requires_exact_anilist_title_match_and_groups_anime(client, monkeypatch):
    calls = []

    async def fake_search(query, media_type, *, per_page=20):
        calls.append((query, media_type, per_page))
        if media_type == "MANGA":
            return {
                "results": [
                    {
                        "anilist_id": 1,
                        "title": "One Piece Film: Red",
                        "media_type": "MANGA",
                        "format": "MANGA",
                        "genres": ["Action"],
                    }
                ]
            }
        return {
            "results": [
                {
                    "anilist_id": 21,
                    "title": "One Piece",
                    "media_type": "ANIME",
                    "format": "TV",
                    "genres": ["Action", "Adventure"],
                }
            ]
        }

    async def fake_fetch(anilist_id):
        assert anilist_id == 21
        return {
            "anilist_id": 21,
            "title": "One Piece",
            "media_type": "ANIME",
            "format": "TV",
            "genres": ["Action", "Adventure", "Comedy"],
            "total_units": 1100,
            "latest_aired_unit": 1100,
            "status": "RELEASING",
        }

    monkeypatch.setattr(mobile.anilist, "search_anilist", fake_search)
    monkeypatch.setattr(mobile.anilist, "fetch_media_for_entry", fake_fetch)

    # Prefix-only match must not assign genres/category.
    assert mobile._lookup_anilist_media("One Piece", "MANGA") is None
    grouped = mobile._lookup_anilist_media("One Piece", "ANIME")
    assert grouped is not None
    assert grouped["anilist_id"] == 21
    assert grouped["total_units"] == 1100
    assert "Comedy" in grouped["genres"]
    assert calls[0][1] == "MANGA" and calls[1][1] == "ANIME"


def test_site_title_cleanup_strips_page_suffixes_without_breaking_real_titles():
    assert (
        tracking._clean_site_title(
            "Watch More than a Married Couple, but Not Lovers. - 1 Online",
            tracking.ANIME_SOURCE,
        )
        == "More than a Married Couple, but Not Lovers."
    )
    assert (
        tracking._clean_site_title("Foo Episode 12 Online", tracking.ANIME_SOURCE)
        == "Foo"
    )
    assert (
        tracking._clean_site_title("Foo | AnimePahe", tracking.ANIME_SOURCE) == "Foo"
    )
    assert (
        tracking._clean_site_title("Read or Die", tracking.MANGA_SOURCE)
        == "Read or Die"
    )
    assert (
        tracking._clean_site_title("Foo - Chapter 12 Online", tracking.MANGA_SOURCE)
        == "Foo"
    )
    assert tracking._clean_site_title("Mob Psycho 100", tracking.ANIME_SOURCE) == "Mob Psycho 100"
    assert tracking._clean_site_title("86 - Eighty Six", tracking.ANIME_SOURCE) == "86 - Eighty Six"


def test_mobile_add_entry_cleans_noisy_page_title_and_fills_metadata(
    client, mobile_client, mobile_env, monkeypatch
):
    enable_mobile(client, monkeypatch)
    table = _fake_romance_metadata()
    monkeypatch.setattr(
        mobile,
        "_lookup_anilist_media",
        lambda title, media_type: table.get((title, media_type)),
    )
    assert client.put("/api/settings", json={"romance_category": True}).status_code == 200
    token = pair(mobile_client, create_code(client)["code"])["token"]

    clean_title = "More than a Married Couple, but Not Lovers."
    anime_key = "cccccccc-dddd-eeee-ffff-000000000000"
    anime_url = f"https://animepahe.pw/play/{anime_key}/ep1"
    # Simulate an older extension build sending the raw page title.
    res, _ = observe(
        mobile_client,
        token,
        href=anime_url,
        facts=anime_play_facts(
            1,
            title="Watch More than a Married Couple, but Not Lovers. - 1 Online",
            key=anime_key,
        ),
    )
    assert res.json()["overlay"]["title"] == "Not in your list yet"
    added = action(mobile_client, token, action_id="add_entry").json()
    assert added["ok"] is True
    entry = entries.get_entry(added["entry_id"])
    assert entry["title"] == clean_title
    assert entry["anilist_id"] == 141949
    assert "Romance" in entry["genres"]
    assert entry["category"] == "ROMANCE"
    assert entry["cover_image"] == table[(clean_title, "ANIME")]["cover_image"]
    assert entry["total_units"] == 12
    assert entry["latest_aired_unit"] == 12
    romance = client.get("/api/entries?media_type=ROMANCE").json()
    assert [item["title"] for item in romance] == [clean_title]


def test_startup_repair_cleans_dirty_title_and_enriches_linked_entry(
    client, mobile_env, monkeypatch
):
    table = _fake_romance_metadata()
    monkeypatch.setattr(
        mobile,
        "_lookup_anilist_media",
        lambda title, media_type: table.get((title, media_type)),
    )
    assert client.put("/api/settings", json={"romance_category": True}).status_code == 200

    dirty_title = "Watch More than a Married Couple, but Not Lovers. - 1 Online"
    entry = add_entry(
        client,
        dirty_title,
        "ANIME",
        progress=1,
        cover_image=None,
        status="FINISHED",
    )
    assert entry["genres"] == []
    # Even if the tracking link was removed (for example after uninstalling
    # and re-enabling phone tracking), startup repair still fixes the entry.
    assert tracking.repair_dirty_entry_titles() == 1
    repaired = entries.get_entry(entry["id"])
    assert repaired["title"] == "More than a Married Couple, but Not Lovers."
    assert mobile.schedule_startup_metadata_repair() >= 1
    mobile._wait_for_anilist_enrichment(3.0)
    repaired = entries.get_entry(entry["id"])
    assert repaired["title"] == "More than a Married Couple, but Not Lovers."
    assert repaired["anilist_id"] == 141949
    assert "Romance" in repaired["genres"]
    assert repaired["category"] == "ROMANCE"
    assert repaired["cover_image"] == table[(repaired["title"], "ANIME")]["cover_image"]
    assert repaired["total_units"] == 12
    assert repaired["progress"] == 1
    assert repaired["status"] == "FINISHED"
    assert [item["title"] for item in client.get("/api/entries?media_type=ROMANCE").json()] == [
        "More than a Married Couple, but Not Lovers."
    ]
