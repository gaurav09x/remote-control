# File transfer design

Status: in progress. Protocol codecs, the host receiver and the Android send sheet are in. The host window progress row and the real phone check are open. Closes #138 when merged.

## Goal

Send files between the phone and the laptop inside the encrypted session.
Transfer must not block video or input. Old builds keep working.

## Capability and safety

- Use the reserved `CAP_FILE_TRANSFER` (`0x08`) flag in `HELLO` / `HELLO_ACK`.
- File transfer is off unless both sides list the flag. The user starts each
  transfer from the phone or the host window.
- Pairing approval (#58) is a security step before this feature ships.
- The host saves files only in a configured folder from the host config
  (default: `Downloads/RemoteControl`). Absolute paths, `..`, and symlinks
  outside the folder are rejected.
- Received files never run automatically. The phone saves through the
  Android Storage Access Framework picker.
- Limits: max 2 GiB per file, max one active transfer at a time, max 200
  files per offer. Free space is checked before accept.

## Packets and wire format

New packet types in the encrypted session (20-byte header, existing key):

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x30 | `FILE_OFFER` | sender -> receiver | `<u32 xid, u16 name_len, u64 size, u32 crc32, utf8 name>` |
| 0x31 | `FILE_ACCEPT` | receiver -> sender | `<u32 xid, u8 status>` status 0 ok, 1 refused, 2 no space, 3 bad path |
| 0x32 | `FILE_CHUNK` | sender -> receiver | `<u32 xid, u32 offset, u16 len, bytes data>` |
| 0x33 | `FILE_CHUNK_ACK` | receiver -> sender | `<u32 xid, u32 next_offset>` |
| 0x34 | `FILE_DONE` | sender -> receiver | `<u32 xid>` |
| 0x35 | `FILE_RESULT` | receiver -> sender | `<u32 xid, u8 status>` status 0 ok, 1 checksum, 2 cancelled, 3 failed |
| 0x36 | `FILE_CANCEL` | both | `<u32 xid>` |

- Chunk payload: 1024 bytes of file data, so one chunk datagram fits in the
  1200-byte MTU with the header and tag.
- One chunk per datagram, sent paced (for example 64 chunks per second) so
  video keeps its bandwidth. Pause automatically while the phone is idle
  or link loss is high.
- `FILE_CHUNK_ACK.next_offset` is the next byte the receiver needs. It works
  as cumulative ack and resume point.
- Sender keeps a small window (16 chunks). Lost chunks are resent from the
  last acked offset. Duplicate chunks are ignored by offset.
- Names are UTF-8, max 255 bytes, base name only.
- `xid` is a random u32 chosen by the sender.

## Resume and cancel

- The receiver keeps a `.part` file and its received offset for the session.
  On reconnect a new `FILE_OFFER` for the same name and size can resume from
  the `.part` length if the user accepts.
- Cancel from either side sends `FILE_CANCEL` and removes the `.part` file.
- A resumed transfer restarts checksum verification from the first byte.

## Host and Android work

### Host
- New `files.py` module with offer validation, safe path join, chunk writer,
  crc32 check, and a transfer state machine. Tests use a temp folder and a
  fake clock.
- Runs on its own worker thread. Network thread only queues control packets.
- Host window shows progress and a Cancel button.

### Android
- File picker for send, folder picker for receive.
- Progress row with name, percent, speed and Cancel.
- A queued offer waits while a transfer is active.
- No storage permission is needed on Android 10+ with the system pickers.

## Tests

- Python unit tests: offer/accept payloads, path rejection, size and file
  count limits, chunk framing, ack/resend, checksum failure, cancel, resume.
- Protocol vectors for the new packet types in Python, Kotlin and
  `ProtocolVectorsTest`.
- Android JVM tests for state labels, percent and resume offset rules.
- Loopback integration test: send a small file both ways and compare bytes.
- Real phone check: send and receive a 10 MB file during a live video
  session; verify video stays usable and cancel works. Record in
  `docs/TESTING.md`.

## Rollout

1. Protocol and vectors behind `CAP_FILE_TRANSFER` (off by default).
2. Host module and tests.
3. Android file picker, progress and tests.
4. Pairing approval (#58) before release. Docs and CHANGELOG.
