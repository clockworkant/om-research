const SERVICE_UUID = "0000fff0-0000-1000-8000-00805f9b34fb";
const NOTIFY_UUID = "0000fff4-0000-1000-8000-00805f9b34fb";
const WRITE_UUID = "0000fff5-0000-1000-8000-00805f9b34fb";

const connectBtn = document.getElementById("connectBtn");
const disconnectBtn = document.getElementById("disconnectBtn");
const rotateBtn = document.getElementById("rotateBtn");
const sweepBtn = document.getElementById("sweepBtn");
const statusDot = document.getElementById("statusDot");
const statusText = document.getElementById("statusText");
const logEl = document.getElementById("log");
const clearLogBtn = document.getElementById("clearLogBtn");
const yawInput = document.getElementById("yaw");
const pitchInput = document.getElementById("pitch");
const rollInput = document.getElementById("roll");
const timeInput = document.getElementById("time");
const modeInput = document.getElementById("mode");
const nameFilterInput = document.getElementById("nameFilter");

// Live position + waypoint timelapse
const livePositionEl = document.getElementById("livePosition");
const livePositionAgeEl = document.getElementById("livePositionAge");
const panStatusEl = document.getElementById("panStatus");
const runTimelapseBtn = document.getElementById("runTimelapseBtn");
const stopTimelapseBtn = document.getElementById("stopTimelapseBtn");
const addWaypointBtn = document.getElementById("addWaypointBtn");
const timelapseDurationInput = document.getElementById("timelapseDuration");

let device = null;
let server = null;
let notifyChar = null;
let writeChar = null;
let sweepTimer = null;
let sweepDir = 1;

// Waypoint timelapse state
const MAX_WAYPOINTS = 4;
let waypoints = [null, null, null, null]; // indices 0=A, 1=B, 2=C, 3=D
let currentPosition = null; // { yaw, pitch, roll } raw tenths of degrees
let timelapseRunning = false;
let lastPositionTime = null;
let featureControlInterval = null; // Interval for sending cmd=0x54 during timelapse

// ============================================================
// DUML Parser
// ============================================================

const CRC8_TABLE = [
  0x00, 0x5E, 0xBC, 0xE2, 0x61, 0x3F, 0xDD, 0x83, 0xC2, 0x9C, 0x7E, 0x20, 0xA3, 0xFD, 0x1F, 0x41,
  0x9D, 0xC3, 0x21, 0x7F, 0xFC, 0xA2, 0x40, 0x1E, 0x5F, 0x01, 0xE3, 0xBD, 0x3E, 0x60, 0x82, 0xDC,
  0x23, 0x7D, 0x9F, 0xC1, 0x42, 0x1C, 0xFE, 0xA0, 0xE1, 0xBF, 0x5D, 0x03, 0x80, 0xDE, 0x3C, 0x62,
  0xBE, 0xE0, 0x02, 0x5C, 0xDF, 0x81, 0x63, 0x3D, 0x7C, 0x22, 0xC0, 0x9E, 0x1D, 0x43, 0xA1, 0xFF,
  0x46, 0x18, 0xFA, 0xA4, 0x27, 0x79, 0x9B, 0xC5, 0x84, 0xDA, 0x38, 0x66, 0xE5, 0xBB, 0x59, 0x07,
  0xDB, 0x85, 0x67, 0x39, 0xBA, 0xE4, 0x06, 0x58, 0x19, 0x47, 0xA5, 0xFB, 0x78, 0x26, 0xC4, 0x9A,
  0x65, 0x3B, 0xD9, 0x87, 0x04, 0x5A, 0xB8, 0xE6, 0xA7, 0xF9, 0x1B, 0x45, 0xC6, 0x98, 0x7A, 0x24,
  0xF8, 0xA6, 0x44, 0x1A, 0x99, 0xC7, 0x25, 0x7B, 0x3A, 0x64, 0x86, 0xD8, 0x5B, 0x05, 0xE7, 0xB9,
  0x8C, 0xD2, 0x30, 0x6E, 0xED, 0xB3, 0x51, 0x0F, 0x4E, 0x10, 0xF2, 0xAC, 0x2F, 0x71, 0x93, 0xCD,
  0x11, 0x4F, 0xAD, 0xF3, 0x70, 0x2E, 0xCC, 0x92, 0xD3, 0x8D, 0x6F, 0x31, 0xB2, 0xEC, 0x0E, 0x50,
  0xAF, 0xF1, 0x13, 0x4D, 0xCE, 0x90, 0x72, 0x2C, 0x6D, 0x33, 0xD1, 0x8F, 0x0C, 0x52, 0xB0, 0xEE,
  0x32, 0x6C, 0x8E, 0xD0, 0x53, 0x0D, 0xEF, 0xB1, 0xF0, 0xAE, 0x4C, 0x12, 0x91, 0xCF, 0x2D, 0x73,
  0xCA, 0x94, 0x76, 0x28, 0xAB, 0xF5, 0x17, 0x49, 0x08, 0x56, 0xB4, 0xEA, 0x69, 0x37, 0xD5, 0x8B,
  0x57, 0x09, 0xEB, 0xB5, 0x36, 0x68, 0x8A, 0xD4, 0x95, 0xCB, 0x29, 0x77, 0xF4, 0xAA, 0x48, 0x16,
  0xE9, 0xB7, 0x55, 0x0B, 0x88, 0xD6, 0x34, 0x6A, 0x2B, 0x75, 0x97, 0xC9, 0x4A, 0x14, 0xF6, 0xA8,
  0x74, 0x2A, 0xC8, 0x96, 0x15, 0x4B, 0xA9, 0xF7, 0xB6, 0xE8, 0x0A, 0x54, 0xD7, 0x89, 0x6B, 0x35,
];

function crc8(bytes) {
  let crc = 0x77;
  for (const b of bytes) {
    crc = CRC8_TABLE[(b ^ crc) & 0xff];
  }
  return crc;
}

const CRC16_TABLE = [
  0x0000, 0x1189, 0x2312, 0x329b, 0x4624, 0x57ad, 0x6536, 0x74bf,
  0x8c48, 0x9dc1, 0xaf5a, 0xbed3, 0xca6c, 0xdbe5, 0xe97e, 0xf8f7,
  0x1081, 0x0108, 0x3393, 0x221a, 0x56a5, 0x472c, 0x75b7, 0x643e,
  0x9cc9, 0x8d40, 0xbfdb, 0xae52, 0xdaed, 0xcb64, 0xf9ff, 0xe876,
  0x2102, 0x308b, 0x0210, 0x1399, 0x6726, 0x76af, 0x4434, 0x55bd,
  0xad4a, 0xbcc3, 0x8e58, 0x9fd1, 0xeb6e, 0xfae7, 0xc87c, 0xd9f5,
  0x3183, 0x200a, 0x1291, 0x0318, 0x77a7, 0x662e, 0x54b5, 0x453c,
  0xbdcb, 0xac42, 0x9ed9, 0x8f50, 0xfbef, 0xea66, 0xd8fd, 0xc974,
  0x4204, 0x538d, 0x6116, 0x709f, 0x0420, 0x15a9, 0x2732, 0x36bb,
  0xce4c, 0xdfc5, 0xed5e, 0xfcd7, 0x8868, 0x99e1, 0xab7a, 0xbaf3,
  0x5285, 0x430c, 0x7197, 0x601e, 0x14a1, 0x0528, 0x37b3, 0x263a,
  0xdecd, 0xcf44, 0xfddf, 0xec56, 0x98e9, 0x8960, 0xbbfb, 0xaa72,
  0x6306, 0x728f, 0x4014, 0x519d, 0x2522, 0x34ab, 0x0630, 0x17b9,
  0xef4e, 0xfec7, 0xcc5c, 0xddd5, 0xa96a, 0xb8e3, 0x8a78, 0x9bf1,
  0x7387, 0x620e, 0x5095, 0x411c, 0x35a3, 0x242a, 0x16b1, 0x0738,
  0xffcf, 0xee46, 0xdcdd, 0xcd54, 0xb9eb, 0xa862, 0x9af9, 0x8b70,
  0x8408, 0x9581, 0xa71a, 0xb693, 0xc22c, 0xd3a5, 0xe13e, 0xf0b7,
  0x0840, 0x19c9, 0x2b52, 0x3adb, 0x4e64, 0x5fed, 0x6d76, 0x7cff,
  0x9489, 0x8500, 0xb79b, 0xa612, 0xd2ad, 0xc324, 0xf1bf, 0xe036,
  0x18c1, 0x0948, 0x3bd3, 0x2a5a, 0x5ee5, 0x4f6c, 0x7df7, 0x6c7e,
  0xa50a, 0xb483, 0x8618, 0x9791, 0xe32e, 0xf2a7, 0xc03c, 0xd1b5,
  0x2942, 0x38cb, 0x0a50, 0x1bd9, 0x6f66, 0x7eef, 0x4c74, 0x5dfd,
  0xb58b, 0xa402, 0x9699, 0x8710, 0xf3af, 0xe226, 0xd0bd, 0xc134,
  0x39c3, 0x284a, 0x1ad1, 0x0b58, 0x7fe7, 0x6e6e, 0x5cf5, 0x4d7c,
  0xc60c, 0xd785, 0xe51e, 0xf497, 0x8028, 0x91a1, 0xa33a, 0xb2b3,
  0x4a44, 0x5bcd, 0x6956, 0x78df, 0x0c60, 0x1de9, 0x2f72, 0x3efb,
  0xd68d, 0xc704, 0xf59f, 0xe416, 0x90a9, 0x8120, 0xb3bb, 0xa232,
  0x5ac5, 0x4b4c, 0x79d7, 0x685e, 0x1ce1, 0x0d68, 0x3ff3, 0x2e7a,
  0xe70e, 0xf687, 0xc41c, 0xd595, 0xa12a, 0xb0a3, 0x8238, 0x93b1,
  0x6b46, 0x7acf, 0x4854, 0x59dd, 0x2d62, 0x3ceb, 0x0e70, 0x1ff9,
  0xf78f, 0xe606, 0xd49d, 0xc514, 0xb1ab, 0xa022, 0x92b9, 0x8330,
  0x7bc7, 0x6a4e, 0x58d5, 0x495c, 0x3de3, 0x2c6a, 0x1ef1, 0x0f78,
];

function crc16(packet, init = 0x3692) {
  let crc = init;
  for (let i = 0; i < packet.length; i++) {
    crc = (crc >> 8) ^ CRC16_TABLE[(packet[i] ^ crc) & 0xff];
  }
  return crc;
}

// Build a DUML packet with proper CRC8 header and CRC16 body checksums
function buildDUMLPacket(cmdSet, cmd, payload = []) {
  const totalLen = 4 + 7 + payload.length + 2;
  const lenLo = totalLen & 0xff;
  const lenHi = ((totalLen >> 8) & 0x3) | 0x04; // version bits = 0x04
  const headerBytes = [0x55, lenLo, lenHi];
  const hCRC = crc8(headerBytes);
  const header = [...headerBytes, hCRC];
  const body = [0x02, 0x04, 0x01, 0x00, 0x40, cmdSet, cmd];
  // CRC16 covers entire packet (header + body + payload), init=0x3692
  const crcInput = [...header, ...body, ...payload];
  const crcVal = crc16(crcInput, 0x3692);
  return new Uint8Array([...header, ...body, ...payload, crcVal & 0xff, (crcVal >> 8) & 0xff]);
}

// Build timelapse START message (cmd=0x25)
// keyframes: array of {yaw, roll, pitch} in tenths of degrees
// durationMs: total duration in milliseconds
function buildTimelapseStartMessage(keyframes, durationMs) {
  const payload = new Uint8Array(52);
  payload[0] = 0x12; // START opcode
  payload[1] = keyframes.length; // keyframe count

  // Duration (bytes 2-5, uint32 LE)
  payload[2] = durationMs & 0xff;
  payload[3] = (durationMs >> 8) & 0xff;
  payload[4] = (durationMs >> 16) & 0xff;
  payload[5] = (durationMs >> 24) & 0xff;

  // Bytes 6-7 reserved (zeros)

  // Keyframes: 10 bytes each starting at byte 8
  // Order: yaw, roll, pitch (as in gimbal.py)
  // IMPORTANT: Values are axis-swapped from notification position:
  //   notification.pitch → keyframe.yaw
  //   notification.yaw → keyframe.roll
  //   keyframe.pitch = constant 500 (first KF) or 0 (others)
  let offset = 8;
  for (let i = 0; i < keyframes.length; i++) {
    const kf = keyframes[i];
    // Yaw (int16 LE) — from notification pitch
    const yaw = kf.yaw & 0xffff;
    payload[offset] = yaw & 0xff;
    payload[offset + 1] = (yaw >> 8) & 0xff;
    // Roll (int16 LE) — from notification yaw
    const roll = kf.roll & 0xffff;
    payload[offset + 2] = roll & 0xff;
    payload[offset + 3] = (roll >> 8) & 0xff;
    // Pitch (int16 LE) — constant per Mimo captures
    const pitch = kf.pitch & 0xffff;
    payload[offset + 4] = pitch & 0xff;
    payload[offset + 5] = (pitch >> 8) & 0xff;
    // Bytes 6-9 padding (zeros)
    offset += 10;
  }

  return buildDUMLPacket(0x04, 0x25, Array.from(payload));
}

// Build timelapse STOP message (cmd=0x25)
function buildTimelapseStopMessage() {
  const payload = new Uint8Array(52);
  payload[0] = 0x04; // STOP opcode
  return buildDUMLPacket(0x04, 0x25, Array.from(payload));
}

// Build feature control message (cmd=0x54) — sent once before timelapse start
function buildFeatureControlMessage() {
  const payload = [0x01, 0xb0, 0x04, 0x00, 0x00, 0x00, 0x00, 0x80, 0x00, 0x00, 0x00];
  return buildDUMLPacket(0x04, 0x54, payload);
}

// Build timelapse heartbeat (cmd=0x50) — sent continuously while connected
// Mimo sends this every ~1-2s; without it the gimbal ignores cmd=0x54 and cmd=0x25
function buildHeartbeatMessage() {
  return buildDUMLPacket(0x04, 0x50, [0x01, 0x04, 0x05]);
}


// DUML incoming packet buffer and parser
let rxBuffer = [];

function parseDUML(newBytes) {
  rxBuffer.push(...newBytes);
  const packets = [];

  while (rxBuffer.length >= 4) {
    const sofIdx = rxBuffer.indexOf(0x55);
    if (sofIdx === -1) { rxBuffer = []; break; }
    if (sofIdx > 0) rxBuffer = rxBuffer.slice(sofIdx);
    if (rxBuffer.length < 4) break;

    const len = rxBuffer[1] | ((rxBuffer[2] & 0x3) << 8);
    if (len < 12 || len > 256) { rxBuffer = rxBuffer.slice(1); continue; }
    if (rxBuffer.length < len) break;

    const raw = rxBuffer.slice(0, len);
    rxBuffer = rxBuffer.slice(len);

    const cmdSet = raw[9];
    const cmd = raw[10];
    const payload = raw.slice(11, len - 2);

    packets.push({
      length: len,
      senderIdx: raw[4] & 0x7,
      sender: raw[4] >> 3,
      receiverIdx: raw[5] & 0x7,
      receiver: raw[5] >> 3,
      seq: raw[6] | (raw[7] << 8),
      cmdSet,
      cmd,
      payload,
      raw,
    });
  }

  return packets;
}

function int16LE(arr, offset) {
  const val = arr[offset] | (arr[offset + 1] << 8);
  return val >= 0x8000 ? val - 0x10000 : val;
}

function describePacket(p) {
  const h = (n, w = 2) => "0x" + n.toString(16).padStart(w, "0");
  const payHex = Array.from(p.payload).map(b => b.toString(16).padStart(2, "0")).join(" ");
  let line = `cmdSet=${h(p.cmdSet)} cmd=${h(p.cmd)} seq=${p.seq} len=${p.length} payload=[${payHex}]`;

  // Battery notification
  if (p.cmdSet === 0x05 && p.cmd === 0x06 && p.payload.length >= 1) {
    line += ` → Battery ${p.payload[0]}%`;
  }

  // cmd=0x05 is the gimbal position push (fires ~1Hz): pitch, roll, yaw in tenths of degrees
  if (p.cmdSet === 0x04 && p.cmd === 0x05 && p.payload.length >= 6) {
    const pitch = (int16LE(p.payload, 0) / 10).toFixed(1);
    const roll  = (int16LE(p.payload, 2) / 10).toFixed(1);
    const yaw   = (int16LE(p.payload, 4) / 10).toFixed(1);
    let extra = "";
    if (p.payload.length > 6) {
      const extraHex = Array.from(p.payload.slice(6)).map(b => b.toString(16).padStart(2, "0")).join(" ");
      if (p.payload.length >= 8) {
        const yawBody = (int16LE(p.payload, 6) / 10).toFixed(1);
        extra = ` | bytes6+=[${extraHex}] yawBody=${yawBody}°`;
      } else {
        extra = ` | bytes6+=[${extraHex}]`;
      }
    }
    line += ` → POSITION pitch=${pitch}° roll=${roll}° yaw=${yaw}°${extra}`;
  }

  return line;
}

// ============================================================
// Connection
// ============================================================

// ============================================================
// A→B Pan helpers
// ============================================================

const sleep = ms => new Promise(r => setTimeout(r, ms));

function fmtDeg(tenths) {
  return (tenths / 10).toFixed(1) + "°";
}

function formatPos(pos) {
  if (!pos) return "—";
  return `yaw ${fmtDeg(pos.yaw)}\npitch ${fmtDeg(pos.pitch)}\nroll ${fmtDeg(pos.roll)}`;
}

function updateLiveDisplay() {
  if (!currentPosition) {
    livePositionEl.textContent = "—";
    livePositionEl.classList.add("stale");
    return;
  }
  livePositionEl.textContent =
    `yaw ${fmtDeg(currentPosition.yaw)}   pitch ${fmtDeg(currentPosition.pitch)}   roll ${fmtDeg(currentPosition.roll)}`;
  livePositionEl.classList.remove("stale");
  livePositionAgeEl.textContent = "live";
}

function getActiveWaypoints() {
  const active = [];
  for (const wp of waypoints) {
    if (!wp) break;
    active.push(wp);
  }
  return active;
}

function updatePointDisplay(index) {
  const label = "ABCD"[index];
  const pt = waypoints[index];
  const valsEl = document.getElementById(`point${label}Vals`);
  const card = document.getElementById(`point${label}Card`);
  if (!valsEl || !card) return;
  valsEl.textContent = pt ? formatPos(pt) : "—";
  card.classList.toggle("is-set", !!pt);
  if (index >= 2) {
    const clearBtn = document.getElementById(`clear${label}Btn`);
    if (clearBtn) clearBtn.style.display = pt ? "" : "none";
  }
}

function updateTimelapseControls() {
  const ready = getActiveWaypoints().length >= 2 && !timelapseRunning && !!writeChar;
  runTimelapseBtn.disabled = !ready;
}

function updateWaypointVisibility() {
  const cCard = document.getElementById("pointCCard");
  const dCard = document.getElementById("pointDCard");
  const cVisible = cCard.style.display !== "none";
  const dVisible = dCard.style.display !== "none";
  if (dVisible) {
    addWaypointBtn.style.display = "none";
  } else if (cVisible) {
    addWaypointBtn.textContent = "+ Add Point D";
    addWaypointBtn.style.display = "";
  } else {
    addWaypointBtn.textContent = "+ Add Point C";
    addWaypointBtn.style.display = "";
  }
}

function setPanStatus(msg) {
  panStatusEl.textContent = msg;
}

function setPoint(index) {
  if (!currentPosition) {
    log("No position data yet — wait for a gimbal update", "INFO");
    return;
  }
  waypoints[index] = { ...currentPosition };
  updatePointDisplay(index);
  updateTimelapseControls();
  const label = "ABCD"[index];
  log(`Point ${label} set: yaw=${fmtDeg(currentPosition.yaw)} pitch=${fmtDeg(currentPosition.pitch)} roll=${fmtDeg(currentPosition.roll)}`, "INFO");
}

function clearPoint(index) {
  if (index < 2) return;
  for (let i = index; i < MAX_WAYPOINTS; i++) {
    waypoints[i] = null;
    const lbl = "ABCD"[i];
    const card = document.getElementById(`point${lbl}Card`);
    if (card && i >= 2) card.style.display = "none";
  }
  updateTimelapseControls();
  updateWaypointVisibility();
  log(`Point ${"ABCD"[index]}+ cleared.`, "INFO");
}

async function runTimelapse() {
  const active = getActiveWaypoints();
  if (active.length < 2 || timelapseRunning) return;
  timelapseRunning = true;
  runTimelapseBtn.disabled = true;
  stopTimelapseBtn.style.display = "inline-block";
  updateTimelapseControls();

  const durationMs = Math.round((parseFloat(timelapseDurationInput.value) || 60) * 1000);

  try {
    // Step 1: Send heartbeats (cmd=0x50) — gimbal requires warm-up before accepting commands
    // Mimo sends heartbeats continuously from connection; we simulate with multiple sends
    for (let i = 0; i < 3; i++) {
      const msg50 = buildHeartbeatMessage();
      await writeMessage(msg50);
      log(`Tx heartbeat (0x50): ${toHex(msg50)}`, "TX");
      await sleep(500);
      if (!timelapseRunning) { setPanStatus("Stopped."); return; }
    }

    // Step 2: Send feature control (cmd=0x54)
    const featureMsg = buildFeatureControlMessage();
    await writeMessage(featureMsg);
    log(`Tx feature control (0x54): ${toHex(featureMsg)}`, "TX");
    await sleep(200);

    if (!timelapseRunning) { setPanStatus("Stopped."); return; }

    // Step 3: Send timelapse start command (cmd=0x25)
    // Axis swap per test_timelapse.py: notification.pitch → kf.yaw, notification.yaw → kf.roll
    // kf.pitch = 500 for first keyframe, 0 for all others (per 4-point Mimo capture)
    const keyframes = active.map((wp, i) => ({
      yaw: wp.pitch,   // notification pitch → timelapse yaw
      roll: wp.yaw,    // notification yaw → timelapse roll
      pitch: i === 0 ? 500 : 0,  // first=500, others=0
    }));
    const labels = active.map((_, i) => "ABCD"[i]).join("→");

    setPanStatus(`Starting timelapse ${labels}: ${durationMs}ms...`);
    log(`Timelapse ${labels}: duration=${durationMs}ms, waypoints: ${active.map((wp, i) => `${"ABCD"[i]}=(y${fmtDeg(wp.yaw)},p${fmtDeg(wp.pitch)},r${fmtDeg(wp.roll)})`).join(", ")}`, "INFO");
    log(`Keyframes (axis-swapped): ${keyframes.map((kf, i) => `KF${i}=(y${fmtDeg(kf.yaw)},r${fmtDeg(kf.roll)},p${fmtDeg(kf.pitch)})`).join(", ")}`, "INFO");

    const msg = buildTimelapseStartMessage(keyframes, durationMs);
    await writeMessage(msg);
    log(`Tx timelapse start (0x25): ${toHex(msg)}`, "TX");

    setPanStatus("Timelapse running...");

    // Step 4: During timelapse, send heartbeat + feature control every ~1s
    featureControlInterval = setInterval(async () => {
      if (!timelapseRunning) {
        clearInterval(featureControlInterval);
        featureControlInterval = null;
        return;
      }
      try {
        const hb = buildHeartbeatMessage();
        await writeMessage(hb);
        log(`Tx heartbeat (0x50): ${toHex(hb)}`, "TX");
        const fcMsg = buildFeatureControlMessage();
        await writeMessage(fcMsg);
        log(`Tx feature control (0x54): ${toHex(fcMsg)}`, "TX");
      } catch (err) {
        log(`Periodic send failed: ${err.message}`, "ERR");
      }
    }, 1000);

  } catch (err) {
    log(`Timelapse failed: ${err.message || err}`, "ERR");
    setPanStatus("Timelapse failed.");
    if (featureControlInterval) {
      clearInterval(featureControlInterval);
      featureControlInterval = null;
    }
    timelapseRunning = false;
    stopTimelapseBtn.style.display = "none";
    updateTimelapseControls();
  }
}

async function stopTimelapse() {
  if (!timelapseRunning) return;

  if (featureControlInterval) {
    clearInterval(featureControlInterval);
    featureControlInterval = null;
  }

  const msg = buildTimelapseStopMessage();
  try {
    await writeMessage(msg);
    log(`Tx timelapse stop (0x25): ${toHex(msg)}`, "TX");
  } catch (err) {
    log(`Timelapse stop failed: ${err.message || err}`, "ERR");
  }
  timelapseRunning = false;
  stopTimelapseBtn.style.display = "none";
  setPanStatus("Timelapse stopped.");
  updateTimelapseControls();
}

// ============================================================
// Connection state
// ============================================================

function setStatus(connected, text) {
  statusDot.classList.toggle("connected", connected);
  statusText.textContent = text;
  connectBtn.disabled = connected;
  disconnectBtn.disabled = !connected;
  rotateBtn.disabled = !connected;
  sweepBtn.disabled = !connected;
  document.querySelectorAll(".set-point-btn").forEach(b => b.disabled = !connected);
  if (!connected) {
    currentPosition = null;
    waypoints = [null, null, null, null];
    updateLiveDisplay();
    updateTimelapseControls();
  }
}

// Console logging throttle for position updates (1/sec max)
let lastPosConsoleLog = 0;

function log(message, category = "INFO") {
  const timestamp = new Date().toLocaleTimeString();
  const formatted = `[${timestamp}] ${message}`;
  logEl.textContent = formatted + "\n" + logEl.textContent;

  // Mirror to console with prefix for Chrome tools filtering
  // Throttle POS category to 1/sec to reduce noise
  if (category === "POS") {
    const now = Date.now();
    if (now - lastPosConsoleLog < 1000) return;
    lastPosConsoleLog = now;
  }
  console.log(`[OSMO:${category}] ${formatted}`);
}

function toHex(byteArray) {
  return Array.from(byteArray)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join(" ");
}

async function connect() {
  if (!navigator.bluetooth) {
    log("Web Bluetooth not supported in this browser.", "ERR");
    return;
  }

  const nameFilter = nameFilterInput.value.trim();
  const options = {
    optionalServices: [SERVICE_UUID],
  };

  if (nameFilter) {
    options.filters = [{ namePrefix: nameFilter }];
  } else {
    options.acceptAllDevices = true;
  }

  try {
    device = await navigator.bluetooth.requestDevice(options);
    device.addEventListener("gattserverdisconnected", onDisconnected);

    server = await device.gatt.connect();
    const service = await server.getPrimaryService(SERVICE_UUID);
    notifyChar = await service.getCharacteristic(NOTIFY_UUID);
    writeChar = await service.getCharacteristic(WRITE_UUID);

    await notifyChar.startNotifications();
    notifyChar.addEventListener("characteristicvaluechanged", handleNotify);

    rxBuffer = [];
    setStatus(true, `Connected to ${device.name || "device"}`);
    log("Connected — watching for incoming DUML packets…", "INFO");
  } catch (err) {
    log(`Connect failed: ${err.message || err}`, "ERR");
    setStatus(false, "Disconnected");
  }
}

async function disconnect() {
  stopSweep();
  if (notifyChar) {
    try {
      await notifyChar.stopNotifications();
    } catch (err) {
      log(`Stop notify failed: ${err.message || err}`, "ERR");
    }
  }
  if (device?.gatt?.connected) {
    device.gatt.disconnect();
  }
  setStatus(false, "Disconnected");
}

function onDisconnected() {
  stopSweep();
  setStatus(false, "Disconnected");
  log("Device disconnected.", "INFO");
}

// ============================================================
// Notify handler — log raw bytes + decode DUML
// ============================================================

function handleNotify(event) {
  const value = new Uint8Array(event.target.value.buffer);
  log(`Rx raw: ${toHex(value)}`, "RX");

  const packets = parseDUML(Array.from(value));
  for (const p of packets) {
    // Position push (cmdSet=0x04, cmd=0x05) uses POS category (throttled in console)
    const isPositionPush = p.cmdSet === 0x04 && p.cmd === 0x05;
    log(`Rx pkt: ${describePacket(p)}`, isPositionPush ? "POS" : "RX");

    // Capture live position from the 1Hz position push
    if (isPositionPush && p.payload.length >= 6) {
      currentPosition = {
        pitch: int16LE(p.payload, 0),
        roll:  int16LE(p.payload, 2),
        yaw:   int16LE(p.payload, 4),
      };
      lastPositionTime = Date.now();
      updateLiveDisplay();
      updateTimelapseControls();
      const rawHex = Array.from(p.payload).map(b => b.toString(16).padStart(2, "0")).join(" ");
      const rawPushEl = document.getElementById("rawPush");
      if (rawPushEl) rawPushEl.textContent = `raw push (${p.payload.length}B): ${rawHex}`;
    }
  }
}

// ============================================================
// Sending
// ============================================================

function int16LEBytes(value) {
  const view = new DataView(new ArrayBuffer(2));
  view.setInt16(0, value, true);
  return [view.getUint8(0), view.getUint8(1)];
}

function buildRotateMessage({ yaw, pitch, roll, time, mode }) {
  const isSpeed = mode === "speed";
  const cmd = isSpeed ? 0x0c : 0x14;
  const modeByte = mode === "relative" ? 0x04 : mode === "absolute" ? 0x05 : 0x80;

  const payload = [
    ...int16LEBytes(yaw),
    ...int16LEBytes(roll),
    ...int16LEBytes(pitch),
    modeByte,
    time & 0xff,
  ];

  return buildDUMLPacket(0x04, cmd, payload);
}

async function writeMessage(message) {
  if (!writeChar) {
    log("Write characteristic not available.", "ERR");
    return;
  }

  const chunkSize = 20;
  for (let offset = 0; offset < message.length; offset += chunkSize) {
    const chunk = message.slice(offset, offset + chunkSize);
    if (writeChar.properties.writeWithoutResponse) {
      await writeChar.writeValueWithoutResponse(chunk);
    } else {
      await writeChar.writeValue(chunk);
    }
  }
}

async function sendRotate() {
  const yaw = Math.round((parseFloat(yawInput.value) || 0) * 10);
  const pitch = Math.round((parseFloat(pitchInput.value) || 0) * 10);
  const roll = Math.round((parseFloat(rollInput.value) || 0) * 10);
  const time = Math.max(
    0,
    Math.min(255, Math.round((parseFloat(timeInput.value) || 0) * 10))
  );
  const mode = modeInput.value;

  const msg = buildRotateMessage({ yaw, pitch, roll, time, mode });
  try {
    await writeMessage(msg);
    log(`Tx: ${toHex(msg)}`, "TX");
  } catch (err) {
    log(`Write failed: ${err.message || err}`, "ERR");
  }
}

// ============================================================
// Sweep
// ============================================================

function startSweep() {
  if (sweepTimer) return;
  sweepBtn.textContent = "Stop Sweep";
  sweepTimer = setInterval(async () => {
    const yaw = sweepDir > 0 ? 450 : -450;
    sweepDir *= -1;
    const msg = buildRotateMessage({ yaw, pitch: 0, roll: 0, time: 10, mode: "relative" });
    try {
      await writeMessage(msg);
      log(`Tx: ${toHex(msg)}`, "TX");
    } catch (err) {
      log(`Sweep failed: ${err.message || err}`, "ERR");
    }
  }, 1500);
}

function stopSweep() {
  if (sweepTimer) {
    clearInterval(sweepTimer);
    sweepTimer = null;
    sweepBtn.textContent = "Start Sweep";
  }
}

// ============================================================
// Event listeners
// ============================================================

connectBtn.addEventListener("click", connect);
disconnectBtn.addEventListener("click", disconnect);
rotateBtn.addEventListener("click", sendRotate);
clearLogBtn.addEventListener("click", () => { logEl.textContent = ""; });

document.getElementById("setABtn").addEventListener("click", () => setPoint(0));
document.getElementById("setBBtn").addEventListener("click", () => setPoint(1));
document.getElementById("setCBtn").addEventListener("click", () => setPoint(2));
document.getElementById("setDBtn").addEventListener("click", () => setPoint(3));
document.getElementById("clearCBtn").addEventListener("click", () => clearPoint(2));
document.getElementById("clearDBtn").addEventListener("click", () => clearPoint(3));
runTimelapseBtn.addEventListener("click", runTimelapse);
stopTimelapseBtn.addEventListener("click", stopTimelapse);
addWaypointBtn.addEventListener("click", () => {
  const cCard = document.getElementById("pointCCard");
  const dCard = document.getElementById("pointDCard");
  if (cCard.style.display === "none") { cCard.style.display = ""; }
  else if (dCard.style.display === "none") { dCard.style.display = ""; }
  updateWaypointVisibility();
});

sweepBtn.addEventListener("click", () => {
  if (sweepTimer) {
    stopSweep();
  } else {
    startSweep();
  }
});

setStatus(false, "Disconnected");
