# Osmo Mobile BLE Protocol Notes

Reverse-engineered from BLE traffic on an Osmo Mobile 3. Tested on OM2, OM3, OM4.

---

## BLE Service / Characteristics

| Role    | UUID                                   |
|---------|----------------------------------------|
| Service | `0000FFF0-0000-1000-8000-00805F9B34FB` |
| Notify  | `0000FFF4-0000-1000-8000-00805F9B34FB` |
| Write   | `0000FFF5-0000-1000-8000-00805F9B34FB` |

Requires Chromium over HTTPS or localhost (Web Bluetooth API).

---

## DUML Packet Format

All messages use DJI's proprietary DUML framing:

```
[0x55] [lenLo] [lenHi] [CRC8]   ← 4-byte header (CRC8 covers first 3 bytes, seed 0x77)
[src]  [dst]   [seqLo] [seqHi] [attrib] [cmdSet] [cmd]  ← 7-byte body
                              ↑ 0x40 = "command requiring ACK" (convention only)
[...payload...]
[CRC16 Lo] [CRC16 Hi]            ← CRC16 covers entire packet (header+body+payload), init 0x3692
```

- `lenHi` top 2 bits are version flags (`0x04` typical)
- src/dst for commands we send: `0x02` / `0x04`
- src/dst on received packets: `0xE5` / `0x02`

### Hardware-Verified Protocol Behaviors (2026-04-06)

These findings were verified by hardware tests on OM3 (`experiments/test_*.py`):

| Field | Finding | Test |
|-------|---------|------|
| **Sequence number** | Static seq=1 works — gimbal accepts repeated identical seq values | `test_sequence_number.py --static` |
| **Attribute byte** | Both 0x00 and 0x40 work — gimbal executes commands regardless of attr | `test_attribute_byte.py` |
| **cmd=0x2b (timelapse enable)** | OPTIONAL — timelapse works without sending this command | `test_timelapse_minimal.py --skip-enable` |
| **cmdSet=0xEE cmd=0x02 (mode cmd)** | OPTIONAL — timelapse works without this periodic command | `test_timelapse_minimal.py --skip-mode-cmd` |
| **Timelapse keyframe limit** | **5 max** — firmware accepts 5 keyframes (58B), rejects 6 (NAK=0x01) | `test_waypoint_limit.py` |

**Implications:**
- The `0x40` attribute byte is a convention (documented as "requires ACK") but not enforced by hardware
- Sequence number can be hardcoded to 1 for simpler implementations (app.js does this)
- Minimal timelapse requires only: heartbeat (cmd=0x50), feature control (cmd=0x54), and timelapse start/stop (cmd=0x25)

---

## Known Packets

### Rotate / Move (send)

- **cmdSet=0x04, cmd=0x14** (position mode: relative/absolute) or **cmd=0x0c** (speed mode)
- Payload (8 bytes):

```
[yaw lo]   [yaw hi]    ← int16 LE, tenths of degrees
[roll lo]  [roll hi]   ← int16 LE, tenths of degrees
[pitch lo] [pitch hi]  ← int16 LE, tenths of degrees
[mode]                 ← 0x04=relative, 0x05=absolute, 0x80=speed
[time]                 ← uint8, tenths of seconds (max 255 = 25.5s)
```

Note payload order is **yaw, roll, pitch** — opposite of the position notification.

### Position Push (receive, ~1Hz)

- **cmdSet=0x04, cmd=0x05**
- Payload: **45 bytes** confirmed empirically on OM3 (previously assumed 6 minimum)

```
[pitch lo] [pitch hi]  ← int16 LE, tenths of degrees  (bytes 0-1)
[roll lo]  [roll hi]   ← int16 LE, tenths of degrees  (bytes 2-3)
[yaw lo]   [yaw hi]    ← int16 LE, tenths of degrees  (bytes 4-5)
[yawB lo]  [yawB hi]   ← int16 LE, tenths of degrees  (bytes 6-7)  ← YawRelativeToBody candidate
[???]      [???]       ← bytes 8-9, changes with handle motion
[???]      [???]       ← bytes 10-11, observed static
...                    ← bytes 12-44, unparsed (timestamp, quaternion, IMU, flags)
```

Note payload order is **pitch, roll, yaw** — opposite of the rotate command.

#### Bytes 6-7: YawRelativeToBody (empirical finding, 2026-04-04)

In **Follow mode**, bytes 6-7 remain **constant** (~13.0° on test session) while the camera tracks the handle — consistent with `KeyYawRelativeToBodyHeadingPush` being a camera-to-handle angular offset. In **Lock mode**, this value should swing as the handle rotates while the camera stays world-fixed. This is the key field for yaw capture in Lock mode — it gives the handle position relative to the locked camera direction without needing world-frame calibration.

Bytes 8-9 change in the opposite direction to bytes 4-5 with equal magnitude, suggesting they may be a related frame transform or velocity field.

#### Coordinate system offset

The notification coordinate space differs from the absolute rotate command space. On the tested OM3, at absolute commanded position (0°, 0°, 0°):

| Axis  | Notification reads |
|-------|--------------------|
| Yaw   | ≈ −91°             |
| Pitch | ≈ −179.9°          |
| Roll  | ≈ 0°               |

**Relative changes are accurate in both spaces.** Always use relative moves when working from captured positions.

### Background / Polling (constant noise)

These appear in every capture at high frequency and are not event-driven:

| Direction | cmdSet | cmd  | Payload | Notes |
|-----------|--------|------|---------|-------|
| send      | 0x00   | 0x00 | `02 00` | Heartbeat / ACK |
| send      | 0x04   | 0x10 | `69` or `22` | `dji_gimbal_read_params` — phone polls gimbal params in a repeating cycle |
| recv      | 0x04   | 0x50 | `01 04 05` | `dji_gimbal_gimbal_system_param` — periodic system status push from gimbal |

A variant payload `00 04 01 00` for cmd=0x50 was observed once at the start of an A→B pan — may encode a mode/state change event.

### Battery (receive, ~1Hz)

- **cmdSet=0x05, cmd=0x06**
- `payload[0]` = battery percentage (0–100)

### Handheld Stick State (receive, high frequency)

- **cmdSet=0x04, cmd=0x57**
- Confirmed from `misc/capture.py` packet comment: `55 13 04 03 | 04 02 38 61 20 | 04 57 | 00 00 00 00 3a f5 | 16 07  Handheld Stick State Get/Push`
- Previously misidentified as generic "Status push"
- 6-byte payload; carries physical joystick position, button events, and stick control flags (see `gimbal_handheld_stick_state_push` struct below)
- Byte[4]: button/trigger state — `0x01` idle, `0x03` mode button, `0x11` trigger press
  - bit 1 (0x02): mode button
  - bit 4 (0x10): trigger
  - Record and zoom buttons do NOT produce BLE notifications — they likely communicate directly with the camera
- Last byte briefly changes to `0xC0` when a command is received by the gimbal

### Position Push — unparsed fields (bytes 6+)

The cmd=0x05 position push is backed by the `dji_gimbal_push_status` struct (confirmed from `libdjisdk_jni.so`). We currently parse only bytes 0–5. The SDK exposes additional fields from the same packet:

- `KeyGimbalModePush` — current work mode (follow / lock / FPV)
- `KeyYawRelativeToBodyHeadingPush` — **yaw relative to the handle** (not world space). This is the field that stays constant in Pan Follow mode and IS the usable yaw when in Lock mode.
- `KeyGimbalJointAttitudePush` — joint-space angles (motor encoders, not stabilized output)
- `KeyGimbalCurrentAttitudePush` — stabilized output attitude
- `KeyGimbalAttitudeQuaternionPush` — full quaternion orientation
- `KeyGimbalTrimValuePush`, `KeyLimitationStatePush`, `KeyGimbalHandHeldDirectionPush`, etc.

**Empirical findings (2026-04-04, OM3):** Full payload is 45 bytes. Bytes 6-7 stay constant in Follow mode; candidate for `KeyYawRelativeToBodyHeadingPush`. Bytes 8-9 change with equal magnitude and opposite sign to yaw (bytes 4-5). Bytes 12-15 appear to be a counter or timestamp. Remaining fields (bytes 16-44) unparsed.

**Empirical findings (2026-04-04, capture session 2):** YawBody (bytes 6-7) showed 0.0° spread in **both** Follow and Lock steps (constant at 13.0°). This indicates Lock mode was not actually engaged during that session — the cmd=0x4C mode switch payload may still be incorrect. Byte-diff between Follow and Lock attitude samples (bytes 8–44): bytes 12–13 differ (likely timestamp), and bytes 24, 25, 28, 32, 36 also differ. Byte 36 (`0x4f` Follow vs `0x53` Lock) is a candidate for `KeyGimbalModePush` — the ASCII values spell 'O' and 'S' which is suspicious; more likely a coincidence. Needs re-test with confirmed Lock engagement.

**TODO:** Confirm bytes 6-7 = `YawRelativeToBody` by testing in Lock mode with confirmed mode switch. Narrow `KeyGimbalModePush` to byte 36 (or nearby) once Lock is confirmed.

### Unknown Push: cs=0x04 cmd=0x1c (receive, trigger event)

- 1-byte payload; observed value `0x27` on trigger press
- Appears once at trigger press — likely a one-shot button event notification
- Not in the SDK command table; candidate for `KeyGimbalTriggerButtonExecutionEvent` or similar

### Unknown Push: cs=0x04 cmd=0x19 (receive, periodic state)

- 4-byte payload; byte[0] toggles between `0x10` (trigger held) and `0x14` (trigger released) — bit 2 (0x04) encodes trigger release state
- Not in the SDK command table; candidate for gimbal state/mode notification
- Relationship to cmd=0x19 in other cmdSets unknown

### Unknown Push: cs=0xee cmd=0x02 (receive, high frequency)

Observed in every capture step from step 8 onward. 7-byte payload. Byte[6] (last byte) appears to encode a state/mode flags field:

| Last byte | Context |
|-----------|---------|
| `0x04`    | Function button pressed |
| `0x00`    | Joystick movement / idle |
| `0x0c`    | A→B mode loaded (after cmd=0x25 start) |
| `0x2c`    | A→B pan actively executing |

Bytes 2–5 are constant across all observations: `00 00 80 3f` (= 1.0 as IEEE 754 LE float).
Byte 0 alternates between `0x26` and `0x32`; byte 1 constant at `0x43`.
cmdSet=0xee is not in the known DJI cmdSet list — this may be an internal component push or a non-standard framing artifact. Needs further investigation.

### Unknown Push: cs=0x03 cmd=0xda (receive, sporadic)

Payload always `[05 ff ff ff ff]` (5 bytes). Appears during button press (step 8) and joystick steps. The `ff ff ff ff` suffix may represent four signed -1 values (joystick axes at neutral/no-input). Candidate for stick state or button event push, but direction confirmation needed.

### Lock Status Push (receive, unknown cmd)

A separate push struct (`dji_gimbal_gimbal_lock_status_push`) carries:
- `KeyIsInSelfieMode`
- `KeyIsInFlashlightMode`
- `KeyCameraPortraitState`
- `KeyGimbalException`

This push fires when lock-related state changes. Cmd number not yet determined — needs empirical logging.

### Handheld Stick State Push (receive, cmd=0x57)

`gimbal_handheld_stick_state_push` carries physical joystick and button state:
- `KeyHandheldStickPosition`
- `KeyHandheldStickHorizontalDirection`
- `KeyHandheldStickVerticalDirection`
- `KeyGimbalTriggerButtonExecutionEvent`
- `KeyGimbalFunctionButtonExecutionEvent`
- `KeyGimbalZoomWideButtonExecutionEvent` / `KeyGimbalZoomTelephotoButtonExecutionEvent`
- `KeyStickGimbalControlEnabled`

Knowing when the trigger is held (momentary Lock) could automate the yaw-capture workaround entirely.

---

## cmdSet=0x04 Full Command Table (from DJI SDK native library)

Extracted from C++ template symbol names in `libdjisdk_jni.so`. These are all request/response command pairs for cmdSet=0x04.

| cmd (dec) | cmd (hex) | SDK Name |
|---|---|---|
| 1 | 0x01 | `dji_gimbal_set_motion_control` |
| 7 | 0x07 | `dji_gimbal_set_roll_trimming_adjust` |
| 8 | 0x08 | `dji_gimbal_auto_calibration` |
| 10 | 0x0A | `dji_gimbal_set_control_gimbal_angle` |
| **12** | **0x0C** | **`dji_gimbal_set_cmd_custom_ctrl_speed`** ← our position-mode rotate |
| 13 | 0x0D | `dji_gimbal_set_turn_on_off_control` |
| 15 | 0x0F | `dji_gimbal_set_user_params` |
| 16 | 0x10 | `dji_gimbal_read_params` |
| 18 | 0x12 | `dji_gimbal_get_message_subscription` |
| 19 | 0x13 | `dji_gimbal_reset_default_params` |
| **20** | **0x14** | **`dji_gimbal_set_control_gimbal_angle_ex`** ← our speed-mode rotate |
| 30 | 0x1E | `dji_gimbal_set_subscribe` ← subscribe to push notification types |
| 31 | 0x1F | `dji_gimbal_gimbal_rw_sn_code` |
| 37 | 0x25 | `dji_gimbal_set_gimbal_timelapse_control` |
| 49 | 0x31 | `dji_gimbal_set_ronin_params` |
| 50 | 0x32 | `dji_gimbal_get_rollin_params` |
| 58 | 0x3A | `dji_gimbal_set_coordinate_system_rotate` |
| 64 | 0x40 | `dji_gimbal_action_gimbal_adjust` (balance/concentricity) |
| **76** | **0x4C** | **`dji_gimbal_set_work_mode_and_return_center`** ← **MODE SWITCH** |
| 80 | 0x50 | `dji_gimbal_gimbal_system_param` |
| 82 | 0x52 | `dji_gimbal_camera_atti` |
| 84 | 0x54 | `dji_gimbal_gimbal_feature_control` |
| 88 | 0x58 | `dji_gimbal_set_stick_control_enable` |
| 103 | 0x67 | `dji_gimbal_set_gimbal_esc_extern_command` |
| 104 | 0x68 | `dji_gimbal_cali_data_exist` |
| 106 | 0x6A | `dji_gimbal_control_para_calibration` |
| 107 | 0x6B | `dji_gimbal_extern_req_status_push` |
| 109 | 0x6D | `dji_gimbal_gimbal_path_control` |

Push notifications (device→host, no SDK template) observed so far: cmd=0x05 (attitude), cmd=0x57 (handheld stick state — corrected from "status"), cs=0xee cmd=0x02 (state flags push), cs=0x03 cmd=0xda (unknown, sporadic). Additional pushes (lock status, calibration status, adjust status) use cmd numbers not yet identified.

**Empirical observation (2026-04-04):** cmd=0x25 (`dji_gimbal_set_gimbal_timelapse_control`) is the command Mimo uses for A→B pan — not cmd=0x6D (`dji_gimbal_gimbal_path_control`) as previously assumed. cmd=0x54 (`dji_gimbal_gimbal_feature_control`) is sent repeatedly during A→B execution alongside cmd=0x25.

---

## A→B Pan Implementation

### How Mimo does it (confirmed, 2026-04-04)

Mimo uses **cmdSet=0x04, cmd=0x25** (`dji_gimbal_set_gimbal_timelapse_control`) — not cmd=0x6D as the SDK name `gimbal_path_control` might suggest.

#### Payload Structure (variable size)

**START command (opcode=0x12):**
```
Byte 0:     Opcode (0x12 = start)
Byte 1:     Keyframe count (1-5 supported; firmware limit)
Bytes 2-5:  Duration in milliseconds (uint32 LE)
Bytes 6-7:  Reserved (zeros)
Bytes 8+:   Keyframes, 10 bytes each:
            [0-1] Yaw   (int16 LE, tenths of degrees)
            [2-3] Roll  (int16 LE, tenths of degrees)
            [4-5] Pitch (int16 LE, tenths of degrees)
            [6-9] Padding (zeros)

Total payload size: 8 + (keyframe_count × 10) bytes
  - 4 keyframes: 48 bytes (Mimo default)
  - 5 keyframes: 58 bytes (firmware max)
```

**Example capture (A→B→C path, 60s duration):**
```
12 03 60 ea 00 00 00 00   ← opcode=0x12, count=3, duration=60000ms
16 f9 8e fd f4 01 00 00   ← KF1 (A): yaw=-177.0° roll=-62.6° pitch=50.0°
00 00 47 fa 0f 01 00 00   ← KF2 (B): yaw=-146.5° roll=27.1° pitch=0.0°
00 00 00 00 72 f9 c3 01   ← KF3 (C): yaw=-167.8° roll=45.1° pitch=0.0°
00 00 00 00 00 00 ...     ← remaining zeros
```

**STOP command (opcode=0x04):**
```
04 00 00 00 00 00 ...     ← opcode=0x04, rest zeros (52 bytes total)
```

#### Notes

- **Keyframe limit: 5 max** (firmware constraint, verified 2026-04-06)
  - Mimo app uses only 4 keyframes (conservative limit)
  - 5 keyframes (58-byte payload) accepted with ACK, gimbal moves correctly
  - 6 keyframes (68-byte payload) rejected with NAK (response byte `0x01`)
  - WARNING: Setting count field > actual keyframes causes firmware to read garbage memory beyond payload, resulting in erratic movement
- Payload size is variable: 8-byte header + (keyframe_count × 10 bytes)
- Photo interval (e.g., 0.5s) is a camera setting, not encoded in gimbal commands
- Positions use the same coordinate space as cmd=0x05 attitude push
- During execution, **cmd=0x54** (`dji_gimbal_gimbal_feature_control`) is sent repeatedly with payload `[01 b0 04 00 00 00 00 80 00 00 00]` — likely a keep-alive or status sync

#### Minimal Command Set (verified 2026-04-06)

Hardware testing shows timelapse works with only:
1. **Heartbeat** (cmd=0x50) — required, continuous
2. **Feature control** (cmd=0x54) — required before and during timelapse
3. **Timelapse start** (cmd=0x25, opcode=0x12)
4. **Timelapse stop** (cmd=0x25, opcode=0x04)

**Optional commands** (Mimo sends them but gimbal works without):
- cmd=0x2b (timelapse enable) — can be skipped
- cmdSet=0xEE cmd=0x02 (mode command) — can be skipped

#### Axis Mapping (cmd=0x25 vs cmd=0x05)

**IMPORTANT:** The timelapse command (cmd=0x25) uses a different axis mapping than the position notification (cmd=0x05):

| Timelapse field | Notification field | Physical meaning |
|-----------------|-------------------|------------------|
| Yaw | Pitch | Tilt angle |
| Roll | Yaw | Pan angle |
| Pitch | (unused) | Horizontal motion |

When constructing keyframes from captured position notifications:
```
timelapse_yaw   = notification.pitch  (tilt)
timelapse_roll  = notification.yaw    (pan)
timelapse_pitch = 500 for first keyframe, 0 for others (observed in Mimo capture)
```

Evidence: HCI captures show notification pitch values (~-173° to -180°) appearing in the timelapse yaw field, while the notification yaw values (~1.8° to -3.3°) appear in the timelapse roll field.

### Why relative moves

Because of the coordinate system offset above, A→B panning must use **relative moves**, not absolute. Capture Point A and B from the live position feed, then command the delta.

### 25.5s hardware cap

The `time` field is a single byte (0–255 tenths of seconds), so the maximum per-command duration is **25.5s**. For longer pans, split into segments of ≤24.5s (slight buffer). At each segment boundary, re-read the live position for drift correction.

### Drift correction

At each segment start, read the current live position and recompute the remaining delta to B:

```
segYaw   = (B.yaw   - currentPos.yaw)   / remainingSegments
segPitch = (B.pitch - currentPos.pitch) / remainingSegments
```

Send each segment 400ms before the previous one ends for seamless motion (except the final segment, which gets a 500ms tail).

---

## Gimbal Modes & the Yaw Capture Problem

### Osmo Mobile 3 modes

| Mode        | Yaw   | Pitch  | Roll        |
|-------------|-------|--------|-------------|
| Pan Follow  | Follows handle | Follows handle | Stabilized |
| Tilt Lock   | Follows handle | Locked to world | Stabilized |
| FPV         | Follows handle | Follows handle | Follows handle |
| Lock        | Locked to world | Locked to world | Stabilized |

### Why yaw capture doesn't work in Pan Follow mode

In Pan Follow mode (the default), the position notification's yaw is reported **relative to the handle's current forward direction**, not in world space. The gimbal motor keeps the camera aligned with the handle, so `currentPosition.yaw` stays at the same constant (~−91° on OM3) regardless of which direction the handle is physically pointing.

**Result**: physically panning from position A to B captures the same yaw value for both points → delta = 0 → no yaw movement commanded. Pitch works because tilting the handle produces a real deviation in the notification.

### Switching to Lock mode on the OM3

**Physical (momentary only):** Hold the trigger button — all axes lock to world space for as long as you hold it. Releasing returns to Pan Follow. This is not a persistent toggle.

**Persistent via DJI Mimo app:** The app can set Follow, Tilt-Lock, FPV, or Lock persistently. The BLE command it sends has not yet been identified.

**BLE command (confirmed from SDK, payload TBD):** From `libdjisdk_jni.so` symbol analysis, the mode switch command is **cmdSet=0x04, cmd=0x4C** (`dji_gimbal_set_work_mode_and_return_center`). The "and return center" in the name suggests it also recenters the gimbal when switching modes. Payload format not yet determined — needs empirical testing via the raw hex probe. Previous candidate cmd=0x04 was incorrect.

### Workarounds for yaw

1. **Manual numeric entry** (works today): set yaw values via the angle steppers. Absolute rotate commands reliably control yaw regardless of follow mode.
2. **Trigger-hold capture** (two-handed): hold the trigger to enter momentary Lock, tap "Set A" with the other hand, release, pan to B, hold trigger again, tap "Set B".
3. **Persistent Lock via BLE** (partially investigated): cmd=0x4C with 1-byte payloads `[0x00]`–`[0x06]` all result in **Follow mode** on OM3 — none triggered Lock. Payload encoding unknown; may require a 2-byte payload, a different byte range, or a different cmd entirely. The "return to center" behaviour in the cmd name was not consistently observed either.
4. **Parse YawRelativeToBodyHeading from cmd=0x05** (promising): bytes 6-7 of the position push are constant in Follow mode (~13° offset), consistent with handle-relative yaw. **If Lock mode can be activated, bytes 6-7 become the usable yaw for A→B pan capture** without any absolute coordinate calibration.

---

## References

- [alkersan/om-research](https://github.com/alkersan/om-research) — original DUML reverse engineering
- [DJI Forum: Osmo Mobile 3 Tilt AND Pan Lock Mode](https://forum.dji.com/thread-202267-1-1.html)
- [DJI Forum: OSMO Mobile Trigger Lock Mode](https://forum.dji.com/thread-131333-1-1.html)
