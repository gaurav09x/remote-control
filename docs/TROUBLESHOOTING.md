# Troubleshooting

## The app says no host was found

- Check the computer and the phone are on the same local network. This app does not connect over the internet.
- Make sure the host agent is running on the computer before you search from the phone.
- Some routers keep wireless devices apart from each other. If yours has a setting called client isolation or AP isolation, turn it off for your home network.
- Restart the host agent, then search again.

## Connection times out, or the firewall blocks it

- Allow the host agent through the computer firewall when it asks. If you dismissed the prompt, add an allow rule for the agent in your firewall settings.
- Check that nothing else is already using the port the agent listens on. Close the other program, or restart the agent after freeing the port.
- VPN software on either device can route traffic away from the local network. Disconnect the VPN and try again.

## The pairing code is rejected

- Codes are short lived. Generate a fresh code on the host and enter it promptly.
- Check you are entering the code shown by the host you want to control, not an old code from an earlier session.
- If the clock on either device is badly wrong, fix the time and generate a new code.

## Video is black, but input still works

- The session is connected, so pairing and networking are fine. The problem is screen capture on the host.
- On the host, check that screen recording or screen capture permission is granted to the agent.
- Locking the host, switching user, or a secure desktop prompt can blank the captured screen. Unlock the host and reconnect.
- Try disconnecting and reconnecting so capture starts again.

## Still stuck

Open an issue and include your operating system versions, whether both devices are on the same network, and the exact error message. Do not post pairing codes or screenshots that show them.
