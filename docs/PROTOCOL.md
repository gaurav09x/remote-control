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
| 0x10 | HELLO | phone -> host | `b"\x01"` |
| 0x11 | HELLO_ACK | host -> phone | `<u16 width, u16 height, u16 fps, u8 reserved>` |
| 0x12 | KEYFRAME_REQ | phone -> host | empty |
| 0x13 | PING | phone -> host | `<u64 client_send_ns, u64 nonce>` |
| 0x14 | PONG | host -> phone | PING payload + `<u64 host_now_ns>` |
| 0x15 | STATS | reserved | not used yet |
| 0x16 | QUALITY | phone -> host | `<u16 fps, u32 bitrate_bps>` (fps 5..120, bitrate 200 kbps..20 Mbps) |
| 0x17 | HELLO_REJECT | host -> phone | none; plaintext header only (type 0x17, same session as the bad HELLO) |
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
4. A new `HELLO` with a different session replaces the old session (phone reconnected).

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
| 3 | WHEEL | `<i16 dx, i16 dy>` |
| 4 | KEY | `<u16 keysym, u8 pressed, u8 modifiers>` keysyms are X11 keysym codes; modifiers bit 0 shift, 1 ctrl, 2 alt, 3 super |
| 5 | TEXT | `<u8 length, utf8 bytes>` max 64 bytes |
| 6 | CLOSE | empty; host ends the session |

Reliability for input:

- Phone assigns an input seq per event and keeps it pending.
- Host applies an event once (dedupe window 256, reorders allowed) and always answers `INPUT_ACK(seq)`.
- Phone resends the same payload with a new packet seq every resend delay: `max(30 ms, ping RTT)`, so a slow link does not send every input twice. Up to 6 attempts, then it counts the input lost. The host dedupe window is unchanged.
- Mouse moves are absolute positions, so a lost move self-heals with the next one. Button and key events are resent.
- The KEY modifier byte holds the modifier keys down around the key event: on press the modifiers go down first, then the key; on release the key goes up first, then the modifiers. An empty modifier byte sends only the key.

### Idle (T_IDLE)

The phone tells the host when nobody is using it, so the laptop stops
capturing and encoding.

- After N seconds without input the phone sends `IDLE` with payload `01`.
  The Android app uses N = 20 s; the Python reference client uses
  `idle_after_s` (0 = off).
- The host stops capture and encode; no video frames go out while idle. Pings,
  input acks and control packets still work.
- Any `INPUT` packet or `IDLE` with payload `00` resumes at once: the host
  forces a keyframe and sends frames again. An input packet resumes even if
  the `IDLE(0)` packet was lost.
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
| High | 60 | 4 Mbps |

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

There is no retry for clipboard packets: the phone sends `CLIPBOARD_SET` or
`CLIPBOARD_GET` once. A lost reply means the user taps the button again.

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
| Idle payload `<u8>` | `protocol.py` | `Protocol.kt` |
| Private payload `<u8>` | `protocol.py` | `Protocol.kt` |
| Clipboard payloads `<u8 status, utf8>` / 8192-byte cut | `protocol.py` | `Protocol.kt` |
| Key codes (X11 keysyms) | `inputs.py` | `Protocol.kt` |

Verified by `android/app/src/test/java/com/example/remotecontrol/ProtocolVectorsTest.kt` (20 JVM tests) against vectors from `agent/tools/gen_vectors.py`: the Kotlin master key, HKDF session and wake keys, sealed `HELLO` bytes, opened `HELLO_ACK`, reassembled video fragments, all input encoders, the idle payload, the clipboard text payloads and the wake packets (a byte-identical sealed `T_WAKE` / `T_WAKE_ACK` and the opened Python wake packets) match the Python implementation exactly. Rerun `gen_vectors.py` and the Android tests after any protocol change. What remains unverified is Android framework behavior on a device (MediaCodec, sockets, service).
