# Security policy

## Reporting a vulnerability

Please do not open a public issue for security problems. Use GitHub's private
vulnerability reporting on this repository (Security tab, "Report a
vulnerability"), or contact the maintainer privately.

Include:

- a description of the problem and its impact;
- the version or commit where you saw it;
- steps to reproduce it.

Expect an initial reply within a few days. Please give time for a fix before
you publish details.

## Scope

This project handles remote keyboard and mouse control, so security reports
are welcome. In scope: the pairing and encryption code, the network protocol,
input handling, the Android app and the host scripts.

## Design notes

The README has the security model and its known limits.

Wake feature notes (0.7.0): the wake helper on UDP 47822 reuses the pairing
code and host id. It accepts only sealed `T_WAKE` packets with a timestamp
within 10 minutes, drops bad, old or replayed packets without a reply, keeps
a bounded nonce cache and rate-limits failures per IP. Wake keys are domain
separated from session keys. The optional LAN wake-up packet is
unauthenticated and can only wake a laptop from sleep on the same LAN; the
MAC address stays on the LAN and is never sent in wake packets.

## Supported versions

Only the latest release receives security fixes.
