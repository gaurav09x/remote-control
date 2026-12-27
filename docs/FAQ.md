# Frequently asked questions

## What does Remote Control do?

Remote Control lets you control a Windows PC from an Android phone. The
Windows agent runs on the PC and the Android app connects to it over your
local network or over Tailscale.

## Do I need to expose my PC to the internet?

No. On a local network the phone connects directly to the PC. Away from
home, use Tailscale so the connection stays inside your private tailnet
instead of opening a port on your router.

## Which address should I enter in the app?

Use the address the agent reports for the network you are on. On the same
Wi-Fi network that is usually the PC local network address. Over Tailscale
it is the PC Tailscale address. If the address changes after a restart,
check whether your router assigned a new local address.

## Why can the phone not reach the PC?

Confirm both devices are on the same network, or that Tailscale is
connected on both. Then check that the agent is running on the PC and that
Windows Firewall allows it on the network profile you are using. See
[TROUBLESHOOTING.md](./TROUBLESHOOTING.md) for step by step checks.

## Can it wake a sleeping PC?

Wake support depends on your hardware, network adapter settings and
whether the PC is wired or on Wi-Fi. See [WAKE_PLAN.md](./WAKE_PLAN.md)
for the current state and requirements.

## Is it safe to use on a shared network?

Treat the agent like any other remote access tool. Only run it on networks
you trust, keep the PC and phone updated, and prefer Tailscale over port
forwarding. See [SECURITY.md](../SECURITY.md) for reporting security
issues.

## How do I report a problem?

Open an issue with the Windows and Android versions, whether you connected
over LAN or Tailscale, the steps to reproduce the problem, and any error
shown by the app or agent. Remove private addresses and other sensitive
details before posting.
