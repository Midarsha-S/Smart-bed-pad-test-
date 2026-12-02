"use strict";

const POLL_INTERVAL_MS = 2000;
const TEMP_MIN_C = 30.0;
const TEMP_MAX_C = 37.5;

let tempChart = null;
let audioCtx = null;
let audioArmed = false;
let initializedEvents = false; 
const seenEventIds = new Set();
let latestEvents = [];
let latestReading = null;
let calibrationRequested = false;

const el = {
  statusBanner: document.getElementById("statusBanner"),
  bannerStatusText: document.getElementById("bannerStatusText"),
  bannerSubtext: document.getElementById("bannerSubtext"),
  onlineBadge: document.getElementById("onlineBadge"),
  lastUpdateText: document.getElementById("lastUpdateText"),
  calibrationNotice: document.getElementById("calibrationNotice"),
  calibrateBtn: document.getElementById("calibrateBtn"),
  soundToggleBtn: document.getElementById("soundToggleBtn"),

  cardOverall: document.getElementById("cardOverall"),
  overallPill: document.getElementById("overallPill"),
  overallSummary: document.getElementById("overallSummary"),
  overallDeviceId: document.getElementById("overallDeviceId"),
  overallWifi: document.getElementById("overallWifi"),
  overallUnackedCount: document.getElementById("overallUnackedCount"),

  cardFsr: document.getElementById("cardFsr"),
  fsrPill: document.getElementById("fsrPill"),
  fsrStatusText: document.getElementById("fsrStatusText"),
  fsrCalibratingText: document.getElementById("fsrCalibratingText"),

  cardMoisture: document.getElementById("cardMoisture"),
  moisturePill: document.getElementById("moisturePill"),
  moistureStatusText: document.getElementById("moistureStatusText"),
  moistureCh0: document.getElementById("moistureCh0"),
  moistureCh1: document.getElementById("moistureCh1"),

  cardTemp: document.getElementById("cardTemp"),
  tempPill: document.getElementById("tempPill"),
  tempValueText: document.getElementById("tempValueText"),

  cardResp: document.getElementById("cardResp"),
  respPill: document.getElementById("respPill"),
  respBpmText: document.getElementById("respBpmText"),
  movementText: document.getElementById("movementText"),
  respAmpText: document.getElementById("respAmpText"),
  respAmpBar: document.getElementById("respAmpBar"),

  cardDiag: document.getElementById("cardDiag"),
  diagPill: document.getElementById("diagPill"),
  diagStatusText: document.getElementById("diagStatusText"),
  diagErrorsList: document.getElementById("diagErrorsList"),
  diagConnection: document.getElementById("diagConnection"),
  diagRssi: document.getElementById("diagRssi"),

  eventsCount: document.getElementById("eventsCount"),
  eventsTableBody: document.getElementById("eventsTableBody"),
};

function ensureAudioUnlocked() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!audioCtx) {
      audioCtx = new AudioCtx();
    }
    if (audioCtx.state === "suspended") {
      audioCtx.resume().then(() => {
        audioArmed = true;
        updateSoundButton();
      }).catch(() => {});
    } else {
      audioArmed = true;
      updateSoundButton();
    }
  } catch (err) {
    console.warn("Web Audio API not available:", err);
  }
}

function updateSoundButton() {
  if (!el.soundToggleBtn) return;
  if (audioArmed) {
    el.soundToggleBtn.textContent = "Sound: Armed";
    el.soundToggleBtn.classList.add("sound-armed");
  } else {
    el.soundToggleBtn.textContent = "Sound: Tap to Arm";
    el.soundToggleBtn.classList.remove("sound-armed");
  }
}

function playAlertBeep() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!audioCtx) {
      audioCtx = new AudioCtx();
    }
    if (audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
    const now = audioCtx.currentTime;
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "sine";
    osc.frequency.setValueAtTime(880, now);
    osc.frequency.setValueAtTime(1046.5, now + 0.14);
    gain.gain.setValueAtTime(0.001, now);
    gain.gain.exponentialRampToValueAtTime(0.28, now + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.36);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start(now);
    osc.stop(now + 0.37);
  } catch (err) {
    console.warn("Could not play beep:", err);
  }
}

function formatClock(isoStr) {
  if (!isoStr) return "--";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function isBedExitRisk(fsrStatus) {
  const s = String(fsrStatus || "").trim().toUpperCase();
  if (!s || s === "NORMAL" || s === "CALIBRATING" || s === "OK") return false;
  return s.includes("RISK") || s.includes("EXIT") || s === "ALERT" || s === "BED_EXIT";
}

function isCalibrating(fsrStatus) {
  return String(fsrStatus || "").trim().toUpperCase() === "CALIBRATING";
}

function isWet(moistureStatus) {
  return String(moistureStatus || "").trim().toUpperCase().includes("WET");
}

function setCardSeverity(cardEl, level) {
  cardEl.classList.remove("card-alert", "card-attention");
  if (level === "alert") cardEl.classList.add("card-alert");
  if (level === "attention") cardEl.classList.add("card-attention");
}

function setPill(pillEl, text, tone) {
  pillEl.textContent = text;
  pillEl.className = `pill pill-${tone}`;
}

function getZoneColorClass(pct, hasData) {
  if (!hasData || pct === null || pct === undefined || Number.isNaN(Number(pct))) {
    return "zone-empty";
  }
  const val = Number(pct);
  if (val < 25) return "zone-low";
  if (val < 60) return "zone-mid";
  if (val <= 130) return "zone-ok";
  return "zone-high";
}

function renderBannerAndOverall() {
  const data = latestReading;
  const unackedEvents = latestEvents.filter((ev) => !ev.acknowledged);
  const hasUnacked = unackedEvents.length > 0;

  if (!data || !data.has_data) {
    el.onlineBadge.textContent = "OFFLINE";
    el.onlineBadge.className = "badge badge-offline";
    el.lastUpdateText.textContent = "Last update: Waiting for readings...";

    el.statusBanner.className = "status-banner status-attention";
    if (hasUnacked) el.statusBanner.classList.add("banner-flashing");
    el.bannerStatusText.textContent = hasUnacked ? "ALERT" : "ATTENTION";
    el.bannerSubtext.textContent = hasUnacked
      ? `${unackedEvents.length} unacknowledged alert(s)`
      : "No sensor data received yet";

    setPill(el.overallPill, "OFFLINE", "warn");
    el.overallSummary.textContent = "Waiting for device";
    el.overallSummary.className = "big-readout text-warn";
    el.overallDeviceId.textContent = "--";
    el.overallWifi.textContent = "--";
    el.overallUnackedCount.textContent = String(unackedEvents.length);
    setCardSeverity(el.cardOverall, hasUnacked ? "alert" : "attention");
    return;
  }

  // Online badge & last update
  if (data.device_online) {
    el.onlineBadge.textContent = "ONLINE";
    el.onlineBadge.className = "badge badge-online";
  } else {
    el.onlineBadge.textContent = "OFFLINE";
    el.onlineBadge.className = "badge badge-offline";
  }

  const secText = data.seconds_since_update !== null ? `${data.seconds_since_update}s ago` : "--";
  el.lastUpdateText.textContent = `Last update: ${secText} (${formatClock(data.time)})`;

  // Evaluate conditions
  const bedExit = isBedExitRisk(data.fsr_status);
  const calibrating = isCalibrating(data.fsr_status);
  const wet = isWet(data.moisture_status);
  const tempOut = data.temp_c !== null && (data.temp_c > TEMP_MAX_C || data.temp_c < TEMP_MIN_C);
  const errors = Array.isArray(data.errors) ? data.errors : [];
  const hasErrors = errors.length > 0;
  const activeAlerts = Array.isArray(data.active_alerts) ? data.active_alerts : [];
  const noRespActive = activeAlerts.includes("NO_RESP_SIGNAL");

  const redReasons = [];
  if (bedExit) redReasons.push("Possible bed-exit risk");
  if (tempOut) redReasons.push("Surface temperature out of range");
  if (!data.device_online) redReasons.push("Device offline");
  if (noRespActive) redReasons.push("No respiration signal");

  const amberReasons = [];
  if (wet) amberReasons.push("Moisture detected");
  if (hasErrors) amberReasons.push("Sensor error");
  if (calibrating) amberReasons.push("Calibrating");

  let bannerLevel = "NORMAL";
  let bannerClass = "status-normal";
  let overallTone = "ok";

  if (redReasons.length > 0) {
    bannerLevel = "ALERT";
    bannerClass = "status-alert";
    overallTone = "danger";
  } else if (amberReasons.length > 0) {
    bannerLevel = "ATTENTION";
    bannerClass = "status-attention";
    overallTone = "warn";
  }

  el.statusBanner.className = `status-banner ${bannerClass}`;
  if (hasUnacked) {
    el.statusBanner.classList.add("banner-flashing");
  }

  el.bannerStatusText.textContent = bannerLevel;
  const allReasons = [...redReasons, ...amberReasons];
  if (allReasons.length > 0) {
    el.bannerSubtext.textContent = allReasons.join(" • ");
  } else if (hasUnacked) {
    el.bannerSubtext.textContent = `${unackedEvents.length} unacknowledged alert(s) in log`;
  } else {
    el.bannerSubtext.textContent = "All monitored parameters within normal range";
  }

  // Overall Card
  setPill(el.overallPill, bannerLevel, overallTone);
  el.overallSummary.textContent = allReasons.length > 0 ? allReasons[0] : "All Systems Normal";
  el.overallSummary.className = `big-readout text-${overallTone === "danger" ? "danger" : overallTone === "warn" ? "warn" : "ok"}`;
  el.overallDeviceId.textContent = data.device_id || "--";
  el.overallWifi.textContent = data.wifi_rssi !== null && data.wifi_rssi !== undefined ? `${data.wifi_rssi} dBm` : "--";
  el.overallUnackedCount.textContent = String(unackedEvents.length);
  setCardSeverity(el.cardOverall, bannerLevel === "ALERT" ? "alert" : bannerLevel === "ATTENTION" ? "attention" : "normal");
}

function renderLatest(data) {
  latestReading = data;
  const hasData = Boolean(data && data.has_data);

  // Calibration status
  const calibrating = hasData && isCalibrating(data.fsr_status);
  if (calibrating) {
    calibrationRequested = false;
    el.calibrationNotice.textContent = "Calibrating, keep patient still";
    el.calibrationNotice.classList.remove("hidden");
    el.fsrCalibratingText.classList.remove("hidden");
  } else if (calibrationRequested) {
    el.calibrationNotice.textContent = "Calibration requested — waiting for device...";
    el.calibrationNotice.classList.remove("hidden");
    el.fsrCalibratingText.classList.add("hidden");
  } else {
    el.calibrationNotice.classList.add("hidden");
    el.fsrCalibratingText.classList.add("hidden");
  }

  // 2. FSR Pressure Card
  const bedExit = hasData && isBedExitRisk(data.fsr_status);
  if (bedExit) {
    el.fsrStatusText.textContent = "POSSIBLE BED-EXIT RISK";
    el.fsrStatusText.className = "big-readout text-danger";
    setPill(el.fsrPill, "RISK", "danger");
    setCardSeverity(el.cardFsr, "alert");
  } else if (calibrating) {
    el.fsrStatusText.textContent = "NORMAL";
    el.fsrStatusText.className = "big-readout text-ok";
    setPill(el.fsrPill, "CALIBRATING", "info");
    setCardSeverity(el.cardFsr, "attention");
  } else {
    el.fsrStatusText.textContent = "NORMAL";
    el.fsrStatusText.className = "big-readout text-ok";
    setPill(el.fsrPill, hasData ? "NORMAL" : "--", hasData ? "ok" : "neutral");
    setCardSeverity(el.cardFsr, "normal");
  }

  const fsrPct = Array.isArray(data.fsr_pct) ? data.fsr_pct : [null, null, null, null];
  const fsrRaw = Array.isArray(data.fsr) ? data.fsr : [null, null, null, null];
  for (let i = 0; i < 4; i++) {
    const block = document.getElementById(`zone${i}`);
    const pctEl = document.getElementById(`zonePct${i}`);
    const rawEl = document.getElementById(`zoneRaw${i}`);
    const pct = fsrPct[i];
    const raw = fsrRaw[i];

    block.className = `zone-block ${getZoneColorClass(pct, hasData)}`;
    pctEl.textContent = hasData && pct !== null && pct !== undefined ? `${Math.round(Number(pct))}%` : "--%";
    rawEl.textContent = hasData && raw !== null && raw !== undefined ? `Raw: ${raw}` : "Raw: --";
  }

  // 3. Moisture Card
  const wet = hasData && isWet(data.moisture_status);
  if (wet) {
    el.moistureStatusText.textContent = "WET - ATTENTION REQUIRED";
    el.moistureStatusText.className = "big-readout text-warn";
    setPill(el.moisturePill, "WET", "warn");
    setCardSeverity(el.cardMoisture, "attention");
  } else {
    el.moistureStatusText.textContent = "DRY";
    el.moistureStatusText.className = "big-readout text-ok";
    setPill(el.moisturePill, hasData ? "DRY" : "--", hasData ? "ok" : "neutral");
    setCardSeverity(el.cardMoisture, "normal");
  }
  const moisture = Array.isArray(data.moisture) ? data.moisture : [null, null];
  el.moistureCh0.textContent = hasData && moisture[0] !== null && moisture[0] !== undefined ? String(moisture[0]) : "--";
  el.moistureCh1.textContent = hasData && moisture[1] !== null && moisture[1] !== undefined ? String(moisture[1]) : "--";

  // 4. Temperature Card
  if (hasData && data.temp_c !== null && data.temp_c !== undefined) {
    const t = Number(data.temp_c);
    el.tempValueText.textContent = `${t.toFixed(1)} °C`;
    const tempBad = t > TEMP_MAX_C || t < TEMP_MIN_C;
    if (tempBad) {
      el.tempValueText.className = "big-readout text-danger";
      setPill(el.tempPill, "OUT OF RANGE", "danger");
      setCardSeverity(el.cardTemp, "alert");
    } else {
      el.tempValueText.className = "big-readout text-ok";
      setPill(el.tempPill, "NORMAL", "ok");
      setCardSeverity(el.cardTemp, "normal");
    }
  } else {
    el.tempValueText.textContent = "-- °C";
    el.tempValueText.className = "big-readout";
    setPill(el.tempPill, hasData ? "NO SIGNAL" : "--", hasData ? "warn" : "neutral");
    setCardSeverity(el.cardTemp, "normal");
  }

  // 5. Respiration Card
  const activeAlerts = hasData && Array.isArray(data.active_alerts) ? data.active_alerts : [];
  const noRespActive = activeAlerts.includes("NO_RESP_SIGNAL");
  if (hasData && data.resp_bpm !== null && data.resp_bpm !== undefined) {
    const bpm = Number(data.resp_bpm);
    el.respBpmText.textContent = `${Number.isInteger(bpm) ? bpm : bpm.toFixed(1)} bpm`;
    el.respBpmText.className = "big-readout text-ok";
    setPill(el.respPill, "ACTIVE", "ok");
    setCardSeverity(el.cardResp, "normal");
  } else {
    el.respBpmText.textContent = "--";
    el.respBpmText.className = noRespActive ? "big-readout text-danger" : (hasData && !data.movement ? "big-readout text-warn" : "big-readout");
    if (noRespActive) {
      setPill(el.respPill, "NO SIGNAL", "danger");
      setCardSeverity(el.cardResp, "alert");
    } else {
      setPill(el.respPill, hasData ? (data.movement ? "MOVEMENT" : "NO SIGNAL") : "--", hasData ? "warn" : "neutral");
      setCardSeverity(el.cardResp, "normal");
    }
  }

  el.movementText.textContent = hasData ? (data.movement ? "Detected" : "Still") : "--";
  const amp = hasData && data.resp_amp !== null && data.resp_amp !== undefined ? Number(data.resp_amp) : 0;
  el.respAmpText.textContent = hasData ? String(Math.round(amp * 10) / 10) : "0";
  const barPct = amp > 100 ? Math.min(100, (amp / 500) * 100) : Math.min(100, Math.max(0, amp));
  el.respAmpBar.style.width = `${barPct}%`;

  // 6. Diagnostics Card
  const errors = hasData && Array.isArray(data.errors) ? data.errors : [];
  if (errors.length > 0) {
    el.diagStatusText.textContent = "SENSOR ERROR - Check sensor connection";
    el.diagStatusText.className = "big-readout text-danger";
    setPill(el.diagPill, "ERROR", "warn");
    setCardSeverity(el.cardDiag, "attention");
    el.diagErrorsList.innerHTML = "";
    errors.forEach((errMsg) => {
      const li = document.createElement("li");
      li.className = "active-error";
      li.textContent = errMsg;
      el.diagErrorsList.appendChild(li);
    });
  } else {
    el.diagStatusText.textContent = "ALL SENSORS OK";
    el.diagStatusText.className = "big-readout text-ok";
    setPill(el.diagPill, hasData ? "OK" : "--", hasData ? "ok" : "neutral");
    setCardSeverity(el.cardDiag, "normal");
    el.diagErrorsList.innerHTML = '<li class="no-errors">No active sensor faults.</li>';
  }

  el.diagConnection.textContent = hasData ? (data.device_online ? "Online" : "Offline (>10s)") : "Disconnected";
  el.diagRssi.textContent =
    hasData && data.wifi_rssi !== null && data.wifi_rssi !== undefined ? `${data.wifi_rssi} dBm` : "--";

  renderBannerAndOverall();
}

function initTempChart() {
  if (typeof window.Chart === "undefined") return;
  const canvas = document.getElementById("tempChart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  tempChart = new window.Chart(ctx, {
    type: "line",
    data: {
      labels: [],
      datasets: [
        {
          label: "Surface Temp (°C)",
          data: [],
          borderColor: "#2563eb",
          backgroundColor: "rgba(37, 99, 235, 0.12)",
          borderWidth: 2.5,
          pointRadius: 2,
          tension: 0.25,
          fill: true,
          spanGaps: false,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: false,
      plugins: {
        legend: { display: false },
      },
      scales: {
        x: {
          ticks: { maxTicksLimit: 5, font: { size: 11 } },
        },
        y: {
          suggestedMin: 28,
          suggestedMax: 39,
          ticks: { font: { size: 11 } },
        },
      },
    },
  });
}

function renderHistory(readings) {
  if (!tempChart && typeof window.Chart !== "undefined") {
    initTempChart();
  }
  if (!tempChart) return;

  const labels = readings.map((r) => formatClock(r.time));
  const temps = readings.map((r) => (r.temp_c !== null && r.temp_c !== undefined ? Number(r.temp_c) : null));

  tempChart.data.labels = labels;
  tempChart.data.datasets[0].data = temps;
  tempChart.update("none");
}

function renderEvents(events) {
  let hasNewUnacked = false;
  if (!initializedEvents) {
    events.forEach((ev) => seenEventIds.add(ev.id));
    initializedEvents = true;
    if (events.some((ev) => !ev.acknowledged)) {
      hasNewUnacked = true;
    }
  } else {
    events.forEach((ev) => {
      if (!seenEventIds.has(ev.id)) {
        seenEventIds.add(ev.id);
        if (!ev.acknowledged) {
          hasNewUnacked = true;
        }
      }
    });
  }

  if (hasNewUnacked) {
    playAlertBeep();
  }

  latestEvents = events;
  el.eventsCount.textContent = `${events.length} event${events.length === 1 ? "" : "s"}`;

  if (events.length === 0) {
    el.eventsTableBody.innerHTML = '<tr><td colspan="4" class="empty-row">No alerts recorded yet.</td></tr>';
    renderBannerAndOverall();
    return;
  }

  el.eventsTableBody.innerHTML = "";
  events.forEach((ev) => {
    const tr = document.createElement("tr");
    if (!ev.acknowledged) tr.classList.add("row-unacked");

    const tdTime = document.createElement("td");
    tdTime.textContent = formatClock(ev.time);

    const tdType = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = ev.acknowledged ? "event-type-badge ack-done" : "event-type-badge";
    badge.textContent = ev.type;
    tdType.appendChild(badge);

    const tdMsg = document.createElement("td");
    tdMsg.textContent = ev.message;

    const tdAction = document.createElement("td");
    if (ev.acknowledged) {
      const span = document.createElement("span");
      span.className = "ack-label";
      span.textContent = "Acknowledged";
      tdAction.appendChild(span);
    } else {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn btn-ack";
      btn.textContent = "Acknowledge";
      btn.addEventListener("click", () => acknowledgeEvent(ev.id, btn));
      tdAction.appendChild(btn);
    }

    tr.appendChild(tdTime);
    tr.appendChild(tdType);
    tr.appendChild(tdMsg);
    tr.appendChild(tdAction);
    el.eventsTableBody.appendChild(tr);
  });

  renderBannerAndOverall();
}

async function acknowledgeEvent(eventId, buttonEl) {
  ensureAudioUnlocked();
  if (buttonEl) buttonEl.disabled = true;
  try {
    const res = await fetch(`/api/events/${eventId}/ack`, { method: "POST" });
    if (res.ok) {
      await pollAll();
    }
  } catch (err) {
    console.error("Failed to acknowledge event:", err);
  } finally {
    if (buttonEl) buttonEl.disabled = false;
  }
}

async function triggerCalibration() {
  ensureAudioUnlocked();
  el.calibrateBtn.disabled = true;
  try {
    const res = await fetch("/api/calibrate", { method: "POST" });
    if (res.ok) {
      calibrationRequested = true;
      el.calibrationNotice.textContent = "Calibration requested — waiting for device...";
      el.calibrationNotice.classList.remove("hidden");
    }
  } catch (err) {
    console.error("Failed to trigger calibration:", err);
  } finally {
    el.calibrateBtn.disabled = false;
  }
}

async function pollAll() {
  try {
    const [latestRes, eventsRes, historyRes] = await Promise.all([
      fetch("/api/latest", { cache: "no-store" }),
      fetch("/api/events", { cache: "no-store" }),
      fetch("/api/history?minutes=30", { cache: "no-store" }),
    ]);

    if (eventsRes.ok) {
      const events = await eventsRes.json();
      renderEvents(events);
    }
    if (latestRes.ok) {
      const latest = await latestRes.json();
      renderLatest(latest);
    }
    if (historyRes.ok) {
      const history = await historyRes.json();
      renderHistory(history);
    }
  } catch (err) {
    console.error("Polling error:", err);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initTempChart();

  document.addEventListener("pointerdown", ensureAudioUnlocked, { once: true });
  el.soundToggleBtn.addEventListener("click", () => {
    ensureAudioUnlocked();
    playAlertBeep();
  });
  el.calibrateBtn.addEventListener("click", triggerCalibration);

  pollAll();
  setInterval(pollAll, POLL_INTERVAL_MS);
});
