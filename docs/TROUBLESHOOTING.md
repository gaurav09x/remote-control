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

- The host keeps its pairing code in `pairing.json` and reuses it on every start, so the code is persistent and does not expire between sessions.
- Check you typed the code shown by the host you want to control.
- If you think the code leaked, rotate it with `pairing --rotate`, then enter the new code.

## Video is black, but input still works

- The session is connected, so pairing and networking are fine. The problem is screen capture on the host.
- On Windows, check whether the host is showing the lock screen or the secure desktop prompt that appears with UAC, as either can blank the captured screen.
- Locking the host, switching user, or a secure desktop prompt can blank the captured screen. Unlock the host and reconnect.
- Try disconnecting and reconnecting so capture starts again.

## The host will not wake from sleep

- Waking works through the small wake helper on the host. Check the helper is installed and running, and restart it if it has stopped.
- Check the helper and the phone are on the same local network. A wake request from another network, or through a VPN, may never reach the host.
- Some computers only wake from sleep and not from hibernation or a full shutdown. Try sleep first, and check the computer's power settings allow wake timers and network wake.
- If the host wakes but the app still cannot connect, wait a few seconds for the network to come back, then search again. The host agent may also need a restart after wake.

## Windows firewall prompts keep coming back

- Allow the host agent on private networks when Windows asks. Home networks are usually private, while public networks are blocked more strictly, so check the network type if the prompt never appears.
- If you clicked Cancel or blocked the agent by mistake, open Windows Defender Firewall, choose "Allow an app through firewall", and allow the host agent on private networks.
- Moving or updating the agent can make Windows treat it as a new program and ask again. Allow the new copy, and remove old allow rules for copies you no longer use.
- If the phone still cannot connect after allowing the agent, check the wake helper is allowed too, and that no other security software is blocking the connection.

## Still stuck

Open an issue and include your operating system versions, whether both devices are on the same network, and the exact error message. Do not post pairing codes or screenshots that show them.
