# Roadmap

This page says what is done, what is next, and where help is welcome.
It is short on purpose. The code and the tests are the source of truth.

## Done

- Python agent and reference phone client, with 206 automated tests.
- Native Android app, with 52 JVM tests. It runs on the Android 11 emulator and on real phones with Android 12 and 14.
- Windows DXGI capture and SendInput, run on a real Windows 10 laptop.
- Quality presets, encoder choice, auto-connect and auto-reconnect (v0.6.x).
- CI, signed Android release builds and tagged releases with an APK.

## Next, not started

- Run the app on a real phone with Android 15, for its foreground-service rules.
- Time hardware encoders: NVENC, Quick Sync, AMF.
- Relay: NAT hole punching.
- Pairing: forward secrecy, a PAKE, and authentication for relay control messages. (QR pairing is in 0.7.0.)

## Good first tasks

- Make error messages name the next step the user should take.
- Add a note to the quick start for the Windows firewall prompt.

## How to take a task

1. Comment on the issue, so two people do not do the same work.
2. Read [CONTRIBUTING.md](../CONTRIBUTING.md).
3. Open one pull request per topic, and say what you ran.
