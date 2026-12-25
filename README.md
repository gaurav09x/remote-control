
## Quick start
1. On a Windows PC: extract this folder, run `scripts/setup_windows.ps1` once (admin needed).  
2. Start the host: `python -m remotecontrol host --bind 0.0.0.0 --port 47800` or use the auto-start shortcut.  
3. On an Android phone: install `artifacts/remotecontrol-release.apk`.  
4. Open the app, tap **Find laptop on this Wi-Fi** (same network) or type the Tailscale IP.  
5. Enter the pairing code shown by the host and tap **Connect**.


## Building the release APK

The release APK is **not** committed to the repository. Build it yourself:

**Locally (Windows):**
1. Generate a keystore (once):  
   `keytool -genkeypair -v -keystore android/remotecontrol-release.jks -alias remotecontrol -keyalg RSA -keysize 2048 -validity 10000`
2. Set environment variables:  
   `RC_STORE_PASSWORD`, `RC_KEY_PASSWORD`, `JAVA_HOME`, `ANDROID_HOME`
3. Run `scripts/build_android.ps1`

**CI (GitHub Actions):**
- Add repository secrets: `KEYSTORE_BASE64` (base64-encoded keystore), `RC_STORE_PASSWORD`, `RC_KEY_PASSWORD`.
- Push to `main` or run the workflow manually; the APK is uploaded as an artifact.

## Security notes

- The host prints a new pairing code every run. Treat it like a password. Do not share host logs.
- The auto-start script binds the host to `0.0.0.0` so phones on the LAN can reach it. Only run it on networks you trust.
- The firewall rule opens UDP port 47800. Remove it if you stop using the app.
- The app uses a 128-bit pairing token, PBKDF2 600k, and disables backups and cleartext traffic.
- The host keeps a single-instance lock; a second launch exits immediately.