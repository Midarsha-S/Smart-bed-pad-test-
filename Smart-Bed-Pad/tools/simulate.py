"""Simulator for the Smart Bed Pad backend and caregiver dashboard."""

from __future__ import annotations

import argparse
import json
import math
import time
import urllib.error
import urllib.request
from typing import Any


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post_json(url: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with OPENER.open(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_json(url: str) -> Any:
    with OPENER.open(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def build_normal_reading(step: int = 0) -> dict[str, Any]:
    """Generate a realistic normal reading with gentle breathing/temperature variation."""
    wave = math.sin(step * 0.4)
    return {
        "device_id": "bed-pad-01",
        "fsr": [520 + int(wave * 10), 505 - int(wave * 8), 680 + int(wave * 12), 665],
        "fsr_pct": [96, 93, 102, 99],
        "fsr_status": "NORMAL",
        "temp_c": round(34.2 + wave * 0.3, 1),
        "moisture": [12, 14],
        "moisture_status": "DRY",
        "resp_bpm": round(16 + wave * 1.5, 1),
        "resp_amp": round(48 + abs(wave) * 18, 1),
        "movement": step % 5 == 0,
        "errors": [],
        "wifi_rssi": -54,
    }


def send_reading(base_url: str, reading: dict[str, Any]) -> dict[str, Any]:
    res = post_json(f"{base_url}/api/readings", reading)
    print(
        f"[POST /api/readings] fsr_status={reading['fsr_status']} "
        f"moisture={reading['moisture_status']} temp={reading['temp_c']} "
        f"resp_bpm={reading['resp_bpm']} errors={reading['errors']} -> {res}"
    )
    return res


def run_all_alerts_suite(base_url: str) -> None:
    """Exercise every card state, calibration flow, and all 6 alert types."""
    print("=== 1. Sending baseline NORMAL reading ===")
    send_reading(base_url, build_normal_reading(0))
    time.sleep(1.0)

    print("\n=== 2. Testing Calibration flow (POST /api/calibrate -> calibrate: true once -> CALIBRATING) ===")
    cal_resp = post_json(f"{base_url}/api/calibrate")
    print(f"[POST /api/calibrate] -> {cal_resp}")
    assert cal_resp.get("ok") and cal_resp.get("calibrate") is True

    res1 = send_reading(base_url, build_normal_reading(1))
    assert res1.get("calibrate") is True, f"Expected calibrate=True once, got {res1}"
    res2 = send_reading(base_url, build_normal_reading(2))
    assert res2.get("calibrate") is False, f"Expected calibrate=False on second reading, got {res2}"

    cal_reading = build_normal_reading(3)
    cal_reading["fsr_status"] = "CALIBRATING"
    send_reading(base_url, cal_reading)
    latest = get_json(f"{base_url}/api/latest")
    assert latest["fsr_status"] == "CALIBRATING"
    time.sleep(1.0)

    print("\n=== 3. Triggering BED_EXIT_RISK ===")
    r = build_normal_reading(4)
    r["fsr"] = [40, 60, 120, 90]
    r["fsr_pct"] = [10, 14, 22, 18]
    r["fsr_status"] = "BED_EXIT_RISK"
    send_reading(base_url, r)
    # Repeat once to verify no duplicate event is created
    send_reading(base_url, r)

    print("\n=== 4. Triggering WET ===")
    r = build_normal_reading(5)
    r["moisture"] = [820, 740]
    r["moisture_status"] = "WET"
    send_reading(base_url, r)

    print("\n=== 5. Triggering TEMP_OUT_OF_RANGE (surface temperature > 37.5 C) ===")
    r = build_normal_reading(6)
    r["temp_c"] = 38.4
    send_reading(base_url, r)

    print("\n=== 6. Triggering SENSOR_ERROR ===")
    r = build_normal_reading(7)
    r["errors"] = ["PIEZO_DISCONNECTED"]
    send_reading(base_url, r)

    print("\n=== 7. Triggering NO_RESP_SIGNAL (resp_bpm=None and movement=False for 30 s) ===")
    start = time.time()
    step = 8
    while time.time() - start < 32.0:
        r = build_normal_reading(step)
        r["resp_bpm"] = None
        r["resp_amp"] = 2.0
        r["movement"] = False
        send_reading(base_url, r)
        step += 1
        time.sleep(2.0)

    print("\n=== 8. Returning sensors to NORMAL before checking DEVICE_OFFLINE ===")
    send_reading(base_url, build_normal_reading(step))
    print("Waiting 11 seconds without sending readings to trigger DEVICE_OFFLINE...")
    time.sleep(11.0)

    latest = get_json(f"{base_url}/api/latest")
    print(f"[GET /api/latest] device_online={latest['device_online']}, seconds_since_update={latest['seconds_since_update']}")
    assert latest["device_online"] is False

    history = get_json(f"{base_url}/api/history?minutes=30")
    print(f"[GET /api/history?minutes=30] count={len(history)}")
    assert len(history) >= 1

    events = get_json(f"{base_url}/api/events")
    event_types = [ev["type"] for ev in events]
    print(f"[GET /api/events] count={len(events)}, types={event_types}")

    expected_types = {
        "BED_EXIT_RISK",
        "WET",
        "TEMP_OUT_OF_RANGE",
        "SENSOR_ERROR",
        "NO_RESP_SIGNAL",
        "DEVICE_OFFLINE",
    }
    missing = expected_types - set(event_types)
    assert not missing, f"Missing expected alert types: {missing}"

    # Verify edge-triggered behavior (BED_EXIT_RISK sent twice consecutively -> only 1 recent event)
    bed_exit_count = sum(1 for t in event_types[:10] if t == "BED_EXIT_RISK")
    assert bed_exit_count == 1, f"Expected 1 BED_EXIT_RISK event (no repeats), got {bed_exit_count}"

    # Acknowledge the newest event
    newest_id = events[0]["id"]
    ack_res = post_json(f"{base_url}/api/events/{newest_id}/ack")
    print(f"[POST /api/events/{newest_id}/ack] -> {ack_res}")
    assert ack_res.get("ok") and ack_res["event"]["acknowledged"] is True

    print("\nALL CHECKS PASSED SUCCESSFULLY!")


def run_scenario_stream(base_url: str, scenario: str, interval: float, count: int) -> None:
    step = 0
    calibrating_remaining = 0
    while count <= 0 or step < count:
        reading = build_normal_reading(step)

        if calibrating_remaining > 0:
            reading["fsr_status"] = "CALIBRATING"
            calibrating_remaining -= 1
        elif scenario == "bed-exit":
            reading["fsr"] = [45, 50, 110, 95]
            reading["fsr_pct"] = [12, 15, 21, 19]
            reading["fsr_status"] = "BED_EXIT_RISK"
        elif scenario == "wet":
            reading["moisture"] = [810, 690]
            reading["moisture_status"] = "WET"
        elif scenario == "temp-high":
            reading["temp_c"] = 38.6
        elif scenario == "temp-low":
            reading["temp_c"] = 28.5
        elif scenario == "no-resp":
            reading["resp_bpm"] = None
            reading["resp_amp"] = 0.0
            reading["movement"] = False
        elif scenario == "sensor-error":
            reading["errors"] = ["TEMP_SENSOR_FAULT"]
            reading["temp_c"] = None
        elif scenario == "calibrating":
            reading["fsr_status"] = "CALIBRATING"

        res = send_reading(base_url, reading)
        if res.get("calibrate"):
            print("-> Server requested calibration! Entering CALIBRATING mode for 3 cycles.")
            calibrating_remaining = 3

        step += 1
        if count > 0 and step >= count:
            break
        time.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Smart Bed Pad device simulator")
    parser.add_argument("--url", default="http://127.0.0.1:5000", help="Backend base URL")
    parser.add_argument(
        "--scenario",
        default="normal",
        choices=[
            "normal",
            "bed-exit",
            "wet",
            "temp-high",
            "temp-low",
            "no-resp",
            "sensor-error",
            "calibrating",
            "all-alerts",
        ],
        help="Simulation scenario to run",
    )
    parser.add_argument("--interval", type=float, default=2.0, help="Seconds between readings")
    parser.add_argument("--count", type=int, default=0, help="Number of readings to send (0 = infinite)")
    args = parser.parse_args()

    base_url = args.url.rstrip("/")
    try:
        if args.scenario == "all-alerts":
            run_all_alerts_suite(base_url)
        else:
            run_scenario_stream(base_url, args.scenario, args.interval, args.count)
    except urllib.error.URLError as exc:
        print(f"Connection error talking to {base_url}: {exc}")
        raise SystemExit(1) from exc
    except KeyboardInterrupt:
        print("\nSimulation stopped.")


if __name__ == "__main__":
    main()
