# Quick Launch and Terminal design and security review (#264)

Status: design only. No code. This note answers the "design and security
review first" rule in `docs/PLAN.md` (F) before any work starts.

## Goal

Add a `Quick Launch` card on the phone home screen with app tiles and one
`+ Add` tile. Add a `Terminal` entry to Quick Actions that opens a full
screen terminal. The host holds an allowlist of apps and commands. Nothing
runs if it is not on the list.

## Open question to the maintainer

Before code starts, answer these questions on issue #264:

1. Is a full terminal in scope, or only fixed commands from the allowlist?
   A free terminal gives a phone full control of a shell. The session
   already gives input and keyboard control, so the extra risk is small,
   but the phone is a new place to run commands from.
2. Who edits the allowlist: the host window, a host command line flag, or a
   JSON file? The plan's H2 step says the host window shows a read-only
   list until saved allowlist exists.
3. Does an allowlist entry need a host-side prompt the first time a phone
   starts it, like pairing approval (#58)?
4. Should the phone show the warning for each first launch of an entry, or
   only once per install?

## Threat review

| Risk | What stops it |
|---|---|
| A phone starts any app or command | The host checks the entry against the allowlist before it runs. A miss returns a refusal status and runs nothing. |
| Path trick on an allowlist name | The host stores entries as full paths. It compares the canonical path with the stored path. It never joins phone text into a path. |
| Shell text injection in Terminal | If free text is allowed, the host runs only the fixed command for the chosen entry, or runs a shell with the user's session. No phone text is put into a command line. |
| Old phone or host | New capability flag. Old builds do not set the flag and get no new messages. |
| Drive-by launch from another app on the phone | The phone app sends a launch only while the session is connected and unlocked. The host logs each launch. |
| Run a file from the phone | Out of scope. Quick Launch starts allowlisted entries only. It never opens phone files. |
| Too many launches | Host rate limit: 10 launches per minute per session. Over the limit is refused with a status. |

## Capability and wire format (proposal)

- Use a new capability flag `CAP_QUICK_LAUNCH` (`0x80`) in `HELLO` /
  `HELLO_ACK`. Update `docs/PROTOCOL.md` flag list and the capability
  sentence ("file transfer flag is reserved" text is also out of date).
- New packet types after `0x36`:

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x37 | `LAUNCH_LIST_REQ` | phone -> host | empty |
| 0x38 | `LAUNCH_LIST` | host -> phone | `<u16 count>` then `count` rows: `<u16 id, u8 kind, utf8 name, utf16 label>` (kind `0` app, `1` folder, `2` command) |
| 0x39 | `LAUNCH_RUN` | phone -> host | `<u16 id, u8 confirm>` |
| 0x3A | `LAUNCH_RESULT` | host -> phone | `<u16 id, u8 status>` status `0` started, `1` not on list, `2` rate limited, `3` failed |

- Limits: max 64 entries, name max 255 bytes, label max 63 chars.
- Capability version stays 1. Old host ignores the new types and never
  sends `LAUNCH_LIST`. The phone hides the card and the Terminal entry
  (#193 rule: no dead buttons).
- `Terminal` is a command entry with `kind = 2` that opens the terminal
  screen. Text typed in it is sent over the existing session as fixed
  command text only when the allowlist has a shell entry.

## Host side

- New `launch.py`: allowlist load (JSON file next to `pairing.json`),
  path canonical compare, rate limiter with a `monotonic` clock, and a
  launcher with an injectable `opener` for tests.
- The allowlist file is host-only. The phone gets the list show names only.
- Launch calls run on a worker thread. The network thread only queues the
  request.
- Log each launch with the entry name and result in `host.log`.

## Phone side

- `Quick Launch` card on the home screen: tiles 48 dp icon, 12 sp label,
  one `+ Add` tile. `+ Add` opens a page that says the host owns the list
  and shows the read-only list (same content as H2).
- `Terminal` entry in Quick Actions opens a full screen: black background,
  mono 13 sp text, a key row above the keyboard.
- Before first use of any entry, a warning dialog: "This runs an item on
  your laptop. Start it only if you trust the network and host." The user
  must tap **Continue**. Store the answer in `SharedPreferences`.
- Status `1` or `2` shows a short toast: "Not on the host allowlist" or
  "Too many launches. Wait a minute."

## Tests and checks

- Python unit tests: list load roundtrip, canonical path compare, refused
  entry runs nothing, rate limit and recovery, `LAUNCH_LIST`/`LAUNCH_RUN`/
  `LAUNCH_RESULT` payloads, old host and old phone paths.
- Vectors in `docs/protocol_vectors.json` for 0x37 to 0x3A, checked in
  Python, Kotlin and `ProtocolVectorsTest`.
- Android JVM tests for the warning gate, hidden card without the
  capability, and the status toast text rule.
- `docs/ANDROID_DESIGN.md`, `docs/PROTOCOL.md` flag and packet tables,
  `CHANGELOG.md`.
- Real phone check in `docs/TESTING.md`: add an entry on the host, see the
  tile on the phone, accept the warning, see the app open on the laptop;
  try an entry not on the list and see the refusal.

## Steps (one PR each, after the maintainer answers)

1. This design note, question on #264.
2. Protocol: capability flag, 4 packet types, vectors, Python codecs.
3. Host `launch.py`, allowlist file, rate limit, host tests.
4. Phone: Quick Launch card, `+ Add` read-only list, warning, Terminal
   screen.
5. Real phone check and docs.
