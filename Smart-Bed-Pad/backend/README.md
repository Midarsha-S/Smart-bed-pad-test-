# Smart Bed Pad — Backend & Caregiver Dashboard

Flask + SQLite backend and mobile-friendly caregiver dashboard for the Smart Bed Pad monitor.

## Prerequisites

- Python 3.10 or newer
- `pip`

## Installation

From the `backend/` folder:

```bash
cd backend
pip install -r requirements.txt
```

The only dependency is **Flask**. SQLite (`sqlite3`) is included in Python's standard library, and the database tables (`readings` and `events`) are created automatically on first run in `backend/smart_bed_pad.db`.

## Running the Server

From the `backend/` folder:

```bash
python app.py
```

The server listens on `0.0.0.0:5000`.
- On the same laptop, open: `http://localhost:5000`
- On a phone or tablet on the same Wi-Fi network, open: `http://<LAPTOP_IP>:5000`

## Finding Your Laptop IP Address

- **Windows (PowerShell / Command Prompt):**
  ```powershell
  ipconfig
  ```
  Look for the **IPv4 Address** under your active Wi-Fi adapter (e.g. `192.168.1.42`).

- **macOS:**
  ```bash
  ipconfig getifaddr en0
  ```

- **Linux:**
  ```bash
  hostname -I
  ```

> **Windows Firewall tip:** If your phone cannot reach `http://<LAPTOP_IP>:5000`, allow Python / TCP port `5000` through Windows Defender Firewall on your Private Wi-Fi network.

## Testing with `tools/simulate.py`

Run the simulator from the project root while `backend/app.py` is running:

1. **Continuous normal stream (responds automatically when you click "Calibrate" in the dashboard):**
   ```bash
   python tools/simulate.py
   ```

2. **Test all cards and all 6 alert types automatically (`BED_EXIT_RISK`, `WET`, `TEMP_OUT_OF_RANGE`, `NO_RESP_SIGNAL`, `SENSOR_ERROR`, `DEVICE_OFFLINE`, plus `CALIBRATING`):**
   ```bash
   python tools/simulate.py --scenario all-alerts
   ```

3. **Trigger a specific scenario:**
   ```bash
   python tools/simulate.py --scenario bed-exit
   python tools/simulate.py --scenario wet
   python tools/simulate.py --scenario temp-high
   python tools/simulate.py --scenario temp-low
   python tools/simulate.py --scenario no-resp
   python tools/simulate.py --scenario sensor-error
   python tools/simulate.py --scenario calibrating
   ```

4. **Point to a specific server URL or interval:**
   ```bash
   python tools/simulate.py --url http://192.168.1.42:5000 --interval 2
   ```
