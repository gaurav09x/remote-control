# Wire protocol (v1)

One UDP socket on the host (default port 47800). Both video and input use it, but as separate packet types handled by separate threads. The phone is the client. All integers are little endian. The reference implementation is `agent/remotecontrol/protocol.py` and `crypto.py`; the Android port is `Protocol.kt` and `Crypto.kt`.

## Packet

```
+-----------------------------+--------------------------------------+
| header, 20 bytes, plaintext | ciphertext: payload + 16-byte tag    |
+-----------------------------+--------------------------------------+
```

The header is used as associated data for the AEAD, so it is authenticated but not encrypted. Encryption is ChaCha20-Poly1305.

| Offset | Size | Field | Notes |
|---:|---:|---|---|
| 0 | 1 | version | 1 |
| 1 | 1 | type | table below |
| 2 | 2 | flags | video: bit 0 = keyframe |
| 4 | 4 | session | random u32 chosen by the client |
| 8 | 4 | seq | increases by 1 per packet per direction; never repeats |
| 12 | 4 | frame_id | video only |
| 16 | 2 | frag_index | video only |
| 18 | 2 | frag_count | video only |

Nonce: `session (4) || seq (4) || 0 (4)`.

### Keys

1. `master = PBKDF2-HMAC-SHA256(code, salt = "rc-proto-v1|" + host_id, 600000 rounds, 32 bytes)`.
2. `key_c2h = HKDF-SHA256(master, salt = session, info = "rc-v1-dir-0")`.
3. `key_h2c = HKDF-SHA256(master, salt = session, info = "rc-v1-dir-1")`.

Two keys, because both directions would otherwise reuse the same nonce with the same key. The host id is 8 random bytes shown to the user in the pairing line. The pairing code is shown too: by default a 128-bit token (26 lowercase base32 characters). A short custom code can be set with `--code` for tests.

Receiver replay protection: a 4096-packet sliding window rejects duplicate and old `seq` values. Input resends use a **new packet seq** (new encryption) with the **same input seq** (dedupe at the input layer).

## Packet types

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x01 | VIDEO | host -> phone | meta (24 bytes) + chunk |
| 0x02 | INPUT | phone -> host | `<u32 input_seq, u8 event_type, fields>` |
| 0x03 | CURSOR | host -> phone | `<u16 x, u16 y, u8 visible>` normalized 0..65535 |
| 0x04 | INPUT_ACK | host -> phone | `<u32 input_seq>` |
| 0x10 | HELLO | phone -> host | `b"\x01"` + optional capability block (see below) |
| 0x11 | HELLO_ACK | host -> phone | `<u16 width, u16 height, u16 fps, u8 reserved>` + optional capability block |
| 0x12 | KEYFRAME_REQ | phone -> host | empty |
| 0x13 | PING | phone -> host | `<u64 client_send_ns, u64 nonce>` |
| 0x14 | PONG | host -> phone | PING payload + `<u64 host_now_ns>` |
| 0x15 | STATS | phone -> host | `<u32 frames_received, u32 frames_lost, u32 jitter_us, u32 decode_us, u32 rtt_us, u32 requested_bitrate>` every 250 ms (see below) |
| 0x16 | QUALITY | phone -> host | `<u16 fps, u32 bitrate_bps>` (fps 5..120, bitrate 200 kbps..20 Mbps) |
| 0x17 | VIDEO_FEC | host -> client | video parity datagram: metadata + `<u32 data_len, parity bytes>`; only sent when the phone set `0x10` FEC |
| 0x17 | HELLO_REJECT | host -> phone | `<u8 reason>`; plaintext header + 1 byte (type 0x17, same session as the bad HELLO) |
| 0x1B | IDLE | phone -> host | `<u8 idle>`: 1 = no input for N seconds, 0 = input is back |
| 0x1C | PRIVATE | phone <-> host | `<u8 on>`: 1 = private mode on, 0 = off |
| 0x1D | CLIPBOARD_SET | phone -> host | UTF-8 clipboard text to put on the laptop clipboard |
| 0x1E | CLIPBOARD_GET | phone -> host | empty; ask for the laptop clipboard text |
| 0x1F | CLIPBOARD_DATA | host -> phone | `<u8 status, utf8 text>` answer to CLIPBOARD_GET |
| 0x20 | WAKE | phone -> wake helper | `<u64 unix_time_ns, 16-byte nonce>` (24 bytes) |
| 0x21 | WAKE_ACK | wake helper -> phone | `<16-byte nonce, u8 state, u8 reserved>` (18 bytes) |
| 0x22 | ROTATE_CODE | phone -> host | empty; ask the host to rotate the pairing code |
| 0x23 | ROTATE_CODE_RESULT | host -> phone | `<utf8 new code>` (26 base32 characters) |
| 0x24 | MONITORS | phone -> host | empty = ask for the list; `<u8 index>` = share that monitor |
| 0x25 | MONITORS_RESULT | host -> phone | `<u8 current, u8 count, count x (u16 width, u16 height, u8 flags)>` |
| 0x26 | POWER | phone -> host | `<u8 action>`: 1 lock, 2 sign out, 3 sleep, 4 restart |
| 0x27 | POWER_RESULT | host -> phone | `<u8 action, u8 status>`: 0 ok, 1 not supported, 2 failed |
| 0x28 | AUDIO | host -> phone | `<u32 seq, u64 host_ns, u8 flags, u16 frame_size, bytes opus>` |
| 0x29 | AUDIO_STATE | phone <-> host | `<u8 state, u8 reason>`: 0 off, 1 on, 2 unavailable |
| 0x2A | AUDIO_CONFIG | phone -> host | `<u16 bitrate_kbps, u8 channels, u8 reserved>` |
| 0x2B | CAPTURE_SIZE | phone -> host | `<u16 width, u16 height>`: 0, 0 = native size |
| 0x2C | CAPTURE_SIZE_RESULT | host -> phone | `<u16 width, u16 height, u8 status>`: 0 ok, 1 not supported, 2 bad |
| 0x2D | CLIPBOARD_ACK | host -> phone | `<u8 status>` answer to CLIPBOARD_SET: 0 ok, 1 unavailable or failed |
| 0x2E | CODEC_REQ | phone -> host | `<u8 codec id>`: 1 H.264, 2 H.265; only with `0x20` |
| 0x2F | CODEC_STATE | host -> phone | `<u8 codec id, u8 status>`: 0 ok, 1 not supported, 2 failed |
| 0x30 | FILE_OFFER | sender -> receiver | `<u32 xid, u16 name_len, u64 size, u32 crc32, utf8 name>` |
| 0x31 | FILE_ACCEPT | receiver -> sender | `<u32 xid, u8 status>`: 0 ok, 1 refused, 2 no space, 3 bad path |
| 0x32 | FILE_CHUNK | sender -> receiver | `<u32 xid, u32 offset, u16 len, bytes data>` |
| 0x33 | FILE_CHUNK_ACK | receiver -> sender | `<u32 xid, u32 next_offset>` |
| 0x34 | FILE_DONE | sender -> receiver | `<u32 xid>` |
| 0x35 | FILE_RESULT | receiver -> sender | `<u32 xid, u8 status>`: 0 ok, 1 checksum, 2 cancelled, 3 failed |
| 0x36 | FILE_CANCEL | both | `<u32 xid>` |

### Monitors (#64)

The phone asks for the laptop's monitors with `MONITORS` (empty payload). The
host answers with `MONITORS_RESULT`:

```
offset size field
0      1    current     index of the shared monitor
1      1    count       number of monitors (1..255)
2      ...  count x (u16 width, u16 height, u8 flags)
```

The index is the place in the list, from 0. Flag bit 0 (`0x01`) marks the main
screen. The list is 7 bytes per monitor, so a full list fits in one datagram.

To share another monitor, the phone sends `MONITORS` with one byte: the index.
The host checks the index, restarts capture, encoder and pointer mapping on that
monitor, and answers with `MONITORS_RESULT` (same list, new `current`) and a
keyframe at the new size. A bad index leaves the current monitor in place and
the reply has the old `current`. The phone reconfigures its decoder for the
width and height of the keyframe.

### Audio (#137)

The capability `CAP_AUDIO` (`0x04`) gates audio. The host lists it in `HELLO_ACK`
only when the phone lists it in `HELLO`. The phone lists it only when it has a
platform Opus decoder. Audio is off by default: the phone asks first with
`AUDIO_STATE(1)` and `AUDIO_CONFIG`.

- `AUDIO` (host -> phone): `<u32 seq, u64 host_ns, u8 flags, u16 frame_size,
  bytes opus>`. One Opus 48 kHz stereo 20 ms frame per datagram. `host_ns` uses
  the same host clock as video `capture_ns`. Flags: bit 0 stereo, bit 1 silence.
- `AUDIO_STATE` (both ways): `<u8 state, u8 reason>`. State 0 off, 1 on,
  2 unavailable. Reason 0 ok, 1 no capture, 2 no codec, 3 audio not
  supported (the phone did not list `CAP_AUDIO`).
- `AUDIO_CONFIG` (phone -> host): `<u16 bitrate_kbps, u8 channels, u8 reserved>`.
  The bitrate is clamped to 16..128 kbps and channels is always 2.

See [AUDIO_DESIGN.md](AUDIO_DESIGN.md) for the full design.

### Capture resolution (#259)

The capability `CAP_CAPTURE_SIZE` (`0x40`) gates this feature. The host lists it
in `HELLO_ACK` only when the phone lists it in `HELLO`.

The phone sends `CAPTURE_SIZE` with an even width and height. The host accepts
320..3840 by 180..2160, or `0, 0` for the native size of the shared monitor.
It rebuilds capture, encoder and pointer mapping, sends a keyframe, then answers
`CAPTURE_SIZE_RESULT` with the new size and status 0. A bad size leaves the
stream unchanged and answers status 2 with the current size. An old host answers
status 1. The phone rebuilds its decoder when the size changes.

### Power actions (#50)

`POWER` asks the laptop to lock, sign out, sleep or restart. The host runs the
action off the network thread and answers `POWER_RESULT` with the same action
and a status: 0 = done, 1 = not supported on this system, 2 = failed. Windows
runs all four actions. Other systems answer 1. Shutdown and power on are not
in this message.

### Handshake

1. Phone derives `master` from the code and host id, picks a random `session`, builds the two keys, and sends `HELLO` to the host. It repeats once per second (at most 3 per 3 s attempt) until it gets `HELLO_ACK` or `HELLO_REJECT`.
2. Host sees an unknown session. It tries to open the datagram with the client->host key for that session. If the tag is valid, it stores the phone address, session and both channels, and replies `HELLO_ACK`. If the tag is bad, it counts the failure and replies `HELLO_REJECT` (plaintext header, same session). The packet is not encrypted because the phone's key is wrong; it tells the phone the code or host id is wrong so it stops retrying instead of tripping the 10-failure / 60 s IP block. Without either reply (host down, wrong address, no network) the phone retries with backoff.
3. A repeated `HELLO` for the current session gets a repeated `HELLO_ACK` (covers a lost ack).
4. A new `HELLO` with a different session replaces the old session (phone reconnected). With `host --single-client` (#128), the host instead refuses the new phone with `HELLO_REJECT` reason `5` while a session is active, and the active session keeps running.

### Capabilities and reject reason

The v1 handshake payload is one version byte (`b"\x01"`). A sender may append a
capability block after it. `HELLO_ACK` keeps its 7-byte screen block and may
append the capabilities both sides share. A peer that sends or reads only the
short form is treated as an old build with no capabilities.

```
offset size field
0      1    caps_version (1)
1      4    flags (u32, little endian)
5      1    codec_count (0..8)
6      ...  codec ids, one byte each
```

- Flags: `0x01` feedback, `0x02` reject reason, `0x04` audio, `0x08` file
  transfer, `0x10` FEC, `0x20` codec switch, `0x40` capture size.
- Codec ids: `1` H.264, `2` H.265.
- The host picks the set both sides support: common flags (AND) and codecs
  that are in both lists. It stores the set for the session and sends it in
  every `HELLO_ACK` for that session.
- An old phone (one-byte `HELLO`) gets a 7-byte `HELLO_ACK` with no capability
  block. An old host (7-byte `HELLO_ACK`) leaves the phone with no
  capabilities. Both cases keep the v1 behaviour.
- This version advertises the feedback, reject reason, audio, FEC, capture
  size and codec switch flags, H.264 and H.265 (HEVC). The file transfer flag
  is reserved.
- FEC (`0x10`, #135): when the phone sends this flag, the host adds two
  datagrams to each video frame with more than one fragment: the last
  fragment again (new seq, so it is not a replay) and one `VIDEO_FEC` parity
  datagram (XOR of all chunks padded to the longest chunk, plus the frame
  data length). The phone rebuilds any one lost fragment from them. The
  Python phone and the Android app send this flag; an old phone without it
  gets the old stream. FEC is adaptive: the host sends the two extra
  datagrams only while the phone reports lost frames in T_STATS, and for
  10 s after the last report. A clean link gets no extra datagrams. Video
  has no NACK; a frame that cannot be rebuilt is
  still recovered with a keyframe request. `VIDEO_FEC` and the plaintext
  `HELLO_REJECT` header share the id `0x17`: a `VIDEO_FEC` datagram is
  always encrypted and only arrives after `HELLO_ACK`.
- Codec choice: the host offers H.265 when the phone lists it and the host
  encoder setting can do HEVC (HEVC names, or `auto`). If no HEVC encoder
  opens, the host falls back to H.264 and drops H.265 from the session set.
  HEVC keyframes are IDR or CRA slices (NAL types 19, 20, 21). The Android
  app lists H.265 only when the phone has an HEVC decoder, and uses H.264
  when the `HELLO_ACK` set has no H.265.

`HELLO_REJECT` is the plaintext 20-byte header followed by one reason byte:
`1` bad code, `2` busy, `3` waiting for approval on the laptop, `4` old
version, `5` another phone is already connected (host `--single-client`,
#128). An old host sends the header only; the phone then sees no reason.
A plaintext reason can be forged by an on-path attacker, so the phone uses it
only to choose the message it shows and to stop retrying; it never trusts it
for access.

### Codec switch (PR 4)

A phone with a weak or broken HEVC decoder can ask the host for H.264 during a
session. Both sides must set `0x20` in the capability block.

- The phone sends `CODEC_REQ` with one codec id byte (`1` H.264, `2` H.265).
- The host stops the encoder, switches with `_switch_codec`, sets the keyframe
  flag and sends `CODEC_STATE` with the new codec id. Status: `0` ok, `1` the
  session has no `0x20` flag, `2` bad codec id or the encoder did not open.
- On status `0` the phone rebuilds its decoder and sends `KEYFRAME_REQ` if the
  codec changed. It sends `CODEC_REQ(H264)` at most once per session.
- Phone triggers: decoder create fails, a MediaCodec error, or no decoded HEVC
  frame 3 s after the first HEVC keyframe.
- After a switch to H.264, the phone lists H.264 only in the next `HELLO` to
  the same laptop.
- An old host ignores `0x2E` and never sets `0x20`; the phone then keeps its own
  decoder. An old phone never sends `0x2E`, so the host stays on its codec.

### Pairing approval (#58)

A phone may append its 8-byte phone id after the capability block in `HELLO`
(for example `b""` + caps block + 8 bytes). The host ignores the id when
the phone sends none, so an old phone keeps the single-code flow.

- The host keeps the approved ids as 16-character hex strings in the
  `"phones"` list of `pairing.json`. A code rotation keeps the list.
- A `HELLO` with an unknown id gets `HELLO_REJECT` reason `3` (waiting for
  approval on the laptop). The host shows one waiting phone at a time; the
  user approves or denies it in the host window, with `pairing --approve
  PHONE_ID`, or it times out after 60 s.
- The phone keeps sending `HELLO` while the reason is `3`. After approval the
  host sends the normal `HELLO_ACK`. After a deny or the timeout the host
  sends reason `1` (bad code) and the phone stops.
- A second unknown phone that arrives while one phone waits gets reason `2`
  (busy).
- The reason byte is plaintext, so it only selects the message on the phone.
  Access is granted only by the normal handshake and `HELLO_ACK`.

### File transfer (#138)

These packets need `CAP_FILE_TRANSFER` (`0x08`) on both sides in the
handshake. Both sides keep it off by default, so an old peer never sees them.
The host turns its flag on only with `--file-transfer` and handles these
packets only when the session negotiated the flag. See
`docs/FILE_TRANSFER_DESIGN.md` for the full flow.

- `xid` is a random u32 chosen by the sender for one transfer.
- `FILE_OFFER.name` is a base name in UTF-8, 1 to 255 bytes. It has no
  `/`, `\`, `..`, `.` or NUL byte. The size is 0 to 2 GiB.
- `FILE_CHUNK` holds 1 to 1024 bytes. One full chunk fits one 1200-byte
  datagram with the 20-byte header, the 10-byte chunk head and the 16-byte
  tag (1050 bytes on the wire).
- `FILE_CHUNK_ACK.next_offset` is the next byte the receiver needs. It
  works as a cumulative ack and as the resume point.
- `FILE_OFFER.crc32` is the IEEE CRC-32 of the whole file. The receiver
  checks it after `FILE_DONE` and answers `FILE_RESULT`.
- Bad payloads close the packet and keep the session. The sender times out
  if no ack arrives.

### Feedback packet (STATS)

When both sides advertise `CAP_FEEDBACK`, the phone sends `STATS` every 250 ms.
The 24-byte payload holds the counters of that window:

```
offset size field
0      4    frames_received   frames that completed in the window
4      4    frames_lost       frames missing from a frame_id gap
8      4    jitter_us         mean change of capture-to-receive time
12     4    decode_us         mean decode time of the window
16     4    rtt_us            last PING round-trip time
20     4    requested_bitrate bitrate the phone asks for (0 = no request)
```

All fields are unsigned 32-bit little endian. The host stores the last report
and its counters in `stats_snapshot()`. When `requested_bitrate` is not 0 and
differs from the current target by 10 % or more, the host moves the encoder
bitrate (clamped to 200 kbps..20 Mbps) at the next frame, like `QUALITY`. A
small change is ignored, so the encoder is not rebuilt on every packet. A host
without `CAP_FEEDBACK` (old phone or old host) gets no `STATS` packets.

### Video

Every fragment payload starts with a 24-byte metadata block:

```
offset size field
0      8    capture_ns   host monotonic clock when capture finished
8      8    encode_ns    host monotonic clock when encode finished
16     2    width
18     2    height
20     1    flags        bit 0: keyframe (IDR)
21     1    reserved
22     2    pad
```

Then the chunk bytes. Maximum datagram = 1200 bytes (MTU 1200 default; below typical 1500 to avoid IP fragmentation). Max chunk = 1200 - 20 header - 16 tag - 24 meta = 1140 bytes.

Reassembly rules (mirror on both sides):

- Frames older than the last completed frame are ignored.
- Incomplete frames are kept (up to 32). A completed newer frame removes all older pending frames.
- A completed frame is delivered once, in order, only when all fragments are present.
- The phone detects a `frame_id` gap (a lost frame), counts the drop, and sends `KEYFRAME_REQ`. On a decoder error or a rejected input buffer it also requests a keyframe (at most one request per 100 ms).

### Input events

```
u32 seq | u8 type | body
```

| Type | Name | Body |
|---:|---|---|
| 1 | MOUSE_MOVE | `<u16 x, u16 y>` normalized |
| 2 | MOUSE_BUTTON | `<u8 button, u8 pressed, u16 x, u16 y>` button 1 left, 2 middle, 3 right |
| 3 | WHEEL | `<i16 dx, i16 dy>`; `dy` vertical scroll, `dx` horizontal scroll (#262 D4) |
| 4 | KEY | `<u16 keysym, u8 pressed, u8 modifiers>` keysyms are X11 keysym codes; modifiers bit 0 shift, 1 ctrl, 2 alt, 3 super. Covers keysyms up to 0xFFFF, including F1..F24 |
| 5 | TEXT | `<u8 length, utf8 bytes>` max 64 bytes |
| 6 | CLOSE | empty; host ends the session |
| 7 | KEY_EXT | `<u32 keysym, u8 pressed, u8 modifiers>` like KEY, for keysyms above 0xFFFF such as the media keys `0x1008FF11..0x1008FF17` (#139) |

Reliability for input:

- Phone assigns an input seq per event and keeps it pending.
- Host applies an event once (dedupe window 256, reorders allowed) and always answers `INPUT_ACK(seq)`.
- Phone resends the same payload with a new packet seq every resend delay: `max(30 ms, ping RTT)`, so a slow link does not send every input twice. Up to 6 attempts, then it counts the input lost. The host dedupe window is unchanged.
- Mouse moves are absolute positions, so a lost move self-heals with the next one. Button and key events are resent.
- The KEY modifier byte holds the modifier keys down around the key event: on press the modifiers go down first, then the key; on release the key goes up first, then the modifiers. An empty modifier byte sends only the key.

### Idle (T_IDLE)

The phone tells the host when nobody is using it. The host keeps watching
the screen, and change detection decides whether frames go out.

- After N seconds without input the phone sends `IDLE` with payload `01`.
  The Android app uses N = 20 s; the Python reference client uses
  `idle_after_s` (0 = off).
- While idle, a changing screen (a video, a download) keeps streaming frames.
  A still screen sends nothing. Pings, input acks and control packets still
  work.
- Any `INPUT` packet or `IDLE` with payload `00` clears the idle flag at once.
  An input packet clears it even if the `IDLE(0)` packet was lost.
- Host stats show `client_idle`; the Android stats overlay shows `idle`.

### Private mode (T_PRIVATE)

The phone can blank and mute the laptop screen while it controls the laptop.

- Phone -> host `PRIVATE` with payload `01` turns private mode on; `00` turns it off.
- Host -> phone `PRIVATE` echoes the current state. The host also sends `00`
  when a session ends or is replaced, and when the stop button in the private
  window is pressed, so the phone toggle stays in step.
- On Windows the host shows a black always-on-top window with the note
  "You are being controlled" and a stop button. It also sends the mute key
  once on enter and once on exit, so the first mute state comes back. The
  host keep-awake call keeps the screen on.
- The host stats show `private`; the Android stats overlay shows `private` and
  the control bar button shows `Priv:on` or `Priv:off`.

### Quality steps and adaptive bitrate

The quality presets are three fixed steps:

| Step | fps | bitrate |
|---|---:|---:|
| Low | 20 | 1.5 Mbps |
| Medium | 30 | 2.5 Mbps |
| High | 60 | 8 Mbps |

No new packet type is needed: the phone asks for a step with `QUALITY`
(0x16), as for the manual presets. The fps values divide the host's 60 Hz
video timer, so each step is really delivered.

Adaptive rules on the phone side (`adaptive.py`; `AdaptiveBitrate.kt`):

- Measure video frame loss (frames not delivered / expected) and ping RTT
  over a 2 s window.
- Bad link: loss >= 8% or RTT >= 180 ms -> ask for one step lower.
- Good link: loss <= 1% and RTT <= 80 ms -> ask for one step higher.
- At most one change per 6 s cooldown, and one step at a time. The lowest and
  highest steps are limits.
- A manual preset resets the cooldown and starts again from that step.

### Clipboard text

Clipboard text flows both ways inside the existing encrypted session. No new
port is used, and the text is never logged.

- `CLIPBOARD_SET` (phone -> host): payload is UTF-8 text. The host replaces the
  laptop clipboard with it. An empty payload is ignored by the host.
- `CLIPBOARD_GET` (phone -> host): empty payload. The host reads the laptop
  clipboard and answers `CLIPBOARD_DATA`.
- `CLIPBOARD_DATA` (host -> phone): `<u8 status>` followed by UTF-8 text.
  `status` 0 = ok, 1 = the laptop clipboard is not available (for example
  `xclip` is missing on X11). Text with status 1 is empty.

Limit and truncation: the text payload is at most **8192 UTF-8 bytes**. Longer
text is cut from the end on a UTF-8 character boundary, so a multi-byte
character is never split. The limit applies to both directions and fits one
datagram (20 header + 16 tag + 1 status + 8192 text = 8229 bytes).

Ack and one retry (#127):

- The host answers a non-empty `CLIPBOARD_SET` with `CLIPBOARD_ACK` after it
  tries to write the laptop clipboard. `status` is 0 when the text is on the
  laptop clipboard and 1 when the clipboard is not available or the write
  failed (same status values as `CLIPBOARD_DATA`).
- `CLIPBOARD_GET` is answered by `CLIPBOARD_DATA`, so that reply is its ack.
- The phone sends a clipboard request once. If no ack arrives within 300 ms,
  or within the last measured ping RTT when that is longer, it resends the same
  request once. It never retries more than once for one request. A new button
  tap starts a new request.
- The host treats a repeated request as a new one: `CLIPBOARD_SET` writes the
  text again and sends `CLIPBOARD_ACK` again; `CLIPBOARD_GET` reads the
  clipboard again and sends `CLIPBOARD_DATA` again. No extra dedupe is needed.
- An old host does not send `CLIPBOARD_ACK`. A new phone then retries
  `CLIPBOARD_SET` once and stops. An old phone ignores the unknown type 0x2D and
  works without a retry.

Laptop backends: Windows uses `user32` clipboard calls (`OpenClipboard`,
`GetClipboardData`, `SetClipboardData`) through `ctypes`; X11 uses `xclip
-selection clipboard -o / -i`. When `xclip` is missing, the host answers
`CLIPBOARD_GET` with status 1 and ignores `CLIPBOARD_SET`. Python reference:
`truncate_utf8`, `encode_clipboard_text`, `pack_clipboard_data`,
`unpack_clipboard_data` in `agent/remotecontrol/protocol.py`; backends in
`agent/remotecontrol/clipboard.py`.

### Ping / clock offset

Phone sends `PING(t0_client, nonce)`. Host echoes it and adds `t_host`. Phone computes:

```
rtt    = t1_client - t0_client
offset = t_host + rtt/2 - t1_client      // host clock minus client clock
e2e_ms = (decode_done_client + offset - capture_ns) / 1e6
```

This lets the Android stats overlay show true capture-to-decode time across two devices without synced clocks. Note that `capture_ns - offset` is the capture time on the client clock. The Kotlin client now uses this formula; an early emulator test had the sign wrong and showed a large negative e2e.

### Wake (UDP 47822, wake helper)

Wake packets start the host on the laptop. They are separate from the live session: the wake helper listens on UDP 47822 and does not need a running host. The same 20-byte header, nonce and ChaCha20-Poly1305 apply, with the header as associated data. Video, input and the handshake do not change. See `docs/WAKE_PLAN.md` for the full design.

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x20 | `T_WAKE` | phone -> helper | `<u64 unix_time_ns><16-byte nonce>` (24 bytes) |
| 0x21 | `T_WAKE_ACK` | helper -> phone | `<16-byte nonce><u8 state><u8 reserved>` (18 bytes) |

`unix_time_ns` is the phone wall clock when it builds the request (unsigned 64-bit, little endian). `nonce` is 16 random bytes per wake attempt; it is not a secret. In `T_WAKE_ACK`, `nonce` echoes the request nonce and `reserved` is 0 and ignored on receive.

| `state` | Name | Meaning |
|---:|---|---|
| 0 | `WAKE_STATE_RUNNING` | Host already running |
| 1 | `WAKE_STATE_STARTED` | Host started |
| 2 | `WAKE_STATE_STARTING` | Host starting; retry soon |

#### Wake keys

1. `master = PBKDF2-HMAC-SHA256(code, salt = "rc-proto-v1|" + host_id, 600000 rounds, 32 bytes)` (the existing master key).
2. `key_wake_c2h = HKDF-SHA256(master, salt = session, info = "rc-wake-v1-dir-0")`.
3. `key_wake_h2c = HKDF-SHA256(master, salt = session, info = "rc-wake-v1-dir-1")`.

These keys are domain separated from `key_c2h` / `key_h2c`, so a wake packet can never open as a session packet or the reverse. Nonce: `session (4) || seq (4) || 0 (4)`, as in the session. The phone picks a random `session` for the wake attempt; the helper reads it from the header. No new key material goes on the wire.

#### Wake rules

- **Time bound:** the helper rejects a `T_WAKE` whose `unix_time_ns` is more than 10 minutes from the helper wall clock. There is no session yet, so the wall clock is used.
- **Replay bound:** the helper keeps a nonce cache for 20 minutes, at most 8192 entries. A retry resends the **same sealed datagram** (same bytes). The helper decrypts it and returns the cached `T_WAKE_ACK` for that nonce. It never accepts a second different plaintext under the same nonce. The wake cipher therefore has no sequence replay window; deduplication is the helper's nonce cache.
- **Silent drop:** wrong code, wrong host id, bad tag, old timestamp or blocked IP gets no reply. The phone cannot use the helper as an oracle.
- **Packet type check:** the wake channel accepts only `T_WAKE` (sent by the phone, direction 0) and `T_WAKE_ACK` (sent by the helper, direction 1). Any other type or a wrong session is rejected before decryption.
- **Rate limit:** 10 failures in 60 s blocks that IP for 60 s (same as the host).
- **Phone retry:** send the same sealed `T_WAKE` every 1 s, up to 20 s, until a `T_WAKE_ACK` with the same nonce arrives. No reply after the timeout: stop.
- **No LAN data in the packet:** the MAC address is not part of the wake protocol. The phone uses it only for the WOL magic packet fallback. The wake request itself is encrypted and authenticated.

Python reference: `WakeChannel`, `pack_wake`, `unpack_wake`, `pack_wake_ack`, `unpack_wake_ack` in `agent/remotecontrol/protocol.py`; `derive_wake_key` and `WakeCipher` in `agent/remotecontrol/crypto.py`.

### Relay messages (JSON over UDP, default port 47801)

| Message | Direction | Meaning |
|---|---|---|
| `{"t":"reg","room":"ABC123","auth":"<hex>"}` | host -> relay | register host address; repeat to keep alive |
| `{"t":"join","room":"ABC123","auth":"<hex>"}` | client -> relay | ask for the host address |
| `{"t":"peer","host":[ip,port],"auth":"<hex>"}` | relay -> client | host's public address |
| `{"t":"peer","client":[ip,port],"auth":"<hex>"}` | relay -> host | client's public address |
| `{"t":"error","reason":"..."}` | relay -> client | no such room or wrong proof |

`auth` binds the room to the pairing key. It is lowercase hex:
`auth = HMAC-SHA256(relay_key, "rc-relay-room-v1|" || room)`, where
`relay_key = HMAC-SHA256(master, "rc-relay-v1")` and `master` is the key from
`crypto.derive_master_key`. The relay keeps the first `reg` proof for a room.
A `reg` or `join` from another address with a different or missing proof is
rejected. A missing and a wrong proof get the same `error` reply, so the relay
does not reveal which rooms exist. The relay puts the room proof in each
`peer` reply, and both sides ignore a `peer` reply whose `auth` does not
match. Only the paired host and client addresses can forward datagrams.

Non-JSON datagrams are forwarded between the paired host and client (fallback path). The session cipher still protects them end to end; the relay cannot read video or input.

Direct path first, relay fallback:

- The host runs with `--relay HOST:PORT --room CODE`. Every 2 s it sends
  `{"t":"reg","room":CODE}` from its session socket, so the relay knows the
  host's real UDP port. While there is no session it also sends
  `{"t":"punch"}` from that socket to the phone's public address (reported by
  the relay), which opens a mapping on the host's NAT. The phone ignores it.
- The phone joins the room and learns the host's public address. It sends
  `HELLO` to the direct target first for `direct_timeout_s` (default 1.5 s);
  these sends also punch the phone's NAT. If no `HELLO_ACK` arrives in time,
  it sends `HELLO` through the relay until the handshake timeout. The relay
  forwards those datagrams to the host, and the host answers through the
  relay.
- `{"t":"punch"}` is a hole-punch probe only; the relay treats it as a control
  message and does not forward it.
- Chosen path: the host prints `[host] path: direct` or `[host] path: relay`
  and shows `path` in its stats. The phone stores it in `client.path` and
  prints `path=...`; the Android stats overlay shows `path direct` or
  `path relay`.

## IPv6 (#126)

All agent sockets are dual-stack: one UDP socket takes IPv4 and IPv6.
Packets do not change. The relay JSON address fields (`host`, `client`)
carry a plain IPv6 address string (no brackets) when the peer uses IPv6.
The QR pairing payload (see `agent/remotecontrol/qr.py`) puts an IPv6
host in brackets: `rc1:<code>:<host_id>:[2001:db8::1]:<port>:<helper_port>:<mac>`.
IPv4 and host name hosts stay as before. The LAN beacon stays on IPv4
broadcast (`255.255.255.255`), because IPv6 has no broadcast.

## LAN beacon (UDP 47821)

The host broadcasts a plaintext beacon on the LAN every 2 seconds so the app
can find the laptop without typing its IP address:

```text
RC1 <host_id> <port> <hostname> <mac> <helper_port>
```

| Field | Notes |
|---|---|
| `host_id` | 16 lowercase hex characters |
| `port` | host UDP port (default 47800) |
| `hostname` | up to 32 printable characters, no spaces |
| `mac` | 12 lowercase hex characters, no separators (added in 0.7.0) |
| `helper_port` | wake helper port, default 47822; `0` when the helper is off (added in 0.7.0) |

Older beacons had only the first fields. A parser accepts 3 fields
`RC1 <host_id> <port>`, 4 fields (with hostname), 5 fields (with `mac`) and
all 6 fields. Older apps read the first fields they know and ignore the rest.
The MAC is LAN data only: it is not sent in wake packets and is not needed
over Tailscale. Python reference: `format_beacon` and `parse_beacon` in
`agent/remotecontrol/beacon.py`.

The host reads the saved `helper_port` from `pairing.json` (default 47822);
`pairing --helper-port N` changes it, and a running host rebuilds the beacon
with the new value within about one second. A running helper started without
`--port` also follows the saved value without a restart. `host --helper-port N`
overrides the saved value for that run.

## Compatibility checklist (Python <-> Kotlin)

| Item | Python | Kotlin |
|---|---|---|
| PBKDF2 salt `"rc-proto-v1|" + host_id`, 600k rounds | `crypto.py` | `Crypto.kt` |
| HKDF info `rc-v1-dir-{0,1}` | `crypto.py` | `Crypto.kt` |
| Wake HKDF info `rc-wake-v1-dir-{0,1}` | `crypto.py` | `Crypto.kt` |
| Wake payload `<Q16s` / `<16sBB` | `protocol.py` | `Protocol.kt` |
| Header `<BBHIIIHH` | `protocol.py` | `Protocol.kt` |
| Video meta `<QQHHBBxx` | `protocol.py` | `Protocol.kt` |
| Input events | `inputs.py` | `Protocol.kt` |
| Capability block `<BIB...>` in HELLO / HELLO_ACK, reject reason byte | `protocol.py` | `Protocol.kt` |
| File transfer payloads `FILE_OFFER`..`FILE_CANCEL` | `protocol.py` | `Protocol.kt` |
| Feedback packet `<IIIIII>` in STATS | `protocol.py` | `Protocol.kt` |
| Idle payload `<u8>` | `protocol.py` | `Protocol.kt` |
| Private payload `<u8>` | `protocol.py` | `Protocol.kt` |
| Clipboard payloads `<u8 status, utf8>` / 8192-byte cut | `protocol.py` | `Protocol.kt` |
| Clipboard ack `<u8 status>` and one retry (`CLIPBOARD_ACK` 0x2D) | `protocol.py`, `client.py` | `Protocol.kt`, `RemoteSession.kt` |
| Key codes (X11 keysyms, F1..F24, media keys) | `inputs.py` | `Protocol.kt` |

Verified by `android/app/src/test/java/com/example/remotecontrol/ProtocolVectorsTest.kt` (26 JVM tests) against vectors from `agent/tools/gen_vectors.py`: the Kotlin master key, HKDF session and wake keys, sealed `HELLO` bytes, opened `HELLO_ACK`, reassembled video fragments, all input encoders, the idle payload, the clipboard text and ack payloads, the file transfer payloads (#138) and the wake packets (a byte-identical sealed `T_WAKE` / `T_WAKE_ACK` and the opened Python wake packets) match the Python implementation exactly. Rerun `gen_vectors.py` and the Android tests after any protocol change. What remains unverified is Android framework behavior on a device (MediaCodec, sockets, service).
