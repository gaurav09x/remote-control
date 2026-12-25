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

The security model and its known limits are in
[docs/DECISIONS.md](docs/DECISIONS.md). The README has user-facing security
notes.

## Supported versions

Only the latest release receives security fixes.
