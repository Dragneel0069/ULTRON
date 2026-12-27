"""Tier 4 E2E tests: Full end-to-end operator/researcher scenarios + Android Manifest, APK, and Gradle verification."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from tests.e2e_android.conftest import warm_up_eurusd_replay

REPO_ROOT = Path(__file__).resolve().parents[2]
ANDROID_DIR = REPO_ROOT / "apps" / "android"
MANIFEST_PATH = ANDROID_DIR / "app" / "src" / "main" / "AndroidManifest.xml"
APK_PATH = ANDROID_DIR / "dist" / "ultron-android.apk"


def _gradle_cmd() -> list[str]:
    gradlew = ANDROID_DIR / "gradlew"
    if gradlew.exists():
        return [str(gradlew), "--no-daemon", "--max-workers=1", "--offline", "--console=plain"]
    sys_gradle = shutil.which("gradle") or "/usr/share/gradle/bin/gradle"
    return [sys_gradle, "--no-daemon", "--max-workers=1", "--offline", "--console=plain"]


# ---------------------------------------------------------------------------
# Real-World Operator & Researcher E2E Scenarios
# ---------------------------------------------------------------------------


def test_t4_full_mobile_operator_trading_day_lifecycle(e2e_client: TestClient) -> None:
    """End-to-end mobile operator session without login: market -> intel -> AI -> order -> close -> journal -> PDF."""
    assert e2e_client.get("/api/v1/health/ready").json()["status"] == "ready"
    assert e2e_client.get("/api/v1/broker/status").json()["active_broker"] == "paper"

    bars = e2e_client.get("/api/v1/market/bars?symbol=XAUUSD&timeframe=1h&limit=50")
    assert bars.status_code == 200 and bars.json()["count"] == 50
    reg = e2e_client.get("/api/v1/intelligence/regime?symbol=XAUUSD")
    assert reg.status_code == 200 and len(reg.json()["regime_probabilities"]) == 10
    cal = e2e_client.get("/api/v1/calendar/events?as_of_utc=2026-12-18T12:00:00Z")
    assert cal.status_code == 200 and cal.json()["count"] >= 1

    ai = e2e_client.post("/api/v1/agents/run", json={"symbol": "EURUSD", "timeframe": "1h"})
    assert ai.status_code == 200 and ai.json()["completed"] is True

    sig = e2e_client.post("/api/v1/signals/evaluate", json={"symbols": ["EURUSD"], "timeframe": "1h"})
    assert sig.status_code == 200 and len(sig.json()["signals"]) >= 1

    close_p = warm_up_eurusd_replay(e2e_client)
    order = e2e_client.post(
        "/api/v1/orders",
        json={
            "client_order_id": "t4-op-day-1",
            "symbol": "EURUSD",
            "side": "BUY",
            "requested_lots": 0.05,
            "stop_loss": round(close_p - 0.0030, 5),
            "take_profit": round(close_p + 0.0060, 5),
        },
    )
    assert order.status_code == 200 and order.json()["order"]["status"] == "FILLED"

    positions = e2e_client.get("/api/v1/positions?status=OPEN").json()["positions"]
    assert len(positions) >= 1
    assert e2e_client.post(f"/api/v1/positions/{positions[0]['position_id']}/close", json={}).status_code == 200

    j = e2e_client.post(
        "/api/v1/journal",
        json={"symbol": "EURUSD", "title": "T4 Day Summary", "body": "Executed & closed cleanly"},
    )
    assert j.status_code == 200

    pdf = e2e_client.get("/api/v1/reports/export?format=pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-1.4")
    assert pdf.content.rstrip().endswith(b"%%EOF")


def test_t4_full_research_to_champion_governance_lifecycle(e2e_client: TestClient) -> None:
    """End-to-end researcher lifecycle: backtest -> sweep -> self-improvement -> shadow -> promote -> rollback."""
    bt = e2e_client.post(
        "/api/v1/backtests",
        json={"strategy_ids": ["ts_momentum"], "symbols": ["EURUSD"], "bars_limit": 100},
    )
    assert bt.status_code == 200

    sw = e2e_client.post(
        "/api/v1/experiments/sweep",
        json={"name": "t4_sweep", "strategy_id": "ma_trend_following", "symbol": "EURUSD", "n_trials": 2, "bars_limit": 100},
    )
    assert sw.status_code == 200

    sie = e2e_client.post(
        "/api/v1/experiments/self-improvement/run",
        json={"strategy_id": "ts_momentum", "symbol": "EURUSD", "bars_limit": 120},
    )
    assert sie.status_code == 200

    ver = e2e_client.post(
        "/api/v1/registry/versions",
        json={
            "strategy_id": "ts_momentum",
            "version": "2.0.0-t4",
            "config_json": {"lookback": 14},
            "dataset_provenance": {"dataset_id": "fixture_EURUSD_1h"},
            "validation_metrics": {"oos_sharpe": 1.35},
        },
    )
    assert ver.status_code == 200
    ver_obj = ver.json()["version"]
    vid = ver_obj["version_id"]
    assert any(k.endswith("sha256") and len(str(v)) == 64 for k, v in ver_obj.items())

    assert e2e_client.post(
        "/api/v1/shadow/step",
        json={"strategy_id": "ts_momentum", "version_id": vid, "symbols": ["EURUSD"], "bars_limit": 100},
    ).status_code == 200

    for nxt in (
        "RESEARCH_ONLY",
        "BACKTESTED",
        "VALIDATED",
        "PAPER_CANDIDATE",
        "SHADOW_ACTIVE",
        "PENDING_APPROVAL",
        "APPROVED",
        "LIVE_CHAMPION",
    ):
        tr = e2e_client.post(
            f"/api/v1/registry/versions/{vid}/transition",
            json={"target_state": nxt},
        )
        assert tr.status_code == 200
        assert tr.json()["version"]["state"] == nxt

    assert e2e_client.get(f"/api/v1/registry/versions/{vid}/approvals").json()["count"] >= 8
    rb = e2e_client.post(
        f"/api/v1/registry/versions/{vid}/rollback",
        json={"rationale": "T4 governance rollback"},
    )
    assert rb.status_code == 200 and rb.json()["version"]["state"] == "APPROVED"


# ---------------------------------------------------------------------------
# Android Manifest, APK, and Gradle Verification
# ---------------------------------------------------------------------------


def test_t4_android_manifest_has_launcher_internet_and_no_login_wall() -> None:
    """AndroidManifest.xml declares INTERNET, ACCESS_NETWORK_STATE, cleartext/netsec, exported MAIN/LAUNCHER, and no login wall."""
    assert MANIFEST_PATH.is_file(), f"Missing AndroidManifest.xml at {MANIFEST_PATH}"
    tree = ET.parse(MANIFEST_PATH)
    root = tree.getroot()
    android_ns = "{http://schemas.android.com/apk/res/android}"

    permissions = {
        elem.attrib.get(f"{android_ns}name")
        for elem in root.findall("uses-permission")
    }
    assert "android.permission.INTERNET" in permissions
    assert "android.permission.ACCESS_NETWORK_STATE" in permissions

    app_elem = root.find("application")
    assert app_elem is not None
    assert (
        app_elem.attrib.get(f"{android_ns}usesCleartextTraffic") == "true"
        or f"{android_ns}networkSecurityConfig" in app_elem.attrib
    )
    launcher_activities: list[tuple[str, str | None]] = []
    for act in app_elem.findall("activity"):
        name = act.attrib.get(f"{android_ns}name", "")
        exported = act.attrib.get(f"{android_ns}exported")
        for intent_filter in act.findall("intent-filter"):
            actions = {a.attrib.get(f"{android_ns}name") for a in intent_filter.findall("action")}
            cats = {c.attrib.get(f"{android_ns}name") for c in intent_filter.findall("category")}
            if (
                "android.intent.action.MAIN" in actions
                and "android.intent.category.LAUNCHER" in cats
            ):
                launcher_activities.append((name, exported))

    assert len(launcher_activities) == 1, f"Expected 1 launcher activity, found {launcher_activities}"
    assert launcher_activities[0][1] == "true"
    assert "login" not in launcher_activities[0][0].lower()
    assert "auth" not in launcher_activities[0][0].lower()


def test_t4_android_apk_artifact_exists_and_is_valid_zip_with_dex(e2e_client: TestClient) -> None:
    """apps/android/dist/ultron-android.apk is valid, signed, has resources.arsc & dex, and matches API download SHA-256."""
    assert APK_PATH.is_file(), f"Missing installable APK at {APK_PATH}"
    apk_bytes = APK_PATH.read_bytes()
    assert len(apk_bytes) > 100_000
    with zipfile.ZipFile(APK_PATH) as zf:
        assert zf.testzip() is None
        names = set(zf.namelist())
        assert "AndroidManifest.xml" in names
        assert "resources.arsc" in names
        assert any(n.endswith(".dex") for n in names)
        has_v1_sig = any(
            n.startswith("META-INF/") and n.endswith((".SF", ".RSA", ".DSA", ".EC"))
            for n in names
        )
        has_v2_sig_block = b"APK Sig Block 42" in apk_bytes
        assert has_v1_sig or has_v2_sig_block, "APK is neither v1-signed nor v2/v3-signed"

    apksigners = sorted(Path("/opt/android-sdk/build-tools").glob("*/apksigner"))
    if apksigners:
        verify_res = subprocess.run(
            [str(apksigners[-1]), "verify", str(APK_PATH)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert verify_res.returncode == 0, f"apksigner verify failed: {verify_res.stderr}"

    dl = e2e_client.get("/api/v1/downloads/android.apk")
    assert dl.status_code == 200
    assert hashlib.sha256(dl.content).hexdigest() == hashlib.sha256(apk_bytes).hexdigest()


def test_t4_android_gradle_unit_tests_pass() -> None:
    """Gradle testDebugUnitTest executes and produces non-empty JUnit XML test results."""
    res = subprocess.run(
        [*_gradle_cmd(), "testDebugUnitTest"],
        cwd=ANDROID_DIR,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert res.returncode == 0, f"Gradle testDebugUnitTest failed:\n{res.stdout}\n{res.stderr}"
    results_dir = ANDROID_DIR / "app" / "build" / "test-results" / "testDebugUnitTest"
    xml_files = list(results_dir.glob("TEST-*.xml"))
    assert len(xml_files) >= 1
    total_tests = sum(int(ET.parse(xf).getroot().attrib.get("tests", "0")) for xf in xml_files)
    assert total_tests > 0


def test_t4_android_gradle_lint_and_assemble_debug_pass() -> None:
    """Gradle lintDebug and assembleDebug succeed and produce app-debug.apk."""
    res = subprocess.run(
        [*_gradle_cmd(), "lintDebug", "assembleDebug"],
        cwd=ANDROID_DIR,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert res.returncode == 0, f"Gradle lintDebug/assembleDebug failed:\n{res.stdout}\n{res.stderr}"
    debug_apk = ANDROID_DIR / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
    assert debug_apk.is_file() and debug_apk.stat().st_size > 100_000
