# Linux host quick start

The Windows setup script (`scripts/setup_windows.ps1`) and the Startup
shortcut are Windows only. On Linux, run the Python host directly. Screen
capture uses `mss` (X11) and input uses the `x11` injector, so an X11
session is required; Wayland support is tracked in issue #132.

## 1. Install system packages

You need Python 3.11 or newer, plus `xclip` (clipboard) and `xdotool`
(input injection). On Debian/Ubuntu:

```sh
sudo apt update
sudo apt install python3 python3-venv python3-pip xclip xdotool
```

On Fedora, the equivalents are `python3`, `xclip` and `xdotool` from `dnf`;
on Arch, install `python`, `xclip` and `xdotool` with `pacman`.

## 2. Install the Python packages

From the repository root:

```sh
python3 -m venv .venv
.venv/bin/pip install -r agent/requirements.txt
```

This installs `av`, `cryptography`, `numpy`, `pillow` and `mss`.
FFmpeg's `libx264` encoder comes with the `av` package.

## 3. Open the firewall port

The host listens on UDP 47800. If you use `ufw`, allow it from your local
network only, for example:

```sh
sudo ufw allow from 192.168.1.0/24 to any port 47800 proto udp
```

Adjust the subnet to your network. With `firewalld`, use
`sudo firewall-cmd --add-port=47800/udp --permanent` followed by
`sudo firewall-cmd --reload`, and restrict the source zone if you can.
The optional wake helper uses UDP 47822 the same way.

## 4. Start the host

```sh
cd agent
../.venv/bin/python -m remotecontrol host --bind 0.0.0.0 --port 47800
```

The host prints a `PAIRING {...}` line with the pairing code, host ID and
address. In the phone app, tap **Find laptop on this Wi-Fi**, or enter
that address, port, code and host ID by hand, then tap **Connect**. Add
`--qr` to the host command to print a pairing QR code instead.

Pairing data is stored owner-only in
`~/.config/remotecontrol/pairing.json` (or
`$XDG_CONFIG_HOME/remotecontrol/pairing.json` when `XDG_CONFIG_HOME` is set). Rotate the code with:

```sh
../.venv/bin/python -m remotecontrol pairing --rotate
```

## Notes

- Run the host inside your graphical (X11) session so `mss`, `xclip` and
  `xdotool` can reach the display; a plain SSH shell without `DISPLAY`
  cannot capture or inject input.
- `--bind 0.0.0.0` makes the host reachable by every device that can
  route to it. Use it only on networks you trust, or over Tailscale.
- Private mode blanks the screen and mutes sound on Linux too (#95).
  Sound uses `pactl` (PulseAudio/PipeWire) or `amixer` (ALSA); if neither
  works the mode stays on and a line is added to `host.log`. The blank
  window needs a graphical session with tkinter.
- There is no Linux autostart helper yet; start the host by hand, or wrap
  the command above in a systemd user service that runs after your
  graphical session starts.
