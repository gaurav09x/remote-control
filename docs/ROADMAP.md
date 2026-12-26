# Roadmap

This page says what is done, what is next, and where help is welcome.
It is short on purpose. The code and the tests are the source of truth.

## Done

- Python agent and reference phone client, with 65 automated tests.
- Native Android app. It runs on the Android 11 emulator, not yet on a real phone.
- Quality presets, encoder choice, auto-connect and auto-reconnect (v0.6.x).
- CI, signed Android release builds and tagged releases with an APK.

## Next, not started

- Run the app on a real phone, including Android 14 and 15 foreground-service rules.
- Run the Windows DXGI capture and SendInput code on real hardware.
- Time hardware encoders: NVENC, Quick Sync, AMF.
- Relay: NAT hole punching.
- Pairing: forward secrecy, a PAKE or QR pairing, and authentication for relay control messages.

## Good first tasks

- Write `docs/TROUBLESHOOTING.md` from the README section and from real reports.
- Add a demo GIF and screenshots to the README.
- Make error messages name the next step the user should take.
- Add a note to the quick start for the Windows firewall prompt.

## How to take a task

1. Comment on the issue, so two people do not do the same work.
2. Read [CONTRIBUTING.md](../CONTRIBUTING.md).
3. Open one pull request per topic, and say what you ran.
