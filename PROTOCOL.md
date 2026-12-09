# JieLi RCSP — Protocol Reference

Normative wire-level specification of the JieLi RCSP earbud control protocol,
verified against a live **HOCO EQ34 Plus ANC** (JieLi **AC697x**, VID `0x05D6`)
and implemented in [`openrcsp_sdk`](README.md).

Every statement is tagged:

* **[V]** verified against the real device (live traffic or decoded HCI capture)
* **[S]** verified against decompiled app reference only
* **[?]** inferred / still open

### Contents

1. [Identity](#1-identity)
2. [Transports](#2-transports)
3. [Frame format](#3-frame-format--v)
4. [Opcodes](#4-opcodes)
5. [Settings channel: 0x07 / 0x08](#5-settings-channel-0x07--0x08--v)
6. [FunctionCmd (0x0E) — remote keys and media](#6-functioncmd-0x0e--remote-keys-and-media--s)
7. [EQ — the tuning data](#7-eq--the-tuning-data)
8. [Other verified features](#8-other-verified-features)
9. [Status / error codes](#9-status--error-codes)
10. [Session flows](#10-session-flows)
11. [Implementation guide](#11-implementation-guide-linux--any-platform)
12. [Verification status](#12-verification-status)
13. [Appendix — tooling and evidence](#13-appendix--tooling-and-evidence)

---

## 1. Identity

| Fact | Value | Tag |
|---|---|---|
| Bluetooth name | `HOCO EQ34 Plus ANC` | [V] |
| Class / icon | `0x00240404`, `audio-headset` | [V] |
| VID / Modalias | `bluetooth:v05D6p000A` → **JieLi `JL_VID = 1494 (0x05D6)`** | [V] |
| Manufacturer AD key | `0x05d6` | [V] |
| Chip platform | **AC697x** — device reports projectCode `jl_sdk_ac697_publish` | [V] |
| RCSP protocol version | **2.0** (LTV type 0 = `0x20`) | [V] |
| Device MTU | send `272` (0x0110), receive `540` (0x021C) | [V] |
| Auth key | `hE9yfseX6UdK7rFh` (16 ASCII bytes, LTV type 11) | [V] |
| Auth required for EQ/settings | **no** (no auth exchange in the captured session) | [V] |

---

## 2. Transports

### 2.1 SPP / RFCOMM — the *actual* app channel  **[V]**

```
L2CAP PSM        0x0003 (RFCOMM)
RFCOMM DLCI      2  (address octet 0x09 device→host, 0x0B host→device)
RFCOMM channel   1                      <-- connect this
Service UUID     0000ae00-0000-1000-8000-00805f9b34fc
```

* Connect with `socket(AF_BLUETOOTH, SOCK_STREAM, BTPROTO_RFCOMM)` to
  `(address, 1)`; the buds must already have an ACL (classic) link up.
* The link is expected to be **encrypted/authenticated** (`hcitool con` shows
  `AUTH ENCRYPT`); the vendor app relies on the BR/EDR bond created for audio.
* RFCOMM uses **credit-based flow control** (the app's frames carry a credit
  octet). See §11 for why this matters for implementation.
* SDP advertised UUIDs are the ordinary audio set (`1101` Serial Port, `110b`
  A2DP sink, `111e` HFP); the app channel's custom UUID is only visible from the
  captured SDP if the device answers SDP — the channel number above is what
  actually works.

### 2.2 BLE GATT — present, but inert for RCSP  **[V]**

```
service  0000ae00-0000-1000-8000-00805f9b34fb
  char   0000ae01  write-without-response   (host -> device)
  char   0000ae02  notify                   (device -> host)
  CCCD   00002902  -> 0100
ATT MTU  247 (read from BlueZ char properties)
plus the standard 00001800 / 2a00 device-name service
```

Writes to `ae01` are accepted by the kernel at any size but the firmware
**never answers** — not on an encrypted link, not on an unencrypted one.
Treat `ae00` as an OTA/auxiliary channel; **use SPP for control**.

### 2.3 Classic audio

A2DP sink `0000110b`, HFP `0000111e`, AVRCP, PnP `00001200`. Not part of the
control protocol, but the buds only keep the RCSP channel awake while audio or
an app session is active (see §10).

---

## 3. Frame format  **[V]**

Verified three ways: app writer (`defpackage/arb.packSendBasePacket`), app parser
(`RcspPacketParse`), and live HCI capture.

```
 +--------+--------+--------+--------+--------+-----------------+--------+
 | 0xFE   | 0xDC   | 0xBA   | FLAGS  | OPCODE | LEN (BE16)      | BODY   | 0xEF
 +--------+--------+--------+--------+--------+-----------------+--------+
    magic (3 bytes)            |        |        |                 |   end flag
                               |        |        +-- BODY size     |
                               |        +-- command id (§4)        |
                               +-- bit7 = type, bit6 = has_response|
```

* total frame length = `LEN + 8`
* no checksum, no encryption at this layer
* `LEN` counts BODY only

### FLAGS

| bit | meaning |
|---|---|
| 7 | type: `1` = command/request/notification, `0` = response |
| 6 | `has_response`: host asks for an answer |
| 5..0 | unused, `0` |

Typical host command: `0xC0` (command + reply wanted).
Device notification: `0xC0`. Device response: `0x00`.

### BODY

```
command  (type=1):  sn  [xm_opcode]  payload…
response (type=0):  status  sn  [xm_opcode]  payload…
```

* `xm_opcode` is present **only when OPCODE == 0x01** (XM/custom data channel).
* `status` = 0 on success; non-zero is an error code (§9).
* `sn` — sequence number, one byte. The app starts at a random value 1..255 and
  increments per device, wrapping to 0. Responses echo the request's `sn`.
  Device-initiated requests use their own counter (observed `sn=4, 5, 0x20`).

### Worked examples  **[V]**

Read EQ value (mask `0x10` = attribute 4), `sn=0x2A`:

```
FE DC BA C0 07 00 06 2A FF 00 00 00 10 EF
│        │  │  │  │  │  └─ mask: bit 4 => EQ
│        │  │  │  │  └──── function 0xFF (public namespace)
│        │  │  │  └─────── sn
│        │  │  └────────── LEN = 6
│        │  └───────────── opcode 0x07 GetSysInfo
│        └──────────────── flags C0
└───────────────────────── magic
```

Write EQ (`mode 0` + Classic gains), captured from the app:

```
FE DC BA C0 08 00 0F 53 FF 0C 04 00 00 08 08 04 00 00 00 00 02 02 EF
                   │  │  │  │  └─ 10 signed dB bytes (band 0..9)
                   │  │  │  └──── mode 0 (byte before the gains)
                   │  │  └─────── attr type 4 = EQ
                   │  └────────── attr length 0x0C (1 + 11 data bytes)
                   └───────────── function 0xFF
```

Device response to that write (`status=0`, empty payload) plus the echo push:

```
FE DC BA 00 08 00 02 00 53 EF        (accepted: status=0, sn=0x53)
FE DC BA 80 09 00 0F 05 FF 0C 04 00 00 00 00 00 00 00 00 00 00 00 EF
                                     (UpdateSysInfo echo, its own sn)
```

GetTargetInfo (`mask=-1`, platform 0) and the device's LTV reply:

```
>> FE DC BA C0 03 00 06 4B FF FF FF FF 00 EF
<< FE DC BA 00 03 00 78 00 4B 02 00 20 05 01 00 00 00 01 09 02 26 F6 A3 0B 4F 18 8E 01 07 04 00 00 00 00 00 00 03 05 00 01 02 06 0A 04 08 00 01 01 04 09 00 00 00 05 0A 80 C0 E0 0D 11 0B 68 45 39 79 66 73 65 58 36 55 64 4B 37 72 46 68 15 0C 6A 6C 5F 73 64 6B 5F 61 63 36 39 37 5F 70 75 62 6C 69 73 68 05 0D 01 10 02 1C 08 11 00 26 F6 A3 0B 4F 18 02 12 00 03 13 46 00 05 15 00 00 00 00 EF

same reply, grouped for readability:

```
02 00 20 | 05 01 00 00 00 01 | 09 02 26 F6 A3 0B 4F 18 8E 01
07 04 00 00 00 00 00 00 | 03 05 00 01 | 02 06 0A | 04 08 00 01 01
04 09 00 00 00 | 05 0A 80 C0 E0 0D
11 0B 68 45 39 79 66 73 65 58 36 55 64 4B 37 72 46 68
15 0C 6A 6C 5F 73 64 6B 5F 61 63 36 39 37 5F 70 75 62 6C 69 73 68
05 0D 01 10 02 1C | 08 11 00 26 F6 A3 0B 4F 18 | 02 12 00
03 13 46 00 | 05 15 00 00 00 00
```

(the LTV entries are shown grouped `[len][type][data]` for readability; the
reply body is 118 bytes, the whole frame 128 bytes)

---

## 4. Opcodes

From `com.jieli.bluetooth.bean.command.*` constructors **[S]**, confirmed live
for 0x03/0x06/0x07/0x08/0x09/0xC0/0xC1/0xC2/0xC4/0xFF **[V]**.

| Op | Name | Use |
|---|---|---|
| 0x01 | DataCmd (XM custom) | extra `xmOpcode` byte |
| 0x02 | GetTargetFeatureMap | feature bits |
| **0x03** | **GetTargetInfo** | **handshake / LTV info** |
| 0x06 | DisconnectClassicBluetooth | app sends `01` first [V] (purpose unclear [?]) |
| **0x07** | **GetSysInfo** | **read settings** |
| **0x08** | **SetSysInfo** | **write settings** |
| 0x09 | UpdateSysInfo | device pushes setting echoes [V] |
| 0x0A | PhoneCallRequest | |
| 0x0B | NotifyCommunicationWay | |
| 0x0C | StartFileBrowse | |
| 0x0D | StopFileBrowse | |
| **0x0E** | **FunctionCmd** | **remote keys / media / next-EQ** |
| 0x0F | StartLrcGet | |
| 0x10 | StopLrcGet | |
| 0x12 | StartClassBluetoothScan | |
| 0x13 | UpdatePeripheralsResult | |
| 0x14 | StopPeripheralsScan | |
| 0x16 | StartFileTransfer | |
| 0x17 | StopFileTransfer | |
| 0x18 | NotifyFileTransferOp | |
| 0x19 | SearchDev | |
| 0x1A | ExternalFlashIOCtrl | |
| 0x1B | StartLargeFileTransfer | |
| 0x1C | StopLargeFileTransfer | |
| 0x1D | LargeFileTransferOp | |
| 0x1E | CancelLargeFileTransfer | |
| 0x1F | DelDevFile | |
| 0x20 | LargeFileTransferGetName | |
| 0x21 | NotifyPrepareEnv | |
| 0x22 | DeviceFormat | |
| 0x23 | DeleteFileByName | |
| 0x24 | ReadFileFromDevice | |
| 0x25 | AlarmExpand | |
| 0x26 | BatchCmd | |
| 0x27 | DeviceExtendParam | |
| 0x28 | SmallFileTransfer | |
| 0x29 | ReadErrorMsg | |
| 0x30 | DataTransfer | |
| **0x33** | **PublicSettingsCmd** | SettingData (function/op/payload) |
| 0x34 | TranslationMode | |
| 0xA1 | Health PushMessage | |
| **0xC0** | **SetADVInfo** | app answers device 0xC4 with `02 04 01` [V] |
| **0xC1** | **GetADVInfo** | ADV/battery/name block [V] |
| **0xC2** | **NotifyAdvInfo** | device push [V] |
| 0xC3 | SetDeviceNotifyAdvInfo | |
| **0xC4** | **RequestAdvOp** | device → host request, retransmits if unanswered [V] |
| 0xD0 | NotifyAppInfo | 1-byte XiaoMiFlag |
| 0xD1 | SettingsMtu | payload = u16 BE MTU |
| 0xD2 | CancelSpeech | |
| 0xD4 | GetDevMD5 | |
| 0xD5 | GetLowLatencySettings | |
| 0xD6 | GetExternalFlashMsg | |
| 0xD9 | GetDevConfigure | |
| 0xE1 | OTA GetUpdateFileOffset | |
| 0xE2 | OTA InquireUpdate | |
| 0xE3 | OTA EnterUpdateMode | |
| 0xE4 | OTA ExitUpdateMode | |
| 0xE5 | OTA FirmwareUpdateBlock | |
| 0xE6 | OTA FirmwareUpdateStatus | |
| 0xE7 | RebootDevice | payload `00` reboot, `01` shutdown |
| 0xE8 | OTA NotifyContentSize | |
| 0xF1 | NotifyPhoneNumberPlayMode | |
| **0xFF** | **CustomCmd** | opaque; app-only chatter `ff f6 …` [V] |

---

## 5. Settings channel: 0x07 / 0x08  **[V]**

All feature state lives here. Two payload shapes.

### 5.1 Read — `0x07 GetSysInfo`

```
payload:  function  u8    namespace (see 5.2)
          mask      u32BE bit N requests attribute id N
```

The reply is `function` followed by attribute TLVs (§5.3) for the requested
bits. Mask examples:

| mask | asks for |
|---|---|
| `0x00000001` | battery (attr 0) |
| `0x00000002` | volume (attr 1) |
| `0x00000004` | device/info block (attr 2) |
| `0x00000010` | **EQ value** (attr 4) |
| `0x00000800` | high & bass (attr 11) |
| `0x00001000` | **EQ preset list** (attr 12) |
| `0x00002000` | current ANC/voice mode (attr 13) |
| `0x00004000` | all voice modes (attr 14) |
| `0x00080000` | sound-card state (attr 19) |
| `0x00100000` | hearing assist (attr 20) |
| `0x00200000` | adaptive ANC (attr 21) |
| `0x00400000` | smart-no-pick (attr 22) |
| `0x00800000` | scene denoise (attr 23) |
| `0x01000000` | wind-noise detect (attr 24) |
| `0x02000000` | vocal booster (attr 25) |
| `0x00010000` | fixed-length data (attr 16) |
| `0x00060000` | sound-card EQ (attrs 17+18) |
| `0x1010` | EQ value **and** preset list (what `getEqInfo()` uses) |
| `0xFFF7` | everything except attr 3 (error) |

### 5.2 Function namespaces

| value | namespace |
|---|---|
| **0xFF** | **PUBLIC** — EQ, battery, volume, ANC, light, high&bass, sound card… |
| 0x00 | BT / system |
| 0x01 | MUSIC (ID3) |
| 0x02 | RTC / alarm |
| 0x03 | AUX |
| 0x04 | FM |
| 0x05 | LIGHT |
| 0x06 | FM TX |
| 0x07 | EQ |
| 0x08 | SPDIF |
| 0x09 | PC-Slave |

Observed live functions: `0xFF` (main), and `0x00`/`0x01` variants in the app's
masks (`0x4000`, `0x2000` reads used function `0xFF`).

### 5.3 Attribute TLV

Same encoding for `SetSysInfo` payloads and `GetSysInfo` responses:

```
length u8 = 1 + len(data)      # counts the type byte
type   u8
data   (length - 1) bytes
```

Example from the EQ write: `0C 04 00 08 08 04 00 00 00 00 02 02`
→ length `0x0C` = 12 → type `4`, data = 11 bytes.

### 5.4 Write — `0x08 SetSysInfo`

```
payload: function u8, then one or more attribute TLVs
```

The device answers with `status = 0` and an empty payload, then pushes a
`0x09 UpdateSysInfo` with the same attribute echoed (§3 example).

### 5.5 PUBLIC attribute table

| id | attribute | payload |
|---|---|---|
| 0 | BATTERY | `u8` 0–100 |
| 1 | VOLUME | `u8` 0..max |
| 2 | DEV/INFO block | see captured `ff 1d 0e 03 …` (attr 0x1d in a read reply) [?] |
| 3 | ERR | `u8` |
| **4** | **EQ value** | §7.3 |
| 5 | FILE TYPE | `u8` |
| 6 | CUR MODE TYPE | `u8` |
| 7 | LIGHT | light-control block |
| 8 | FM TX | freq×10, `u16 BE` |
| 9 | EMITTER MODE | `u8` |
| 10 | EMITTER CONNECT STATUS | `u8` |
| 11 | **HIGH & BASS** | `i32 BE arg2`, `i32 BE arg1` (8 B) |
| **12** | **EQ PRESET LIST** | §7.4 |
| 13 | CURRENT ANC / VOICE MODE | `VoiceMode` (9 B) |
| 14 | ALL VOICE MODES | list of `VoiceMode` |
| 15 | PHONE STATUS | `u8` |
| 16 | FIXED-LEN DATA | `u8` kind + data (0 reverb, 1 dyn-limiter, 2 sound-card effect, 3 atmosphere, 4 mic arg) |
| 17 | SOUND-CARD EQ FREQ | `u16` list |
| 18 | SOUND-CARD EQ GAIN | `u8 len` + gains |
| 19 | SOUND-CARD | `u8`,`u16` |
| 20 | HEARING ASSIST | hearing block |
| 21 | ADAPTIVE ANC | `u8 version` + mode |
| 22 | SMART-NO-PICK | `u8 version` + data |
| 23 | SCENE DENOISE | `u8 version` + `u8 mode` (0 smart, 1 mild, 2 balance, 3 depth) |
| 24 | WIND-NOISE DETECT | `u8 version` + data |
| 25 | VOCAL BOOSTER | `u8 version` + data |
| 26 | AI | |
| 27 | DOUBLE CONNECT | |

### 5.6 `VoiceMode` (ANC) — 9 bytes  **[S]**

```
u8  mode            0 = off, 1 = ANC (denoise), 2 = transparency
u16 BE leftMax
u16 BE rightMax
u16 BE leftCur
u16 BE rightCur
```

Captured read reply for the ANC attribute: `ff 1d 0e 03 00 00 00 00 00 00 00 00 00 01 40 00 40 00 39 96 39 96 …`
(attr `0x1d` = 29 in a read reply is the device's internal grouping; the
canonical id 13 is what host writes use.)

---

## 6. FunctionCmd (0x0E) — remote keys and media  **[S]**

```
payload: function u8, cmd u8, [extend…]
```

| function | namespace | cmds |
|---|---|---|
| `0x01` | MUSIC | 1 play/pause, 2 prev, 3 next, 4 next play-mode, **5 next EQ mode**, 6 quick-retreat, 7 fast-forward |
| `0x00` | ID3 | 1 play/pause, 2 prev, 3 next, 4 push-switch |
| `0x04` | FM | 1 play/pause, 2 prev freq, 3 next freq, 4 prev channel, 5 next channel, 6 scan(+arg), 7 select channel(+arg), 8 delete channel(+arg), 9 select freq(+`u16 BE` freq×10) |
| `0xFF` | PUBLIC | 0 BT mode, 1 music mode, 2 RTC, 3 line-in/AUX, 4 FM, 5 SPDIF, 6 PC-slave |
| `0x03` | AUX | 1 play/pause |
| `0x00` | restore | 1 restore (+arg: 0 restore, 1 mode, 2 prev, 3 next, 4 pause, 5 play) |

Examples: `buildNextEqModeCmd()` → `0x0E` payload `01 05`.
`buildSwitchBtModeCmd()` → `0x0E` payload `FF 00`.

---

## 7. EQ — the tuning data

### 7.1 Bands  **[V]**

10 bands. Firmware default centres (`BluetoothConstant.DEFAULT_EQ_FREQS`):

```
31, 63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000  Hz
```

App/UI default (`BleEqNewBean.DEFAULT_EQ_FREQS`):

```
30, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 16000  Hz
```

The authoritative list is what the device returns in the preset reply (attr 12).

### 7.2 Gain encoding  **[V]**

* **signed int8**, **1 unit = 1 dB**
* device range **−12 … +12 dB** (app UI drawings span `h/-24` with baseline −12;
  all bundled presets stay inside ±12)
* the app writes the UI value directly as `(byte) value` — no scaling

### 7.3 EQ value — attr 4

Read (`mask 0x10`) reply data:

```
static :  [mode|0<<7] [g0..g9]              (11 bytes)
dynamic:  [mode|0x80] [count] [g0..g(count-1)]
```

Write (`0x08`, function `0xFF`, attr 4) — same layout, in the TLV:

```
static :  mode, g0..g9                      -> TLV 0C 04 <mode> <g0..g9>
dynamic:  mode|0x80, count, gains…          -> TLV 0C 04 <mode|80> <count> <gains…>
```

Captured, verified write (mode 0, "Classic"):

```
ff 0c 04 00 00 08 08 04 00 00 00 00 02 02
        ↑  ↑  ↑  └──────── 10 gains ─────┘
        │  │  └─ mode 0
        │  └──── attr type 4 (EQ)
        └─────── TLV length 12
```

`mode` semantics: the app uses **0..9** for its ten presets. The JieLi enum in
the SDK is `STANDARD 0, ROCK 1, POPULAR 2, CLASSICAL 3, JAZZ 4, COUNTRY 5,
CUSTOM 6`, but the wire value is whatever the app sends — in the capture the
**Classic** table was sent with **mode 0**. Special values used by the app
elsewhere: `101` default, `255` default (glasses), `32` default (LanXun).

**Which slot actually keeps the 10 gains** (measured on this unit, writes
accepted with `status=0` in every case):

| write | read-back |
|---|---|
| static modes **0..7** | gains come back **all zeros** — the DSP loads its own table for that mode index |
| static **mode 9** | ✅ exact gains persisted (`1..10` read back) |
| **dynamic mode 6** (`mode|0x80`, `[len][gains]`) | ✅ exact gains persisted |
| dynamic mode 9 | gains persist but the **last band** read back as `-44` (static mode 9: `-12`) — a firmware clamp/last-band quirk, not a framing error |

Note the **mode byte does not reset the stored gains**: writing mode 0 selects the
flat DSP table while the custom slot keeps whatever was written there.

### 7.3.1 ANC level scale  **[V]**

`VoiceMode.left_cur/right_cur` is a **linear** position in `0..left_max`
(`left_max = right_max = 16384` = `0x4000` on this unit). Measured: setting
`0 / 8192 / 16384` in **both** mode 1 (ANC) and mode 2 (transparency) reads back
exactly, delta 0 — no curve, no per-mode scaling. So a UI slider can map
linearly onto the raw value, and `AncMax` should be taken from the device, never
hard-coded.

### 7.4 EQ preset list — attr 12  **[S]** (layout from `io0.parseEqPresetInfo`)

```
u8  n                    number of bands (10)
n × u16 BE               centre frequencies (Hz)
up to 7 × {
    u8  mode|dyn<<7      bit7 = dynamic
    n × i8               gains
}
```

### 7.5 Bundled preset tables (app defaults)  **[S]** — dB per band

Verified 1:1 against the wire capture (mode 0 = Classic).

| # | Name | 31 | 63 | 125 | 250 | 500 | 1k | 2k | 4k | 8k | 16k |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | Default | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1 | Classic | 0 | 8 | 8 | 4 | 0 | 0 | 0 | 0 | 2 | 2 |
| 2 | Pop | 3 | 1 | 0 | −2 | −4 | −4 | −2 | 0 | 1 | 2 |
| 3 | Rock | −2 | 0 | 2 | 4 | −2 | −2 | 0 | 0 | 4 | 4 |
| 4 | Jazz | 0 | 0 | 0 | 4 | 4 | 4 | 0 | 2 | 3 | 4 |
| 5 | Country | −2 | 0 | 0 | 2 | 2 | 0 | 0 | 0 | 4 | 4 |
| 6 | Nandiao 南调 | −3 | 6 | −3 | 3 | −2 | 0 | 4 | 7 | 9 | 10 |
| 7 | Gudian 古典 | 0 | 0 | 0 | 0 | 0 | 0 | −6 | −6 | −6 | −8 |
| 8 | Dianziyue 电子乐 | 6 | 5 | 0 | −5 | −4 | 0 | 6 | 8 | 8 | 7 |
| 9 | Custom | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Glasses-variant default: all bands `+12`.

### 7.6 Local EQ DSP (for reproducing the curve off-device)  **[S]**

The app plots/renders EQ with `com.jieli.eq.EQPlotCore` + native `libjl_eq.so`:

* per band `SOSPara { type, centerFrequency, gain, qValue, enable }`
* defaults: **`type = 2` (peaking)**, **`qValue = 1.5`**
* exports: `SOSIIR_Generate_Core`, `GetCoeff`, `CalcPlotData`; chip-specific
  engines `EQPlotCore_ac800n`, `EQPlotCore_br26`

So the device EQ is a **cascade of 10 peaking biquads, Q≈1.5, ±12 dB** — the
`openrcsp_sdk.eq` module implements this (RBJ cookbook) and exports CamillaDSP and
PipeWire filter-chain configs.

Next-preset key: `0x0E` function `0x01`, cmd `0x05`.

---

## 8. Other verified features

| Feature | Read | Write |
|---|---|---|
| Battery | `0x07` fn `0xFF` mask `1<<0`; attr 0 = `u8` 0–100 | — |
| Volume | mask `1<<1`; attr 1 = `u8` | attr 1 = `u8` |
| ANC mode | mask `1<<13`; attr 13 = VoiceMode (9 B) | attr 13 = VoiceMode |
| Scene denoise | mask `1<<23` | attr 23 = `[ver=0][mode]` |
| Smart-no-pick | mask `1<<22` | attr 22 |
| Wind noise | mask `1<<24` | attr 24 |
| Vocal booster | mask `1<<25` | attr 25 |
| Adaptive ANC | mask `1<<21` | attr 21 |
| High & Bass | mask `1<<11` (`i32 arg2` + `i32 arg1`) | attr 11 = `i32 BE arg2`, `i32 BE arg1` |
| Light control | mask `1<<7` | attr 7 |
| Sound-card EQ | masks `1<<17`+`1<<18` | attr 18 = `u8 len` + gains |
| Reboot / shutdown | — | `0xE7` payload `00` / `01` |
| MTU set | — | `0xD1` payload `u16 BE` |
| ADV info | `0xC1` payload `FF FF FF FF` | `0xC0` payload (app sends `02 04 01`) |

### 8.1 `GetTargetInfo` (0x03) — handshake  **[V]**

Request payload: `mask u32 BE` + `platform u8` (use `FF FF FF FF 00` for all).

Reply = LTV list `[length u8][type u8][data]` (`length` counts the type byte).
Complete reply from this unit (all 19 entries, decoded by `openrcsp`):

| type | field | captured data |
|---|---|---|
| 0 | ProtocolVersion | `20` → **2.0** |
| 1 | SystemInfo | `00 00 00 01` |
| 2 | EDR address | `26 F6 A3 0B 4F 18 8E 01` |
| 4 | FunctionInfo | `00 00 00 00` mask, curFunction `00`, flags `00` |
| 5 | Firmware info | `00 01` |
| 6 | SDK type | `0A` |
| 8 | SupportDoubleBackup | `00 01 01` |
| 9 | MandatoryUpgradeFlag | `00 00 00` |
| 10 | VID/PID | `80 C0 E0 0D` |
| 11 | **authKey** | `hE9yfseX6UdK7rFh` |
| 12 | **projectCode** | `jl_sdk_ac697_publish` → **AC697x** |
| 13 | ProtocolMTU | send `0110` = 272, receive `021C` = 540 |
| 17 | BleInfo | `00 26 F6 A3 0B 4F 18` |
| 18 | Peripherals | `00` |
| 19 | DevSupportFunc | `46 00` |
| 21 | FileTransfer | `00 00 00 00` |

`FunctionInfo` (type 4) layout: `u32 BE functionMask`, `u8 curFunction`,
`u8 flags` (bit0 offline-show, 1 USB, 2 SD0, 3 SD1, 4 hide-net-radio).
`functionMask` = the device's supported-feature bits — **all zero on this unit**,
so don't gate features on it here.

### 8.2 `GetADVInfo` (0xC1) and `NotifyAdvInfo` (0xC2)  **[V]**

Request `C1` with payload `FF FF FF FF`. Reply payload (captured):

```
04 00 60 5E 00 13 01 48 4F 43 4F 20 45 51 33 34 ...   (length/type TLV stream)
```

contains the device name and, further in, the manufacturer block
`05 D6 80 C0 E0 0D` (VID **0x05D6**) plus the MAC.

Device push (`C2`, `sn=4`): `05 D6 80 C0 E0 0D 22 26 F6 A3 0B 4F 18 02 60 5E 00 65`
— VID + MAC + battery bytes (`0x65` = 101 → 100 %).

ADV payload structure (from `ParseDataUtil`): `[len][type][data]` with
`ADV_TYPE_*` = 0 battery, 1 name, 2 key settings, 3 LED, 4 mic channel,
5 work mode, 6 product message, 7 connected time, 8 in-ear check, 9 language,
10 ANC mode list. Battery byte: bit7 = charging, bits0–6 = percent.

---

## 9. Status / error codes

`status` byte in a response body: `0x00` = success **[V]**. Non-zero values map
to `ErrorCode` constants (4097 = invalid parameter family) **[S]**; the app's
own error strings:
`SUB_ERR_BLE_NOT_SUPPORT 4098`, `SUB_ERR_UNSUPPORTED_FUNCTION 4118`,
`SUB_ERR_FUNC_NOT_INIT 4119`. Not exercised on this unit — treat any non-zero
as failure and report it.

---

## 10. Session flows

### 10.1 Captured app session (authoritative)  **[V]**

```
>> 0x06 01                                   release classic (?) 
>> 0x03 FFFFFFFF 00                          handshake
<< 0x03 status=0   LTV list (§8.1)
>> 0x07 FF 00000004                          read device/info block
<< 0x07 status=0   ff …                      (payload = function only)
>> 0xC1 FFFFFFFF                             ADV info
<< 0xC1 status=0   04 00 60 5E …             name etc.
<< 0xC2 (push, sn=4) 05 D6 80 C0 E0 0D 22 …  VID 0x05D6, MAC, battery
>> 0xC0 02 04 01                             app's ADV op response
>> 0x07 FF 00004000                          voice modes
>> 0x07 FF 00002000                          current voice mode
>> 0x08 FF 0C 04 00 00 08 08 04 00 00 00 00 02 02  EQ write (Classic)
<< 0x08 status=0 (empty)
<< 0x09 FF 0C 04 00 00 00 00 00 00 00 00 00  echo push
>> 0xFF FF F6 F0 / FF F6 F5 01 / FF F6 FB    app-only chatter
```

Ordering that matters:

1. handshake (`0x03`) first — the app does this before anything else;
2. `0x07` reads with `function=0xFF` and a bitmask;
3. `0x08` writes answered with an empty success + `0x09` echo;
4. device may push `0xC2` (ADV) and `0xC4` (request) at any time.

### 10.2 Device-initiated requests

`0xC4 RequestAdvOp` arrives with the device's own `sn` and payload `03`/`04`,
and is **retransmitted roughly every 4 s until answered** **[V]**. The app
replies with a fresh `0xC0 SetADVInfo` command carrying `02 04 01`. Answering
with a response frame (`type=0`, echo `sn`) did not stop the retransmits in our
tests **[?]**.

### 10.3 Waking the channel  **[V]**

The buds only service the control channel while they are active:

* with only an LE link and no audio, SPP connects but nothing is answered;
* while audio streams (A2DP) the device wakes and pushes its `0xC4` request;
* the vendor app's `0x06` `01` frame appears right after attach.

So a client should: ensure an **ACL (classic) link**, start/enable audio or the
app session, open RFCOMM ch 1, send `0x03`, and tolerate silence until the
device wakes.

---

## 11. Implementation guide (Linux / any platform)

Minimal client state machine:

```
1. Ensure BR/EDR link (adapter powered, device bonded/trusted, connect).
   Verify with hcitool con: "ACL … AUTH ENCRYPT".
2. Open RFCOMM channel 1 (PSM 3).
3. Optional: send 0x06 payload 01.
4. Send 0x03 FF FF FF FF 00 (sn from your own counter).
5. Feed every received byte into a stream reassembler; a frame starts at
   FE DC BA, LEN at offset 5, ends with 0xEF one byte past BODY.
6. Match responses by sn AND opcode (device uses its own sn for pushes).
7. Keepalive/timeouts: app command timeout 2000 ms; auth 3000 ms; sn wraps 0..255.
8. On device 0xC4: reply 0xC0 02 04 01 (fresh sn) to silence it.
```

Pseudo-code for the codec (see `openrcsp/protocol.py`, pure stdlib):

```python
MAGIC, END = b"\xfe\xdc\xba", 0xEF

def encode(opcode, payload=b"", sn=0, has_response=True):
    body = bytes([sn]) + payload
    flags = 0x80 | (0x40 if has_response else 0)
    return MAGIC + bytes([flags, opcode]) + len(body).to_bytes(2, "big") + body + bytes([END])

def decode(buf):                      # one complete frame
    flags, opcode = buf[3], buf[4]
    n = int.from_bytes(buf[5:7], "big")
    body = buf[7:7+n]
    if flags & 0x80:                  # command
        sn, rest = body[0], body[1:]
    else:                             # response
        status, sn, rest = body[0], body[1], body[2:]
    if opcode == 0x01:                # xmOpCode byte
        rest = rest[1:]
    return opcode, sn, (body, rest), flags
```

### 11.1 RcspAuth — SOLVED, and it *was* the gate  **[V]**

A fresh capture of the vendor app (bug report → `btsnoop_hci.log`, session start
included) shows the complete exchange on the SPP DLC (DLCI 2), **unframed**
(no `FE DC BA` header):

```
tx   FE DC BA C0 06 00 02 00 01 EF      auth reset  (the app's first frame!)
tx   00 || host_challenge[16]
rx   01 || E1(host_challenge)[16]
tx   02 70 61 73 73                     "pass"
rx   00 || device_challenge[16]
tx   01 || E1(device_challenge)[16]
rx   02 70 61 73 73                     "pass"      -> RCSP unlocked
tx   FE DC BA C0 03 00 06 5F FF FF FF FF 00 EF      GetTargetInfo now answered
```

`E1` is Bluetooth legacy-pairing E1 with JieLi's fixed key/pseudo-address
(`openrcsp/jieli_auth.py`). **Our implementation reproduces the captured pairs
exactly**, e.g. `E1(7cc254f8…c99a) = ddec3699…eda0` and
`E1(30282b96…f0d1) = d3a77c8a…bd3d`.

**Working bring-up order** (this is what `openrcsp/rfcomm_l2cap.py` does):

```
1. L2CAP PSM 3 connect
2. SABM (mux)                     -> UA
3. PN  (dlci 2, fc=0xF0, mtu=1011, credits=7)   -> PN reply (fc=0xE0, credits=0)
   ^ PN MUST precede the DLC SABM; sent after it, the device ignores it
4. SABM (dlci 2)                  -> UA
5. MSC (dlci 2, V.24 0x8D)        -> MSC echo + UIH credit frame (48 credits)
6. MSC reply (cr=0)
7. RcspAuth exchange above
8. RCSP frames are accepted
```

Verified result from Linux: `GetTargetInfo` (118-byte LTV payload), `GetSysInfo`
(battery, ANC `VoiceMode`, EQ), and `SetSysInfo` (`SetEqPreset`, `SetAncMode`)
all work — the daemon reports live state and applies changes.

### 11.2 Audio + control coexist — but only over the *kernel* RFCOMM path  **[V]**

Root cause of the earlier "A2DP blocks control" behaviour:

* **L2CAP PSM 3 (RFCOMM) is a single multiplexer per device.** BlueZ's kernel
  RFCOMM stack already holds it for HFP (DLCI 8). A *userspace* L2CAP socket to
  PSM 3 (`openrcsp/rfcomm_l2cap.py`) therefore collides with the kernel mux and
  is refused while HFP/A2DP is up.
* The **kernel** RFCOMM multiplexer shares that same session across DLCIs, so an
  SPP DLC (DLCI 2) on top of it coexists with HFP — exactly like the phone did.

Measured, with a 440 Hz tone actually streaming to the buds:

```
kernel socket(AF_BLUETOOTH, SOCK_STREAM, BTPROTO_RFCOMM) -> ch1   OK
RcspAuth: 00‖rand → 01‖E1 (E1 verified) → "pass" → 00‖dev → 01‖E1 → "pass"
RCSP GetTargetInfo / SetSysInfo / SetAncMode                       OK
audio: sink stays HOCO EQ34 Plus ANC, stream never interrupted
```

(That the kernel sends `PN` before `SABM(dlci 2)` and negotiates credits itself
is what earlier made the userspace probe look necessary — it isn't.)

**Therefore the daemon defaults to `--transport kernel`:** the kernel SPP socket
plus the RcspAuth exchange in `AsyncSppClient._authenticate()`. No audio is
suspended, and EQ/ANC can be tuned while listening.

`--transport l2cap` (userspace RFCOMM over L2CAP) is kept as a fallback for hosts
where kernel RFCOMM is unavailable; it requires the audio profiles to be down, and
the daemon suspends/restores them around the session in that mode only.

A watchdog re-attaches if the SPP socket dies while Bluetooth still reports the
buds connected (no BlueZ transition fires in that case).

#### Older hypotheses (kept for the record, all disproven)

| Hypothesis | Result |
|---|---|
| kernel RFCOMM credit throttling | disproven (userspace RFCOMM, byte-identical frames) |
| framing/FCS/credit octet errors | fixed & verified against captured traffic |
| PN required after SABM | wrong order — PN must precede SABM |
| audio state irrelevant | **audio blocks the channel** (§11.2) |
| fresh bonding / dual DLC / SDP pre-query / CoD | no effect |
| RcspAuth "not used" | **wrong** — it is the gate (§11.1) |

## 12. Verification status

| Area | Status |
|---|---|
| Frame format, flags, sn, end flag | **verified** (writer, parser, capture) |
| Opcodes 0x03/0x06/0x07/0x08/0x09/0xC0–0xC4/0xFF | **verified live** |
| Full opcode table | from decompiled constructors **[S]** |
| Settings read mask semantics (`bit N` = attr N) | **verified** on 4 reads |
| Attribute TLV encoding | **verified** (EQ write + echoes) |
| EQ read/write encoding, gain scale | **verified** (mode 0 + Classic gains accepted) |
| Preset table values | **[S]**, cross-checked against capture |
| TargetInfo LTV map + real values | **verified** |
| ANC VoiceMode layout | **[S]** (read/write paths traced) |
| Our own SPP request/response cycle | **verified** — kernel RFCOMM + RcspAuth (§11.1/§11.2) |
| BLE RCSP | present but inert **[V]** |
| Auth handshake (`RcspAuth`) | **verified** — E1/SAFER+, `jieli_auth.py` (§11.1) |

---

## 13. Appendix — tooling and evidence

| Artefact | Purpose |
|---|---|
| `openrcsp/protocol.py` | frame codec, TLVs, EQ/preset/VoiceMode codecs, constants |
| `openrcsp/transport_spp.py` | RFCOMM transport (channel 1) + handshake helper |
| `openrcsp/eq.py` | preset tables, biquad maths, CamillaDSP/PipeWire exporters |
| `openrcsp/client.py` | BLE (bleak) client — kept for completeness, not the app path |
| `spp_probe.py` | live SPP session probe (handshake, settings, EQ write) |
| `dbus_probe.py` | BlueZ D-Bus GATT client used to prove `ae00` is inert |
| `tools/l2cap_probe.py` | userspace RFCOMM over L2CAP: SABM/MCC/credits, frame-level diagnosis |
| `tools/parse_btsnoop.py` | reassemble a btsnoop capture, decode RCSP frames |
| `tools/parse_channels.py` | L2CAP signalling → PSM/CID map, SDP records, RCSP extraction |
| `tools/parse_sdp.py` | SDP service records (UUIDs + RFCOMM channels) |
| `tools/uitap.py` | UIAutomator helper for on-device settings toggles |
| `REPORT.md` | full reverse-engineering narrative + evidence paths |
| `/tmp/phone.btsnoop` | the captured vendor-app session (btsnoop, H4) |

Captured hashes: `base.apk`
`fb933835f8b84fe87e950dee9075578558a11c9ccedd2e6226b34b37a7a63e73`,
`libjl_eq.so` `9eba84a6f8a5a95a1306e8817fa49d372bac5373ef3e7e179532dfd9c2011e85`.

---

## 14. QCY `JL_NEW` (`0xFF` custom tunnel)  **[V]**

Verified live on **QCY MeloBuds N20 Pro** (`HT20S`, JieLi `0x05D6`, Bluetooth 6.0 /
`LMP 0x0E`, QCY VID `0x521C`, PID `0x8079`, firmware `2.2.11`, anonymized example
address `00:11:22:33:44:55`) over Classic Bluetooth kernel `BTPROTO_RFCOMM` ch 1
alongside A2DP audio. **No `RcspAuth` handshake was required.**

### 14.1 Detection

In `0x03 GetTargetInfo`, `LTV_VID_AND_PID` (type `0x0A`) carries 4 bytes
`<vid_le_u16><pid_be_u16>` (e.g. `1c 52 80 79` -> VID `0x521C`, PID `0x8079`).
Models with `(pid & 0x80F0) == 0x8070` use QCY's `JL_NEW` dialect: standard
`0x07`/`0x08` SysInfo ANC (`attr 13`) and EQ (`attr 4`) return empty/are ignored,
and QCY item TLV records are instead tunneled inside `0xFF CMD_CUSTOM`:

```
Read item:   FE DC BA C0 FF 00 04 <sn> FE 01 <cmd_id> EF
Read reply:  FE DC BA 00 FF <len> 00 <sn> <cmd_id> <plen> <params...> EF
Write item:  FE DC BA C0 FF <len> <sn> <cmd_id> <plen> <params...> EF
Write ack:   FE DC BA 00 FF 00 02 00 <sn> EF
DSP push:    FE DC BA 80 FF <len> <dev_sn> <cmd_id> <plen> <params...> EF
```

`QcyJlNewDialect` (`openrcsp_sdk/qcy_jl_new.py`) implements `RcspDialect` and
auto-registers via `@register_dialect` so `select_dialect()` chooses it automatically.

### 14.2 Verified item map (`QCY MeloBuds N20 Pro`, PID `0x8079`)

| Item | Meaning | Payload / notes |
|---|---|---|
| `0x10` | Sleep mode (touch lock) | `01` on, `02` off (`two_off`) |
| `0x14` | Auto power-off timer | `<minutes_le16><elapsed_le16>` (`0xFFFF` = disabled) |
| `0x16` | Sound balance | `u8` `0..100` (`0x32` = 50 center) |
| `0x17` | ANC / Transparency setting | `[mode, scene, strength]`; ANC DSP applies ~1.0–1.2 s after write and pushes `0x80` notification |
| `0x1D` | Prompt tone volume | read `[vol, max_vol]` (e.g. `05 08`), write `[vol]` |
| `0x22` | Parametric EQ v2 | `[eq_id, master_i16_le_centidb, {freq_u16_le, gain_i16_le_centidb, q_u16_le_centi, type_u8} x N]` |
| `0x23` | LDAC toggle | `01` on, `00` off (`zero_off`; mutually exclusive with `0x24`) |
| `0x24` | Multipoint toggle | `01` on, `00` off (`zero_off`; mutually exclusive with `0x23`) |
| `0x2B` | Touch key mappings | `[key_id, action_id]` pairs |
| `0x2F` | Battery (L / R / Case) | `[L, R, Case]`, bit 7 = charging, bits 0..6 = % (`0` = case unavailable/closed) |
| `0x30` | Firmware version | 3 bytes (`02 02 0b` -> `2.2.11`) or 6 bytes (`L` + `R`) |
| `0x32` | Environmental adaptation | `01` on, `00` off |
| `0x4A` | Game mode status | read `[state, ...]` |

#### `0x17` ANC `[mode, scene, strength]`

| Mode | Scene | Strength | Meaning |
|---|---|---|---|
| `0x01` | `0x01` noisy / `0x02` commuting / `0x03` indoor | `0..2` | Active Noise Cancellation (low/mid/high) |
| `0x01` | `0x04` anti-wind / `0x05` adaptive | `0x00` | Wind / Adaptive ANC |
| `0x02` | `0x00` | `0x00` | Off |
| `0x03` | `0x01` | `0x04` | Transparency |

---

## 15. Vendor reference tables (official JieLi SDKs)

Generated from the **official** SDK artifacts with jadx, snapshot committed at
`spec/jieli_reference.json` and exposed as data + helpers in
`openrcsp_sdk/reference.py` (regenerate with `spec/tools/gen_reference.py`).

| Source | Artifact | What it gives us |
|---|---|---|
| [Android-JL_Bluetooth](https://github.com/Jieli-Tech/Android-JL_Bluetooth) | `jl_bluetooth_rcsp_V4.2.0_40250-release.aar` | RCSP opcodes, `AttrAndFunCode`, `ErrorCode`, `StateCode`, `JLChipFlag`, `JL_DeviceType` |
| [ios-JL_Bluetooth](https://github.com/Jieli-Tech/ios-JL_Bluetooth) | `JL_OTALib.framework` + docs | protocol mirror (Swift/ObjC), cross-check |
| [Android-JL_OTA](https://github.com/Jieli-Tech/Android-JL_OTA) | `jl_bt_ota_V1.11.0_11015-release.aar` | OTA opcodes/errors/states, `JL_Constant` framing |
| [iOS-JL_OTA](https://github.com/Jieli-Tech/iOS-JL_OTA) | `JL_OTALib.framework` | OTA protocol mirror |

Coverage now in-tree: **70 RCSP opcodes**, 22 `ATTR_TYPE_*`,
55 `SYS_INFO_ATTR_*`, 12 `SYS_INFO_FUNCTION_*`,
35 `FUNCTION_*` sub-commands, 11 `ADV_TYPE_*`,
72 error codes, 16 chip flags, 7 device
types, 20 OTA opcodes.

### 15.1 Naming policy

`reference.OPCODES` holds the **vendor-canonical** name for every opcode;
`protocol.py` defines every vendor name with the vendor value, and keeps
OpenRCSP's historical shorter names as aliases (`reference.LOCAL_ALIASES`), e.g.
`CMD_SETTINGS_MTU` == `CMD_SETTINGS_COMMUNICATION_MTU` == `0xD1`.

One deliberate divergence, documented in `reference.NAME_COLLISIONS`:

| Opcode | Vendor name | OpenRCSP |
|---|---|---|
| `0xFF` | `CMD_EXTRA_CUSTOM` | `CMD_CUSTOM` (kept for compatibility) **and** `CMD_EXTRA_CUSTOM` |
| `0xF0` | `CMD_CUSTOM` | `CMD_APP_CUSTOM` |

`CMD_CUSTOM` therefore stays `0xFF` (app/QCY tunnel) so existing callers keep
working; use `reference.opcode_name()` for the vendor spelling and
`CMD_APP_CUSTOM` for the vendor's `0xF0` command.

Note `0x06` is `CMD_DISCONNECT_CLASSIC_BLUETOOTH` in the opcode table **and** the
auth-reset frame the OTA/auth layer sends (`jieli_auth.RESET_AUTH`); both facts
are in §11.1.

### 15.2 Chip flags (`JLChipFlag`)

| Flag | Name |
|---|---|
| 0 | `JL_CHIP_FLAG_692X_AI_SOUNDBOX` |
| 1 | `JL_CHIP_FLAG_692X_ST_SOUNDBOX` |
| 2 | `JL_CHIP_FLAG_693X_TWS_HEADSET` |
| 3 | `JL_CHIP_FLAG_695X_CHARGINGBIN` |
| 4 | `JL_CHIP_FLAG_697X_TWS_HEADSET` |
| 5 | `JL_CHIP_FLAG_696X_SOUNDBOX` |
| 6 | `JL_CHIP_FLAG_696X_TWS_SOUNDBOX` |
| 7 | `JL_CHIP_FLAG_695X_SOUND_CARD` |
| 8 | `JL_CHIP_FLAG_695X_WATCH` |
| 9 | `JL_CHIP_FLAG_701X_WATCH` |
| 10 | `JL_CHIP_FLAG_MANIFEST_EARPHONE` |
| 11 | `JL_CHIP_FLAG_MANIFEST_SOUNDBOX` |
| 12 | `JL_COLOR_SCREEN_CHARGING_CASE` |
| 13 | `JL_CHIP_FLAG_707N_WATCH` |
| 14 | `JL_CHIP_FLAG_DONGLE_SDK` |
| 254 | `COMMON_SDK` |

`reference.chip_flag_from_project_code()` maps the `projectCode` LTV (type 12)
onto these flags — e.g. `jl_sdk_ac697_publish` → **4** (`JL_CHIP_FLAG_697X_TWS_HEADSET`,
the HOCO EQ34). `dialect.select_dialect(..., chip_flag=…)` uses
`DialectCapabilities.chip_flags` (empty = any chip, so existing dialects are
unaffected) so chipset-specific quirk handling can be added without vendor
`if/else` in the daemon.

### 15.3 OTA opcodes (`jl_bt_ota`)

| Opcode | Vendor name |
|---|---|
| 0x01 | `CMD_DATA` |
| 0x02 | `CMD_GET_TARGET_FEATURE_MAP` |
| 0x03 | `CMD_GET_TARGET_INFO` |
| 0x06 | `CMD_DISCONNECT_CLASSIC_BLUETOOTH` |
| 0x0B | `CMD_SWITCH_DEVICE_REQUEST` |
| 0xC2 | `CMD_ADV_DEVICE_NOTIFY` |
| 0xC3 | `CMD_ADV_NOTIFY_SETTINGS` |
| 0xC4 | `CMD_ADV_DEV_REQUEST_OPERATION` |
| 0xD1 | `CMD_SETTINGS_COMMUNICATION_MTU` |
| 0xD4 | `CMD_GET_DEV_MD5` |
| 0xE1 | `CMD_OTA_GET_DEVICE_UPDATE_FILE_INFO_OFFSET` |
| 0xE2 | `CMD_OTA_INQUIRE_DEVICE_IF_CAN_UPDATE` |
| 0xE3 | `CMD_OTA_ENTER_UPDATE_MODE` |
| 0xE4 | `CMD_OTA_EXIT_UPDATE_MODE` |
| 0xE5 | `CMD_OTA_SEND_FIRMWARE_UPDATE_BLOCK` |
| 0xE6 | `CMD_OTA_GET_DEVICE_REFRESH_FIRMWARE_STATUS` |
| 0xE7 | `CMD_REBOOT_DEVICE` |
| 0xE8 | `CMD_OTA_NOTIFY_UPDATE_CONTENT_SIZE` |
| 0xF0 | `CMD_CUSTOM` |
| 0xFF | `CMD_EXTRA_CUSTOM` |

### 15.4 Status / error codes

`ERRORS` maps both category codes (`ERR_NONE 0`, `ERR_COMMON 1`, …, `ERR_AURACAST_BROADCAST 7`)
and the `SUB_ERR_*` range (4096+). `reference.describe_status(code)` is used by
`client.py`, `transport_spp.py` and the daemon so logs and UI show
`status=0x1001 SUB_ERR_PARAMETER` instead of a bare hex byte.

---

## 16. OTA — firmware update (0xE1–0xE8)

Derived from the official `jl_bt_ota_V1.11.0_11015` (`com.jieli.jl_bt_ota`):
command parameters, `OtaCmdHandler` response parsing, the error mapping in
`RcspOTA.convertCmdE2Error` / `convertCmdE6Error`, and the orchestration in
`BluetoothOTAManager` (`upgradeStep04`). Implemented in
`openrcsp_sdk/ota.py`, golden vectors in `spec/test_vectors.json` (`ota`).

### 16.1 The update is **device-driven**

The earbuds pull the image; the host never pushes blocks. A "host pushes
blocks" implementation stalls, which is the classic JieLi OTA mistake.

```
host  0xE1 GetFileOffset        ─────────────▶   (empty request)
host  ◀─────────────  u32 flag_offset + u16 flag_len
host  read flag bytes from the update FILE
host  0xE2 InquireUpdate(flag)  ─────────────▶
host  ◀─────────────  u8 0 = updatable, 1..7 = reason
host  0xE3 EnterUpdateMode      ─────────────▶
host  ◀─────────────  u8

      ┌──────────── device pulls ────────────┐
      │ 0xE8 ContentSize   u32 total[,u32 progress]   (device → host)
      │ 0xE5 SendBlock     u32 offset + u16 len       (device → host)
      │ host replies with the firmware bytes at that window
      │ … until the device asks with offset=0 len=0 (complete)
      └──────────────────────────────────────┘

host  0xE6 QueryStatus          ─────────────▶
host  ◀─────────────  u8 0 = success, 1..9 = reason
host  0xE7 Reboot(0)            ─────────────▶
```

### 16.2 Payloads

| Opcode | Direction | Request payload | Response payload |
|---|---|---|---|
| `0xE1` GetFileOffset | host → dev | *empty* | `u32 offset` + `u16 len` (≥6 bytes) |
| `0xE2` InquireUpdate | host → dev | flag bytes read from the file | `u8` can-update |
| `0xE3` EnterUpdateMode | host → dev | *empty* | `u8` |
| `0xE4` ExitUpdateMode | host → dev | *empty* | `u8` result |
| `0xE5` SendBlock | **dev → host** | `u32 offset` + `u16 len` | firmware bytes (raw) |
| `0xE6` QueryStatus | host → dev | *empty* | `u8` result |
| `0xE7` Reboot | host → dev | `u8` 0 = reboot, 1 = power off | *empty* |
| `0xE8` ContentSize | **dev → host** | `u32 total` [, `u32 progress`] | *empty* |

`offset == 0 and len == 0` in `0xE5` is the completion marker: reply with an
empty success and query `0xE6`.

The **file flag** is a small header inside the update file at
`(flag_offset, flag_len)`; it is what the device checks before allowing the
update. Read it locally with bounds checks (vendor `OtaDataCache`).

### 16.3 Inquire (0xE2) error codes

| Code | Meaning |
|---|---|
| 1 | `SUB_ERR_DEVICE_LOW_VOLTAGE` |
| 2 | `SUB_ERR_CHECK_UPGRADE_FILE` |
| 3 | `SUB_ERR_UPGRADE_FILE_VERSION_SAME` |
| 4 | `SUB_ERR_TWS_NOT_CONNECT` |
| 5 | `SUB_ERR_HEADSET_NOT_IN_CHARGING_BIN` |
| 6 | `SUB_ERR_OTA_IN_PROGRESS` |
| 7 | `SUB_ERR_DEVICE_IN_DOUBLE_CONNECTION` |
| other | `SUB_ERR_OTA_FAILED` |

### 16.4 Status (0xE6) error codes

| Code | Meaning |
|---|---|
| 1 | `SUB_ERR_CHECK_RECEIVED_DATA_FAILED` |
| 2 | `SUB_ERR_OTA_FAILED` |
| 3 | `SUB_ERR_UPGRADE_KEY_NOT_MATCH` |
| 4 | `SUB_ERR_CHECK_UPGRADE_FILE` |
| 5 | `SUB_ERR_UPGRADE_TYPE_NOT_MATCH` |
| 6 | `SUB_ERR_UPGRADE_DATA_LEN` |
| 7 | `SUB_ERR_UPGRADE_FLASH_READ` |
| 8 | `SUB_ERR_UPGRADE_CMD_TIMEOUT` |
| 9 | `SUB_ERR_UPGRADE_SAME_FILE` |
| other | `SUB_ERR_UPGRADE_UNKNOWN` |

### 16.5 Using it

```python
from openrcsp_sdk import ota

sm = ota.OtaStateMachine(ota.UpdateFile(path="/path/firmware.bin"))
while not (sm.done or sm.failed):
    request = sm.next_request()
    if request is not None:                      # host → device
        frame = link.request(request.opcode, request.payload)
        sm.on_response(frame)
    for device_frame in link.drain():            # device → host (0xE5 / 0xE8)
        reply = sm.on_device_request(device_frame)
        if reply is not None:
            link.send_frame(reply)
    print(f"{sm.progress.percent}% (block {sm.progress.blocks})")
```

`OtaStateMachine` is transport-agnostic (no I/O): the caller supplies frames and
sends the replies. `sm.progress` exposes phase, percent, block count and the
last vendor error name.

### 16.6 Notes and limits

* Block lengths are chosen by the **device**; the host only serves windows, so a
  small ATT MTU matters for the *reply* size, not for flow control.
* The vendor SDK can resume from a `progress` value in `0xE8`; this
  implementation records it (`sm.progress.sent`) but always serves the window the
  device asks for, which is what the device expects after a resume.
* `0xE4 ExitUpdateMode` exists for aborting; the state machine does not send it
  automatically on failure (the caller decides, matching the vendor behaviour).
* Signature / checksum validation of the image is the **device's** job; the vendor
  host SDK does not pre-validate the file beyond reading it.

---

## 17. Feature payloads (verified on Android **and** iOS)

`openrcsp_sdk/commands.py`. Layouts are cross-checked between the Android RCSP
SDK (`RcspEventHandler` parse + `LightControlInfo.toByteArray()`) and the iOS
Mach-O selectors (see §18), so field order and bit packing are not guesses.

### 17.1 Light control — attribute 7, 11 bytes

| Offset | Field | Notes |
|---|---|---|
| 0 | `switch_state` (bits 0-1) \| `light_mode` << 2 (bits 2-3) | vendor: `state \| (mode << 2)` |
| 1 | red | |
| 2 | green | |
| 3 | blue | |
| 4 | `twinkle_mode` | iOS: `flashIndex` |
| 5 | `twinkle_freq` | iOS: `flashFreq` |
| 6 | `scene_mode` | iOS: `sceneIndex` |
| 7-8 | `hue` (`u16 BE`) | |
| 9 | `saturation` | |
| 10 | `luminance` | |

States: `0` off, `1` on, `2` setting (live preview).
Modes: `0` colourful, `1` twinkle, `2` scene.

Twinkle colours:

| Value | Name |
|---|---|
| 0 | `colourful` |
| 1 | `red` |
| 2 | `orange` |
| 3 | `yellow` |
| 4 | `green` |
| 5 | `cyan` |
| 6 | `blue` |
| 7 | `purple` |

Twinkle frequencies:

| Value | Name |
|---|---|
| 0 | `fast` |
| 1 | `slow` |
| 2 | `breathe` |
| 3 | `music` |

Scenes:

| Value | Name |
|---|---|
| 0 | `rainbow` |
| 1 | `heartbeat` |
| 2 | `candlelight` |
| 3 | `night-light` |
| 4 | `stage` |
| 5 | `colorful-breathing` |
| 6 | `red-breathing` |
| 7 | `green-breathing` |
| 8 | `blue-breathing` |
| 9 | `green-mood` |
| 10 | `beautiful-sunset` |
| 11 | `music-rhythm` |

```python
from openrcsp_sdk import commands as C
state = C.LightState.scene(11)          # music rhythm
attr = state.to_attr()                  # Attr(7, 11 bytes) for 0x08 SetSysInfo
C.LightState.decode(attr.data).describe()
# 'state=on mode=scene music-rhythm hsl=0,255,255'
```

### 17.2 Key settings — 3-byte triples

`{key, action, function}` repeated, as parsed by `ParseHelper.b()` and built by
the iOS `cmdHeadsetKeySettingKey:Action:Function:` selector.

| Field | Values |
|---|---|
| key | `1` left, `2` right |
| action | `1` single-click, `2` double-click, `3` triple-click, `4` long-press |
| function | `0` none, `2` voice-assistant, `3` previous-track, `4` next-track, `5` play-pause, `9` volume-up, `10` volume-down |

Function codes come from the app's chip capability JSON
(`assets/ac697x_headset_json.txt`); the wire encoding itself is the triple.

### 17.3 File transfer — 0x16 start / 0x17 stop

| Opcode | Payload |
|---|---|
| `0x16` StartFileTransfer | `flag u8` + `size u32 BE` + `path` (UTF-8, **no length prefix**) |
| `0x17` StopFileTransfer | `reason u8` |

```python
C.FileTransferStart(path="/music/a.mp3", size=0x1234).encode()
# b'\x01\x00\x00\x124/music/a.mp3'
```

---

## 18. iOS SDK surface (from the Mach-O binaries)

The iOS SDKs ship as `.xcframework` Mach-O binaries with no sources, so they were
decompiled statically: section table (`__objc_classname`, `__objc_methname`,
`__objc_methtype`, `__cstring`) and the symbol table, via
`spec/tools/macho_extract.py` (pure stdlib). The pruned inventory is committed as
`spec/ios_reference.json`.

| Framework (arm64) | ObjC classes | Selectors | What it confirms |
|---|---|---|---|
| `JL_BLEKit` (ios-JL_Bluetooth) | 282 | 4444 | RCSP feature surface, EQ/ANC models, settings delegates |
| `JL_OTALib` (ios-JL_Bluetooth / iOS-JL_OTA) | 33 | 507 | OTA flow processor, device-info parser, timeouts |

Representative selectors (each one is payload-shape evidence):

```
cmdSetState:Mode:Red:Green:Blue:FlashInex:FlashFreq:SceneIndex:Hue:Saturation:Lightness:
cmdHeadsetKeySettingKey:Action:Function:
cmdHeadsetLedSettingScene:Effect:
cmdHeadsetMicSettingMode:Result:
cmdHeadsetWorkSettingMode:
cmdHeadsetAncArray:
cmdGetSystemEQ: / cmdSetSystemEQ:Params:
cmdRtcOperate:Index:Setting:Result:
cmdFileReadContentCancel / cmdSmallFileQueryType:Result:
cmdSendType:Seq:Crc:Offset:Data:IsEnd:Result:
cmdRequestDeviceImageVid:Pid:ItemArray:Result:
publicSettingDeviceSDKMessage:Mode: / publicSettingScreenLight:Value:
sceneNoiseStatusSet:Scene:Result: / noiseDetectionStatusSet:Status:Result:
+[JLOtaDeviceInfoParser parseInfo:intoManager:]
otaBleMacAddressFromCBAdvDataManufacturerData:
```

Field-name evidence from the ObjC property type encodings:

```
T@"JLModel_ANC",C,N,V_mAncModeCurrent      T@"JL_SystemEQ",&,N,V_mSystemEQ
TS,N,V_mAncMax_L / mAncMax_R               TS,N,V_mAncCurrent_L / mAncCurrent_R
T@"NSArray",&,N,V_eqFrequencyArray         T@"NSArray",&,N,V_keySettings
TC,N,V_lightMode / lightSceneIndex         Ti,N,V_eqType / eqMode
T@"NSData",&,N,V_mAuthKey                  T@"NSData",&,N,V_filterKey
```

Together with the Android Java this pins down: light (11 bytes, §17.1), key
settings (triples, §17.2), EQ arrays + frequency lists, ANC max/current per side,
auth key/filter key handling, the file-transfer frame header
(`type, seq, crc, offset, data, isEnd`) and the OTA device-info parser.

**Limits (honest):** symbol/section extraction recovers *names and field order*,
not method bodies; iOS-specific behaviours (e.g. `JLOtaFlowProcessor` state
transitions) are inferred from selector names plus the Android implementation
they mirror. Sections are also noisy — `spec/ios_reference.json` keeps only
filtered JL classes/selectors.

---

## 19. PublicSettings — `0x33`

The generic settings channel (screen brightness, flashlight, SDK messages, …).
Verified from `SettingData.toData()` + `SettingFunction.convertData()`:

```
version u8 | function u16 BE | funcVersion u8 | op u8 | payload…
```

| Op | Meaning |
|---|---|
| 0 | `read` |
| 1 | `set` |
| 2 | `notify` |

| Function id | Name |
|---|---|
| 1 | `brightness` |
| 2 | `flashlight` |
| 3 | `bound-device-state` |
| 4 | `using-resource` |
| 5 | `4g-network` |
| 6 | `replace-tone-file` |
| 7 | `screen-info` |
| 8 | `sdk-message` |

```python
from openrcsp_sdk import settings as S
msg = S.PublicSetting.write(S.FUNC_BRIGHTNESS, b"\x64")   # 100 %
msg.encode().hex()          # '000001000164'
S.PublicSetting.read(S.FUNC_FLASHLIGHT).encode().hex()   # '000002000000'
```

`S.brightness_level()` / `S.flashlight_state()` decode the two payloads we
verified; other functions carry opaque payloads for now.

## 20. Music / ID3 — SysInfo functions `0x00` and `0x01`

From `RcspEventHandler.parseMusicData` and the ID3 branch.

| Namespace | Attr | Layout |
|---|---|---|
| `0x01` music | 0 status | `bit0` playing · `u32 BE current` **s** · `u32 BE total` **s** · `u8` dev |
| `0x01` music | 1 name | `u32 BE index` · `u8` encoding (1 = GBK, else UTF-16LE) · text |
| `0x01` music | 2 play mode | `u8` mode |
| `0x00` ID3 | 0/1/2 | title / artist / album — UTF-8, NUL-terminated |
| `0x00` ID3 | 6 | total time `u16 BE` (seconds) |
| `0x00` ID3 | 7 | play status, `bit0` |
| `0x00` ID3 | 8 | current time `u32 BE` **milliseconds** (SDK divides by 1000) |

Play modes:

| Value | Name |
|---|---|
| 0 | `loop-all` |
| 1 | `loop-single` |
| 2 | `sequential` |
| 3 | `random` |
| 4 | `loop-folder` |

```python
from openrcsp_sdk import music as M
M.parse_music_status(attrs).describe()    # 'playing 30s/120s dev2'
M.parse_id3(attrs).describe()             # 'Artist – Title – Album [playing 65s/120s]'
```

## 21. Command catalog (`spec/jieli_commands.json`)

Generated from the decompiled `jl_bluetooth_rcsp` 4.2.0 sources
(`spec/tools/extract_commands.py`): **46 command classes**,
**70 opcodes**, and for each one the command class, the
parameter/response class, the declared fields (order + Java type) and — where the
vendor serializer is straightforward — the **wire order with encodings**:

```
0x03 GetTargetInfoCmd  param=GetTargetInfoParam
     wire=[mask u32be, platform u8]      fields=[mask int, platform byte]
0x07 GetSysInfoCmd     param=GetSysInfoParam
     wire=[function u8, mask u32be]
0x16 StartFileTransferCmd param=StartFileTransferParam
     wire=[flag u8, size u32be, path]
```

`spec/COMMANDS.md` is the rendered table. **This catalog is a map, not a finished
codec**: field order/types come from decompiled declarations, so a payload layout
is only trustworthy once verified against the vendor serializer (as `commands.py`,
`settings.py`, `music.py` and `ota.py` are). 28
vendor opcodes have no command subclass in the RCSP package (they are handled by
raw parameter/response classes, e.g. some Auracast/health paths) and are listed
in the catalog as `opcodes_without_command_class`.

Regenerate:

```bash
python3 spec/tools/extract_commands.py /path/to/decomp/rcsp/sources
```

---

## 22. RTC alarms (`0x25` expand channel + `SysInfo` namespace `2`)

Alarms are RCSP-only (the OTA SDK has no RTC code). Verified against the vendor
RCSP 4.2.0 SDK; the full device-side parser ships inside the app's SDK copy
(`com/jieli/bluetooth/tool/RcspEventHandler.g(...)`, alarm list ~lines 1560-1630).

### 22.1 Where it lives

| Piece | Location (decompiled AAR) |
|---|---|
| API | `impl/rcsp/RTCImpl.java`, `interfaces/rcsp/IRTCOp.java` |
| Builders | `utils/CommandBuilder.java` — set 343, delete 349, stop 355, get 364, audition 368, stop-audition 379, default bells 388, bell args 813/817 |
| Serializer | `bean/device/alarm/AlarmBean.java:147` (`toAttrbean`) |
| Beans | `bean/device/alarm/{AlarmBean,AlarmListInfo,DefaultAlarmBell}.java` |
| `0x25` | `bean/command/AlarmExpandCmd.java`, `bean/cmdHandler/AlarmExpandCmdHandler.java` |

iOS mirror: `JL_AlarmClockManager`, `JLModel_AlarmSetting`, `JLModel_RTC`,
selectors `cmdRtcGetAlarms:`, `cmdRtcSetArray:Result:`,
`cmdRtcDeleteIndexArray:Result:`, `cmdRtcOperate:Index:Setting:Result:`,
`cmdRtcAudition:Option:result:`, `cmdRtcStopResult:`.

### 22.2 Namespace and attributes

`0x07`/`0x08` with **function `2`**:

| Attr | Meaning | Read mask |
|---|---|---|
| 0 | RTC time | `0x01` |
| **1** | **alarm list** | **`0x92`** (`146` = list + version + expand flag) |
| 2 | current alarm index | `0x04` |
| 3 | stop alarm | `0x08` |
| 4 | alarm version | `0x10` |
| 5 | default bell list | `0x20` (`32`) |
| 6 | audition | `0x40` |
| 7 | expand flag | `0x80` |

### 22.3 Alarm list (attr 1)

```
op u8          0 add/modify · 1 delete-by-index · 2 stop
count u8
op 0, per alarm:
  index · open(0/1) · repeatMode · hour · minute · nameLen · name(utf8)
  version 1 only: bellType · devIndex · bellCluster u32 BE · bellNameLen · bellName(utf8)
op 1, per alarm: index
op 2: the payload is just `02` (no count byte)
```

Example (`index 1, open, repeat 2, 07:30, "Wake"`):

```
00 01 01 01 02 07 1e 04 57616b65
op cnt idx opn rpt hr mn nlen "Wake"
```

Version 1 entry additionally carries `bell_type`, `dev_index`,
`bell_cluster` (u32 BE) and a length-prefixed `bellName`.

`repeat_mode` stays a raw byte: the SDK does not enumerate the values (the app
only has UI strings — `none/day/week/month/hour`), so treat
`REPEAT_MODE_HINTS` as a hint, not a contract.

### 22.4 Audition (attr 6)

```
01 bellType bellIndex cluster u32 BE        (7 bytes)
```

### 22.5 Bell arguments — opcode `0x25`

Payload = `op u8` + data:

| op | data | meaning |
|---|---|---|
| 0 | `index u8` | read one alarm's bell args |
| 1 | one BellArg record | write bell args |

A **BellArg record** is length-prefixed: `[len=4][index][count][interval][duration]`
(5 bytes). Each value byte holds the value in bits 0-3 and a "can set" flag in
bit 7:

```
04 03 85 02 89      len, index 3, count 5 (settable), interval 2, duration 9 (settable)
```

The op-0 response is a concatenation of such records
(`AlarmExpandCmd$ReadRtcBellArgsResponse.fromBytes` walks `declared+1` chunks).

### 22.6 Usage

```python
from openrcsp_sdk import alarm as A
from openrcsp_sdk.protocol import CMD_SET_SYS_INFO, FUNC_RTC, set_sysinfo_payload

entries = [A.AlarmEntry(index=1, hour=7, minute=30, name="Wake")]
payload = set_sysinfo_payload(FUNC_RTC, [A.alarm_list_attr(entries)])

A.delete_alarm_attr([1])          # attr payload for deleting index 1
A.stop_alarm_attr()               # 02
A.audition_attr(2, 5, 0)          # play bell type 2 / index 5
A.set_bell_args_payload(A.BellArg(index=3, count=5, interval=2, duration=9))
```

---

## 23. File transfer family (browse, small/large files, delete, `0x30`)

`openrcsp_sdk/filetransfer.py`. Layouts verified twice: the Android serializers
and the iOS selectors that name the fields
(``cmdBrowseModel:Number:``, ``cmdSmallFileReadType:FileID:Offset:FileSize:Flag:``,
``cmdSmallFileNewType:Offset:FileSize:Crc16:FileData:``,
``cmdSmallFileUpdateType:FileID:Offset:FileSize:Crc16:FileData:``,
``cmdSmallFileDeleteType:FileID:``, ``cmdBigFileStartDataSize:WithHash:``,
``cmdDeleteFile:IsLast:``).

### 23.1 Browse — `0x0C` (`PathData`)

```
type u8 | readNum u8 | offset u16 BE | devHandle u32 BE |
chainLen u16 BE (4·N) | N × u32 BE cluster
```

`type` 0 = folder, 1 = file; `readNum` 0 disables paging.

### 23.2 Small files — `0x28`

Container: `op u8 | fileType u8 | …`

| op | Name | Payload after `op, fileType` |
|---|---|---|
| 0 | query | — |
| 1 | read | `fileID u16 | offset u16 | fileSize u16 | flag u8` |
| 2 | add | `offset u16 | fileSize u16 | crc16 u16 | data…` |
| 3 | update | `fileID u16 | offset u16 | fileSize u16 | crc16 u16 | data…` |
| 4 | delete | `fileID u16` |

Example (read type 1, id 0x1234, 512 bytes, flag 1): `01 01 1234 0000 0200 01`.

### 23.3 Large files — `0x1B` / `0x18` / `0x1F`

| Opcode | Payload |
|---|---|
| `0x1B` StartLargeFileTransfer | `size u32 BE | crc16 u16 BE | path` (UTF-8, no length) |
| `0x18` NotifyFileTransfer | `op u8` |
| `0x1F` DelDevFile | `last u8 | devHandle u32 BE | type u8 | cluster u32 BE` |

`0x16`/`0x17` (start/stop transfer) live in `commands.py` and are re-exported
here as `FileTransferStart` / `FileTransferStop`.

### 23.4 `0x30` DataTransfer

Container: `op u8 | payload…` with `0` = transfer params, `1` = transfer data,
`2` = cancel. Only the cancel case is fully pinned (empty payload), so
`DataTransfer` keeps the payload opaque rather than inventing a layout:

```python
from openrcsp_sdk import filetransfer as F
F.PathData(type=F.PATH_TYPE_FOLDER, dev_handle=1, path=[7]).encode()
F.small_file_read(1, 0x1234, 0, 512, 1).encode()
F.LargeFileStart(path="/music/a.mp3", size=1024, crc16=0).encode()
F.DataTransfer.cancel().encode()          # b'\x02'
```

The iOS surface also names the remaining big-file calls
(``cmdBigFileData:WithFileName:``, ``cmdBigFileSendPackageId:Data:``,
``cmdFileReadContentWithName:``, ``flashCreate/...``) — those still need their
inner layouts verified before being added.

---

## 24. Read-file content (`0x24`) and device extend (`0x27`)

`openrcsp_sdk/fileops.py`. Verified from the vendor serializers
(``ReadFileFromDeviceCmd$*Param.getParamData``,
``DeviceExtendParamCmd$*Param.toData``) plus the iOS selectors
(``cmdFileReadContentWithName:``, ``cmdFileReadContentWithFileClus:``,
``cmdExpandFileGetInfoTpParams:DevHandle:``,
``cmdExpandFileSetNameTpParams:DevHandle:ParentCluster:dirName:``).

### 24.1 Name encoding

The vendor encodes file names as **GBK**, or — when the caller asks for Unicode —
as the ASCII marker ``\U`` followed by UTF-16LE bytes:

```
song   -> 73 6f 6e 67
Ünï    -> 5c 55 dc 00 6e 00 ef 00        ("\U" + UTF-16LE)
```

`fileops.encode_name()` / `decode_name()` implement both directions and
auto-detect on decode.

### 24.2 `0x24` — read a file's content

| op | Name | Payload after `op u8` |
|---|---|---|
| `0x00` | start with name | `offset u32 BE | nameData` |
| `0x01` | start with cluster | `devHandle u32 BE | offset u32 BE | cluster u32 BE` (13 B) |
| `0x02` | start with dev + name | `devHandle u32 BE | offset u32 BE | nameLen u8 | nameData` |
| `0x80` | stop | — |
| `0x81` | cancel | `reason u8` |

### 24.3 `0x27` — device extend

Container: `op u8 | devHandle u32 BE` (+ op-specific fields). Known ops are
`0` file-transfer (adds `hasCrc16 u8`), `1` delete-file and `2` read-file; the
remaining op-specific fields are kept as opaque bytes because their layout is
not verified:

```python
from openrcsp_sdk import fileops as O
O.ReadFileRequest(op=O.READ_FILE_WITH_NAME, offset=0, name="a.mp3").encode()
# b'\x00\x00\x00\x00\x00a.mp3'
O.ReadFileRequest(op=O.READ_FILE_WITH_CLUSTER, dev_handle=1, offset=0, cluster=7).encode()
O.DeviceExtend(op=O.EXTEND_FILE_TRANSFER, dev_handle=7, has_crc16=True).encode()
# b'\x00\x00\x00\x00\x07\x01'
```

Still unverified in this area: the flash file system (`0x1A`, ``flash*``
selectors), the ``cmdBigFileSendPackageId:Data:`` data-transfer params, and the
remaining `0x27` op payloads.

---

## 25. Firmware flashing: **blocked by default** (policy)

`openrcsp_sdk/ota.py` models the vendor OTA protocol, but **writing is refused**
unless the caller opts in three times over:

```python
FLASHING_SUPPORTED = False
FLASH_CONSENT_TOKEN = "I accept that this may brick the device"

ota.assert_flash_allowed(                # raises FirmwareWriteRefused otherwise
    allow_write=True,
    consent=ota.FLASH_CONSENT_TOKEN,
    image_source="hoco-eq34-1.2.3.bin",  # where the image came from
)
sm = ota.OtaStateMachine(firmware, allow_write=True)
```

Without `allow_write=True` the state machine performs the two **read-only**
inquiries (`0xE1` file-flag offset/len, `0xE2` "can this device update?") and
then stops at `EnterUpdateMode` with:

```
firmware writing is disabled (allow_write=False): refused at EnterUpdateMode,
nothing was written - see PROTOCOL.md §25
```

### 25.1 Why it is blocked

| Missing piece | Consequence |
|---|---|
| **No vendor firmware image** for the HOCO EQ34 Plus ANC | nothing legitimate to flash; a wrong image is the main brick cause |
| **Reboot-into-update-mode reconnect** (`isWaitingForUpdate`, `ADV_REQUEST_OP_RECONNECT_DEVICE = 3`, `ReconnectParam`, `SUB_ERR_RECONNECT_TIMEOUT`) is *not* implemented | after `0xE3` the device reboots and drops the link; the pull loop would stall forever |
| **Block CRC16 is native** (`CryptoUtil.CRC16` → `libjl_bluetooth.so`) | images cannot be pre-validated locally |
| **No recovery flow** (mask-ROM / bootloader repair) | an interrupted write has no documented way back |

A stall **before** any block is written is normally recoverable; a stall
**between** blocks, with a partially written image, is the brick scenario.

### 25.2 If a future device *is* expendable

Order of work before enabling writes for real hardware:

1. obtain the **official** update file for that exact model and record its
   version/size/source;
2. implement the reconnect/`isWaitingForUpdate` state machine (§16 currently
   assumes one continuous session);
3. reproduce the vendor CRC16 and verify it against a known image;
4. add a resume-or-abort path (`0xE4 ExitUpdateMode`) that logs the exact
   written offsets;
5. only then pass `allow_write=True` — and keep the consent token in the loop.

Nothing in the SDK, the daemon, the GUI or the CLI sends `0xE3` on its own, and
there is no "flash firmware" command anywhere.

---

## 26. Attribute parity (`attrs.py`)

Every public attribute id (55 from `reference.SYS_INFO_ATTRS`) now has a name, and
**16** of them decode to typed values. Anything else is returned as
:class:`RawAttr` **with its vendor name and raw bytes** — no guessed layout.

| Attr | Vendor name | Decoded as |
|---|---|---|
| 0 | `?` | <lambda> |
| 1 | `?` | <lambda> |
| 4 | `?` | eq_value |
| 7 | `?` | light |
| 11 | `?` | high_bass |
| 12 | `?` | eq_preset |
| 13 | `?` | current_noise_mode |
| 14 | `?` | all_noise_modes |
| 16 | `?` | fixed_len_data |
| 18 | `?` | sound_card_eq_gain |
| 19 | `?` | sound_card_info |
| 21 | `?` | adaptive_data |
| 22 | `?` | smart_no_pick |
| 23 | `?` | scene_denoise |
| 24 | `?` | decode |
| 25 | `?` | decode |

Single-byte attributes (`U8Value`): 5 `file-type`, 6 `cur-mode-type`, 9 `emitter-mode`, 10 `emitter-connect-status`, 15 `phone-status`, 26 `ai`, 27 `double-connect`

Typed value classes: `HighBass`, `VoiceToggle` (version + on), `SceneDenoise`,
`SmartNoPick`, `AdaptiveData`, `SoundCardInfo`, `SoundCardEqGain`, `FixedLenData`,
plus the existing `EqValue`, `VoiceMode`, `LightState`.

```python
from openrcsp_sdk import attrs as A, protocol as P
A.parse_attr(P.Attr(21, b"\x01\x02\x03")).describe()   # adaptive-anc on=True state=2 code=3
A.parse_attr(P.Attr(20, b"\x01\x02")).describe()        # SYS_INFO_ATTR_HEARING_ASSIST: 0102
```

Builders (verified serializers): `light_attr`, `high_bass_attr`,
`voice_toggle_attr`, `scene_denoise_attr`, `smart_no_pick_attr`,
`adaptive_anc_attr`.

**Namespace caveat:** attribute ids are per function namespace (public `0xFF`,
music `0x01`, RTC `0x02`, …). `parse_attr()` decodes the public namespace;
music/ID3 and RTC have their own modules (`music.py`, `alarm.py`).

## 27. Remaining opcode families (`families.py`)

Containers whose inner payloads are still unverified, implemented as
``op u8 + payload`` so the opcode space is covered: Auracast assistant (`0x35`),
translation mode (`0x34`) and health push (`0xA1`, opaque blob).

### 27.1 Auracast assistant — `0x35`

| Op | Name |
|---|---|
| 1 | `scan-broadcast` |
| 2 | `notify-broadcast-info` |
| 3 | `device-state` |
| 4 | `broadcast-control` |
| 5 | `notify-broadcast-state` |
| 32 | `device-login` |
| 33 | `modify-login-password` |
| 34 | `broadcast-settings` |
| 35 | `reboot-device` |

Actions: `0` read, `1` set, `2` notify; broadcast sources `1` add, `2` remove.

### 27.2 Translation mode — `0x34`

| Op | Name |
|---|---|
| 0 | `read-mode` |
| 1 | `set-mode` |
| 2 | `notify-mode` |
| 3 | `push-audio` |
| 4 | `check-cache` |
| 5 | `notify-cache` |

The payload after the op byte is kept opaque (`TranslationModePayload`/
`NotifyModeParam`/`CacheBufInfo` layouts are not verified).

### 27.3 Health push — `0xA1`

Payload is a ``BaseInfo.toData()`` blob; exposed as :class:`HealthPush` with the
bytes untouched.

**None of these three are exercised by the HOCO EQ34 Plus ANC** (headset,
`functionMask 0x00000000`); they exist so the library covers the vendor surface
for devices that do implement them, and they are the honest place to start when
such a device shows up.
