"""SQLite persistence layer for the Smart Bed Pad caregiver monitor."""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "smart_bed_pad.db")


def utc_iso_now(epoch: float | None = None) -> str:
    """Return an ISO-8601 UTC timestamp string."""
    ts = time.time() if epoch is None else epoch
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def get_connection(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and WAL mode enabled."""
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    """Create tables and indexes automatically if they do not exist."""
    with get_connection(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                time_iso TEXT NOT NULL,
                device_id TEXT NOT NULL,
                fsr TEXT NOT NULL,
                fsr_pct TEXT NOT NULL,
                fsr_status TEXT NOT NULL,
                temp_c REAL,
                moisture TEXT NOT NULL,
                moisture_status TEXT NOT NULL,
                resp_bpm REAL,
                resp_amp REAL NOT NULL,
                movement INTEGER NOT NULL,
                errors TEXT NOT NULL,
                wifi_rssi INTEGER
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_readings_timestamp ON readings(timestamp);"
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp REAL NOT NULL,
                time_iso TEXT NOT NULL,
                type TEXT NOT NULL,
                message TEXT NOT NULL,
                acknowledged INTEGER NOT NULL DEFAULT 0,
                acknowledged_at TEXT
            );
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_events_id ON events(id DESC);"
        )
        conn.commit()


def _row_to_reading(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "timestamp": row["timestamp"],
        "time": row["time_iso"],
        "device_id": row["device_id"],
        "fsr": json.loads(row["fsr"]),
        "fsr_pct": json.loads(row["fsr_pct"]),
        "fsr_status": row["fsr_status"],
        "temp_c": row["temp_c"],
        "moisture": json.loads(row["moisture"]),
        "moisture_status": row["moisture_status"],
        "resp_bpm": row["resp_bpm"],
        "resp_amp": row["resp_amp"],
        "movement": bool(row["movement"]),
        "errors": json.loads(row["errors"]),
        "wifi_rssi": row["wifi_rssi"],
    }


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "time": row["time_iso"],
        "type": row["type"],
        "message": row["message"],
        "acknowledged": bool(row["acknowledged"]),
        "acknowledged_at": row["acknowledged_at"],
    }


def insert_reading(data: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Insert a sensor reading with server timestamp and return the stored record."""
    now = time.time()
    time_iso = utc_iso_now(now)

    device_id = str(data.get("device_id") or "bed-pad-01")
    fsr = list(data.get("fsr") or [0, 0, 0, 0])
    fsr_pct = list(data.get("fsr_pct") or [0, 0, 0, 0])
    fsr_status = str(data.get("fsr_status") or "NORMAL")
    temp_c = data.get("temp_c")
    temp_c = None if temp_c is None else float(temp_c)
    moisture = list(data.get("moisture") or [0, 0])
    moisture_status_raw = data.get("moisture_status")
    if isinstance(moisture_status_raw, bool):
        moisture_status = "WET" if moisture_status_raw else "DRY"
    else:
        moisture_status = str(moisture_status_raw if moisture_status_raw is not None else "DRY")
    resp_bpm = data.get("resp_bpm")
    resp_bpm = None if resp_bpm is None else float(resp_bpm)
    resp_amp = float(data.get("resp_amp") or 0.0)
    movement = bool(data.get("movement", False))
    errors = [str(e) for e in (data.get("errors") or [])]
    wifi_rssi = data.get("wifi_rssi")
    wifi_rssi = None if wifi_rssi is None else int(wifi_rssi)

    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO readings (
                timestamp, time_iso, device_id, fsr, fsr_pct, fsr_status,
                temp_c, moisture, moisture_status, resp_bpm, resp_amp,
                movement, errors, wifi_rssi
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                now,
                time_iso,
                device_id,
                json.dumps(fsr),
                json.dumps(fsr_pct),
                fsr_status,
                temp_c,
                json.dumps(moisture),
                moisture_status,
                resp_bpm,
                resp_amp,
                1 if movement else 0,
                json.dumps(errors),
                wifi_rssi,
            ),
        )
        conn.commit()
        reading_id = cursor.lastrowid

    return {
        "id": reading_id,
        "timestamp": now,
        "time": time_iso,
        "device_id": device_id,
        "fsr": fsr,
        "fsr_pct": fsr_pct,
        "fsr_status": fsr_status,
        "temp_c": temp_c,
        "moisture": moisture,
        "moisture_status": moisture_status,
        "resp_bpm": resp_bpm,
        "resp_amp": resp_amp,
        "movement": movement,
        "errors": errors,
        "wifi_rssi": wifi_rssi,
    }


def get_latest_reading(db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    """Return the most recent reading, or None if no readings exist."""
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM readings ORDER BY id DESC LIMIT 1;"
        ).fetchone()
    return _row_to_reading(row) if row is not None else None


def get_history(minutes: float = 30.0, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Return readings from the last `minutes` minutes in chronological order."""
    cutoff = time.time() - (minutes * 60.0)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT time_iso, temp_c, resp_bpm, resp_amp, fsr_pct
            FROM readings
            WHERE timestamp >= ?
            ORDER BY timestamp ASC, id ASC;
            """,
            (cutoff,),
        ).fetchall()

    return [
        {
            "time": row["time_iso"],
            "temp_c": row["temp_c"],
            "resp_bpm": row["resp_bpm"],
            "resp_amp": row["resp_amp"],
            "fsr_pct": json.loads(row["fsr_pct"]),
        }
        for row in rows
    ]


def insert_event(
    event_type: str,
    message: str,
    timestamp: float | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """Insert an alert event and return it."""
    now = time.time() if timestamp is None else timestamp
    time_iso = utc_iso_now(now)
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO events (timestamp, time_iso, type, message, acknowledged, acknowledged_at)
            VALUES (?, ?, ?, ?, 0, NULL);
            """,
            (now, time_iso, event_type, message),
        )
        conn.commit()
        event_id = cursor.lastrowid
    return {
        "id": event_id,
        "time": time_iso,
        "type": event_type,
        "message": message,
        "acknowledged": False,
        "acknowledged_at": None,
    }


def get_events(limit: int = 200, db_path: str = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    """Return alert events newest first."""
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT ?;",
            (limit,),
        ).fetchall()
    return [_row_to_event(row) for row in rows]


def acknowledge_event(event_id: int, db_path: str = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    """Mark an alert event as acknowledged and return the updated event, or None if missing."""
    now_iso = utc_iso_now()
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM events WHERE id = ?;", (event_id,)).fetchone()
        if row is None:
            return None
        if not row["acknowledged"]:
            conn.execute(
                "UPDATE events SET acknowledged = 1, acknowledged_at = ? WHERE id = ?;",
                (now_iso, event_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM events WHERE id = ?;", (event_id,)).fetchone()
    return _row_to_event(row)
