# Wake-on-LAN plan (v0.7.0)

Status: **implemented in 0.7.0.** Work items 1-8 are merged or in review.
(Phase 2 relay is not part of 0.7.0.)

Goal: a **Wake laptop** button in the Android app that starts the host on the
laptop. It must work on the local network (LAN) and over Tailscale, and it
must not weaken the existing pairing and encryption.

## 1. What can and cannot work

These limits come from the operating system and the network, not from this
project.

| Case | Can the phone start the laptop? | How |
|---|---|---|
| Laptop on, user logged in, host closed or crashed | Yes | Sealed wake request to the wake helper on the laptop |
| Laptop in sleep (S3) or hibernate (S4), phone on the same LAN | Yes | Wake-on-LAN magic packet from the phone (no reply possible) |
| Laptop in sleep (S3), phone on Tailscale | Not directly | Keep the laptop awake on AC, or use the Phase 2 relay |
| Laptop shut down, or Fast Startup | No | WOL does not work from a full shutdown |
| Laptop at the Windows login screen, nobody logged in | No | A normal user process does not run before login |

Why:

- **Wake-on-LAN (WOL) is a Layer 2 broadcast.** It reaches the laptop only
  from the same LAN. Tailscale is a Layer 3 overlay and does not carry LAN
  broadcasts. Tailscale has an internal peer API (`/v0/wol`) but it has no
  public UI or stable contract, so this project does not depend on it.
- **WOL has no authentication.** Anyone on the LAN can send a magic packet.
  The optional SecureOn password is plaintext and not supported by all
  adapters. A magic packet can only wake the laptop; it cannot start the
  host or read anything.
- **The login screen cannot be captured.** A normal user process runs only
  after login. This plan does not add a SYSTEM service, auto-login or a
  lock-screen agent.
- **A sleeping laptop cannot run the helper.** So over Tailscale, sleep is
  covered by keeping the laptop awake on AC (the host already does this; the
  helper can do it too) and, optionally, by the Phase 2 relay.

## 2. Components

### 2.1 Wake helper (`agent/remotecontrol/wake.py`)

A small normal-user process on the laptop. It starts at login with the host
and listens on **UDP 47822**.

- It reuses the existing pairing data (`pairing.json`): the same pairing
  code and host id. No second password to manage.
- It accepts only sealed `T_WAKE` packets (see Section 3).
- On a valid request it checks the host lock. If the host is not running, it
  starts the host with the same command as the Startup launcher. Then it
  sends `T_WAKE_ACK`.
- Invalid, old or replayed packets are dropped **without a reply**.
- Same per-IP rate limit as the host: 10 failures in 60 s blocks that IP for
  60 s.
- One instance only, using the existing instance lock pattern.
- Optional `--keep-awake` keeps the laptop awake while the host is stopped.
  Off by default.
- New CLI command: `python -m remotecontrol helper`.

### 2.2 Protocol additions

New packet types on the existing 20-byte header. No change to video or input.

| Type | Name | Direction | Payload |
|---:|---|---|---|
| 0x20 | `T_WAKE` | phone -> helper | `<u64 unix_time_ns><16-byte nonce>` (24 bytes) |
| 0x21 | `T_WAKE_ACK` | helper -> phone | `<16-byte nonce><u8 state><u8 reserved>` (18 bytes) |

`state`: `0` = host already running, `1` = host started, `2` = host starting,
retry soon.

Keys (domain separated from video and input):

1. `master` is the existing PBKDF2 value (code + host id, 600,000 rounds).
2. `key_wake_c2h = HKDF-SHA256(master, salt = session, info = "rc-wake-v1-dir-0")`.
3. `key_wake_h2c = HKDF-SHA256(master, salt = session, info = "rc-wake-v1-dir-1")`.

Nonce: `session || seq || 0`, as in the existing protocol. Encryption is
ChaCha20-Poly1305 with the header as associated data.

Rules that close the loopholes:

- **Time bound:** reject if `unix_time_ns` is more than 10 minutes from the
  helper clock. (Wall clock, not the monotonic clock, because there is no
  session yet.)
- **Replay bound:** the helper keeps a nonce cache for 20 minutes, at most
  8192 entries. The phone sends the same sealed datagram again on a retry.
  The helper decrypts it and returns the cached `T_WAKE_ACK` for the same
  nonce. It never accepts a second different plaintext under the same nonce.
- **Silent drop:** wrong code, wrong host id, bad tag, old timestamp, blocked
  IP: no reply. The phone cannot use the helper as an oracle.
- **No new key material on the wire.** The MAC address is not part of the
  helper protocol. The phone only needs it for the LAN magic packet.

### 2.3 Beacon change

The host LAN beacon becomes:

```text
RC1 <host_id> <port> <hostname> <mac> <helper_port>
```

- `mac` is 12 lowercase hex characters, no separators.
- `helper_port` is the helper port (default `47822`, `0` if the helper is
  off).
- Older clients read the first fields and ignore the rest.
- The beacon is broadcast on the LAN only. The MAC is link-layer data that
  every device on the LAN can already see. `pairing` also prints the MAC and
  helper port for manual entry.

### 2.4 Android app

- **Wake laptop** button on the main screen.
- Optional **Tailscale address** field. The wake request goes to the Tailscale
  address if set, else to the laptop address field, on the helper port.
- `PairingStore` saves the MAC and helper port, encrypted like the other
  saved fields.
- **Wake flow:** send the sealed `T_WAKE` every 1 s with the same bytes, up
  to 20 s, until `T_WAKE_ACK`. Then show the state and auto-connect once the
  host is ready. Stop at once on a rejected code (same idea as
  `HELLO_REJECT`) or after the timeout.
- **LAN fallback (opt-in):** if there is no ACK, the phone is on Wi-Fi, a MAC
  is saved, and the user enabled the option, send 3 magic packets to
  `255.255.255.255:9`. Show a note that this only works from sleep or
  hibernate. No new Android permission is needed (`INTERNET` covers UDP
  broadcast after `setBroadcast(true)`).

### 2.5 Scripts and firewall

- `setup_windows.ps1` adds an inbound UDP 47822 rule, allowed only from
  `LocalSubnet`, `100.64.0.0/10` and `fd7a:115c:a1e0::/48`. The existing
  UDP 47800 rule gets the same scope.
- The Startup launcher starts the host and the helper. The helper is
  optional and can be turned off during setup.
- The script checks `powercfg /a` and `powercfg /devicequery wake_armed` and
  prints clear steps to enable WOL (`Set-NetAdapterPowerManagement
  -WakeOnMagicPacket Enabled`, turn off Fast Startup).
- The helper is a normal user process. No service, no admin rights.

### 2.6 Phase 2 (optional, separate release)

`agent/tools/wol_relay.py`: a small always-on relay that runs on a device
that is always on in the same LAN (for example a Raspberry Pi). The phone
sends a sealed wake request over Tailscale to the relay. The relay holds a
MAC allow-list and sends the magic packet on the LAN. It has its own pairing
and uses only the `cryptography` package. This is the only way to wake a
sleeping laptop over Tailscale. It is not part of 0.7.0.

## 3. Out of scope

- Auto-login, SYSTEM services, or any agent that runs at the login screen.
- Wake from full shutdown or Fast Startup.
- Sending the pairing code, MAC or any secret in the clear.
- Changing the host port, the video protocol, or the existing handshake.
- Reusing the `v0.6.1` tag. Release 0.7.0 gets a new tag.

## 4. Work items (one issue each)

| # | Issue | Area | Depends on |
|---:|---|---|---|
| 1 | Add `T_WAKE` / `T_WAKE_ACK` types, wake keys and packet helpers | `protocol.py`, `crypto.py` | — |
| 2 | Add wake helper: auth, replay cache, timestamp window, rate limit, host start | `wake.py`, `__main__.py` | 1 |
| 3 | Add MAC and helper port to the host beacon and `pairing` output | `host.py`, `pairing.py` | — |
| 4 | Generate wake vectors and add Kotlin parity tests | `tools/gen_vectors.py`, `ProtocolVectorsTest.kt` | 1 |
| 5 | Add `WakeClient.kt`, Wake button, Tailscale field, saved MAC/port, LAN fallback | Android | 1, 3, 4 |
| 6 | Update setup script: firewall scope, helper autostart, WOL check | `scripts/setup_windows.ps1` | 2 |
| 7 | Tests: unit, helper end-to-end on loopback, manual WOL/Tailscale checklist | `agent/tests/`, `docs/TESTING.md` | 2, 5 |
| 8 | Docs and release: PROTOCOL, ARCHITECTURE, README, CHANGELOG, version 0.7.0 / versionCode 8, tag `v0.7.0` | docs | all |

## 5. Acceptance criteria

- Python tests pass, including new wake tests: valid wake, wrong code,
  tampered tag, old timestamp, replay, retry returns the cached ACK, rate
  limit, host-already-running state, helper starts a stopped host (injected
  launcher in tests).
- Android `assembleDebug testDebugUnitTest` passes, including wake packet
  parity with Python.
- A bad or replayed packet gets no reply.
- Manual checks on real hardware (recorded in `docs/TESTING.md`):
  - LAN: host stopped -> Wake button starts it; then connect works.
  - Tailscale: safe wake over the tailnet reaches the helper.
  - Sleep: LAN magic packet wakes the laptop; a note explains the Tailscale
    sleep limit.
  - Firewall: UDP 47822 is closed from outside the allowed ranges.

## 6. Working agreement (open-source repo)

- One issue per work item. One branch per issue, for example
  `feat/wake-protocol`. Open a pull request to `main`.
- CI (`.github/workflows/ci.yml`) must pass before merge. A protocol change
  also regenerates `docs/protocol_vectors.json`.
- Security-sensitive changes (auth, replay, firewall) get extra review and a
  note in `SECURITY.md` if the security model changes.
- Never commit personal data: no real MAC addresses, IPs, pairing codes,
  logs, keystores or APKs.
- Update `CHANGELOG.md` under `0.7.0`. Release only after the merge, with a
  new tag `v0.7.0`.
- Contributors can start on items 4 and 8 after the protocol is merged.

## 7. Sources

- Tailscale, Wake-on-LAN and sleep: https://tailscale.com/blog/wake-on-lan-tailscale-upsnap
- Tailscale WOL support issue: https://github.com/tailscale/tailscale/issues/306
- Microsoft WOL behavior: https://learn.microsoft.com/en-us/troubleshoot/windows-client/setup-upgrade-and-drivers/wake-on-lan-feature
- Windows firewall address scope: `New-NetFirewallRule -RemoteAddress`
- Windows adapter power: `Set-NetAdapterPowerManagement -WakeOnMagicPacket Enabled`
- Open-source apps with the same limits: UpSnap, `andygrundman/tailscale-wakeonlan`,
  `wol-light`, `wake-kmp`.
