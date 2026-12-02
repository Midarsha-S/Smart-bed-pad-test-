"""Flask backend and alert engine for the Smart Bed Pad caregiver monitor."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from flask import Flask, jsonify, request, send_from_directory

import database

OFFLINE_THRESHOLD_SECONDS = 10.0
NO_RESP_THRESHOLD_SECONDS = 30.0
TEMP_MIN_C = 30.0
TEMP_MAX_C = 37.5


def _is_bed_exit_risk(fsr_status: Any) -> bool:
    if isinstance(fsr_status, bool):
        return fsr_status
    status = str(fsr_status or "").strip().upper()
    if status in ("NORMAL", "CALIBRATING", "OK", ""):
        return False
    return "RISK" in status or "EXIT" in status or status in ("ALERT", "BED_EXIT")


def _is_wet(moisture_status: Any) -> bool:
    if isinstance(moisture_status, bool):
        return moisture_status
    status = str(moisture_status or "").strip().upper()
    return "WET" in status


class MonitorState:
    """Thread-safe state tracker for edge-triggered alerts and calibration flag."""

    def __init__(self, db_path: str = database.DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._calibrate_pending = False
        self._no_resp_since: float | None = None
        self._last_reading_time: float | None = None
        self._conditions: dict[str, bool] = {
            "BED_EXIT_RISK": False,
            "WET": False,
            "TEMP_OUT_OF_RANGE": False,
            "NO_RESP_SIGNAL": False,
            "SENSOR_ERROR": False,
            "DEVICE_OFFLINE": False,
        }

    def request_calibration(self) -> None:
        with self._lock:
            self._calibrate_pending = True

    def consume_calibration(self) -> bool:
        with self._lock:
            flag = self._calibrate_pending
            self._calibrate_pending = False
            return flag

    def _update_condition_locked(
        self,
        event_type: str,
        is_active: bool,
        message: str,
        timestamp: float,
    ) -> None:
        was_active = self._conditions.get(event_type, False)
        self._conditions[event_type] = is_active
        if is_active and not was_active:
            database.insert_event(
                event_type=event_type,
                message=message,
                timestamp=timestamp,
                db_path=self.db_path,
            )

    def process_reading(self, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Store reading, evaluate edge-triggered alerts, and consume calibrate flag."""
        reading = database.insert_reading(payload, db_path=self.db_path)
        now = reading["timestamp"]

        with self._lock:
            self._last_reading_time = now
            self._conditions["DEVICE_OFFLINE"] = False

            # 1. BED_EXIT_RISK
            bed_exit = _is_bed_exit_risk(reading["fsr_status"])
            self._update_condition_locked(
                "BED_EXIT_RISK",
                bed_exit,
                "Possible bed-exit risk detected from FSR pressure distribution.",
                now,
            )

            # 2. WET
            wet = _is_wet(reading["moisture_status"])
            self._update_condition_locked(
                "WET",
                wet,
                "Moisture detected on bed pad — attention required.",
                now,
            )

            # 3. TEMP_OUT_OF_RANGE (worded explicitly as surface temperature)
            temp_c = reading["temp_c"]
            temp_bad = temp_c is not None and (temp_c > TEMP_MAX_C or temp_c < TEMP_MIN_C)
            temp_msg = (
                f"Surface temperature out of range: {temp_c:.1f} °C "
                f"(expected {TEMP_MIN_C:.1f}–{TEMP_MAX_C:.1f} °C)."
                if temp_bad and temp_c is not None
                else ""
            )
            self._update_condition_locked("TEMP_OUT_OF_RANGE", temp_bad, temp_msg, now)

            # 4. NO_RESP_SIGNAL (resp_bpm null and movement false for 30 s)
            if reading["resp_bpm"] is None and not reading["movement"]:
                if self._no_resp_since is None:
                    self._no_resp_since = now
                no_resp = (now - self._no_resp_since) >= NO_RESP_THRESHOLD_SECONDS
            else:
                self._no_resp_since = None
                no_resp = False

            self._update_condition_locked(
                "NO_RESP_SIGNAL",
                no_resp,
                "No respiration signal or patient movement detected for 30 seconds.",
                now,
            )

            # 5. SENSOR_ERROR (errors not empty)
            errors = reading["errors"]
            has_error = len(errors) > 0
            err_msg = (
                f"Sensor error reported: {', '.join(errors)}"
                if has_error
                else ""
            )
            self._update_condition_locked("SENSOR_ERROR", has_error, err_msg, now)

            calibrate = self._calibrate_pending
            self._calibrate_pending = False

        return reading, calibrate

    def check_device_offline(self) -> None:
        """Detect DEVICE_OFFLINE if no reading has arrived in >= 10 seconds."""
        now = time.time()
        with self._lock:
            if self._last_reading_time is None:
                return
            offline = (now - self._last_reading_time) >= OFFLINE_THRESHOLD_SECONDS
            self._update_condition_locked(
                "DEVICE_OFFLINE",
                offline,
                "Device offline: no sensor reading received for over 10 seconds.",
                now,
            )

    def get_active_alerts(self) -> list[str]:
        """Return list of currently active alert condition names."""
        with self._lock:
            return [name for name, active in self._conditions.items() if active]


def create_app(db_path: str = database.DEFAULT_DB_PATH, start_monitor: bool = True) -> Flask:
    """Create and configure the Flask application."""
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    app = Flask(__name__, static_folder=static_dir, static_url_path="/static")

    database.init_db(db_path)
    state = MonitorState(db_path=db_path)
    app.config["MONITOR_STATE"] = state
    app.config["DB_PATH"] = db_path

    if start_monitor:
        def _offline_watcher() -> None:
            while True:
                time.sleep(2.0)
                state.check_device_offline()

        watcher = threading.Thread(target=_offline_watcher, daemon=True, name="offline-watcher")
        watcher.start()

    @app.route("/")
    def index() -> Any:
        return send_from_directory(app.static_folder, "index.html")

    @app.post("/api/readings")
    def post_reading() -> Any:
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "error": "Expected JSON object"}), 400

        _, calibrate = state.process_reading(payload)
        return jsonify({"ok": True, "calibrate": calibrate})

    @app.get("/api/latest")
    def get_latest() -> Any:
        state.check_device_offline()
        latest = database.get_latest_reading(db_path=db_path)
        if latest is None:
            return jsonify(
                {
                    "has_data": False,
                    "device_online": False,
                    "seconds_since_update": None,
                    "active_alerts": state.get_active_alerts(),
                    "device_id": None,
                    "time": None,
                    "fsr": [0, 0, 0, 0],
                    "fsr_pct": [0, 0, 0, 0],
                    "fsr_status": "NORMAL",
                    "temp_c": None,
                    "moisture": [0, 0],
                    "moisture_status": "DRY",
                    "resp_bpm": None,
                    "resp_amp": 0,
                    "movement": False,
                    "errors": [],
                    "wifi_rssi": None,
                }
            )

        seconds_since = round(max(0.0, time.time() - latest["timestamp"]), 1)
        device_online = seconds_since < OFFLINE_THRESHOLD_SECONDS
        response = {
            **latest,
            "has_data": True,
            "device_online": device_online,
            "seconds_since_update": seconds_since,
            "active_alerts": state.get_active_alerts(),
        }
        response.pop("timestamp", None)
        return jsonify(response)

    @app.get("/api/history")
    def get_history() -> Any:
        raw_minutes = request.args.get("minutes", "30")
        try:
            minutes = float(raw_minutes)
            if minutes <= 0:
                minutes = 30.0
        except ValueError:
            minutes = 30.0
        readings = database.get_history(minutes=minutes, db_path=db_path)
        return jsonify(readings)

    @app.get("/api/events")
    def get_events() -> Any:
        events = database.get_events(db_path=db_path)
        return jsonify(events)

    @app.post("/api/events/<int:event_id>/ack")
    def ack_event(event_id: int) -> Any:
        updated = database.acknowledge_event(event_id, db_path=db_path)
        if updated is None:
            return jsonify({"ok": False, "error": "Event not found"}), 404
        return jsonify({"ok": True, "event": updated})

    @app.post("/api/calibrate")
    def post_calibrate() -> Any:
        state.request_calibration()
        return jsonify({"ok": True, "calibrate": True})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
