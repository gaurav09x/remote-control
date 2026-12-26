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
| 0x20 | WAKE | phone -> wake helper | `<u64 unix_time_ns, 16-byte nonce>` (24 bytes) |
| 0x21 | WAKE_ACK | wake helper -> phone | `<16-byte nonce, u8 state, u8 reserved>` (18 bytes) |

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
- Phone resends the same payload with a new packet seq every 30 ms, up to 6 attempts, then counts it lost.
- Mouse moves are absolute positions, so a lost move self-heals with the next one. Button and key events are resent.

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

### LAN beacon (UDP 47821, plaintext, LAN only)

The host broadcasts one small ASCII line so the phone can find laptops on the
same network. The beacon is **not encrypted** and **not authenticated**: every
device on the LAN can read it. It carries no secret. The pairing code is never
in the beacon.

```text
RC1 <host_id> <port> <hostname> <mac> <helper_port>
```

- Broadcast to `255.255.255.255:47821` every 2 s while the host runs
  (`--no-lan-beacon` turns it off).
- `host_id`: 16 lowercase hex characters (8 bytes), same as in the pairing
  line. The phone matches beacons by this value.
- `port`: the host's UDP port (default `47800`), the real bound port.
- `hostname`: the laptop name, one token: printable ASCII, no spaces (a space
  becomes `_`), at most 32 characters. Optional in older beacons.
- `mac`: 12 lowercase hex characters, no separators (for example
  `aabbccddeeff`). It is the LAN adapter's MAC address, used only for the
  Wake-on-LAN magic packet fallback. `000000000000` means the host could not
  detect a MAC; treat it as "no MAC".
- `helper_port`: the wake helper's UDP port (default `47822`), or `0` when
  the helper is off. The host reads the saved value from `pairing.json`;
  `pairing --helper-port` changes it, and `host --helper-port` overrides it.
  A running helper started without `--port` also reads the saved value and
  moves to the new port within a second. Saved `0` keeps its current socket.

Older hosts sent 3 fields (`RC1 <host_id> <port>`) or 4 fields (with
`<hostname>`). A reader must accept all of them and treat the missing
`hostname`, `mac` and `helper_port` as empty: missing `mac` and `helper_port`
mean zero, "no MAC" and "helper off". New readers also accept a 5-field line
(`helper_port` missing = 0) and ignore fields after the sixth.

The MAC and helper port are LAN data only. They are never part of the wake
packets (`T_WAKE` / `T_WAKE_ACK`) and are not needed over Tailscale. They are
The MAC is detected on each run and is never saved to `pairing.json`. The
helper port is saved there as `helper_port` (default `47822`, `0` = helper
off).
Python reference: `build_beacon`, `parse_beacon`, `detect_mac` in
`agent/remotecontrol/beacon.py`.

### Relay messages (JSON over UDP, default port 47801)

| Message | Direction | Meaning |
|---|---|---|
| `{"t":"reg","room":"ABC123"}` | host -> relay | register host address; repeat to keep alive |
| `{"t":"join","room":"ABC123"}` | client -> relay | ask for the host address |
| `{"t":"peer","host":[ip,port]}` | relay -> client | host's public address |
| `{"t":"peer","client":[ip,port]}` | relay -> host | client's public address |
| `{"t":"error","reason":"..."}` | relay -> client | no such room |

Non-JSON datagrams are forwarded between the paired host and client (fallback path). The session cipher still protects them end to end; the relay cannot read video or input.

## Compatibility checklist (Python <-> Kotlin)

| Item | Python | Kotlin |
|---|---|---|
| PBKDF2 salt `"rc-proto-v1|" + host_id`, 600k rounds | `crypto.py` | `Crypto.kt` |
| HKDF info `rc-v1-dir-{0,1}` | `crypto.py` | `Crypto.kt` |
| Wake HKDF info `rc-wake-v1-dir-{0,1}` | `crypto.py` | `Crypto.kt` (item 4) |
| Wake payload `<Q16s` / `<16sBB` | `protocol.py` | `Protocol.kt` (item 4) |
| Header `<BBHIIIHH` | `protocol.py` | `Protocol.kt` |
| Video meta `<QQHHBBxx` | `protocol.py` | `Protocol.kt` |
| Input events | `inputs.py` | `Protocol.kt` |
| Key codes (X11 keysyms) | `inputs.py` | `Protocol.kt` |

Verified by `android/app/src/test/java/com/example/remotecontrol/ProtocolVectorsTest.kt` (10 JVM tests) against vectors from `agent/tools/gen_vectors.py`: the Kotlin master key, HKDF keys, sealed `HELLO` bytes, opened `HELLO_ACK`, reassembled video fragments and all input encoders match the Python implementation exactly. Rerun `gen_vectors.py` and the Android tests after any protocol change. What remains unverified is Android framework behavior on a device (MediaCodec, sockets, service).
