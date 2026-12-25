# Build the Android release APK locally.
#
# Before running, set these environment variables:
#   RC_STORE_PASSWORD  keystore password
#   RC_KEY_PASSWORD    key password
#   JAVA_HOME          JDK 17
#   ANDROID_HOME       Android SDK (or ANDROID_SDK_ROOT)
# Optional:
#   RC_KEYSTORE_PATH   keystore file (default: android\remotecontrol-release.jks)
#   RC_KEY_ALIAS       key alias (default: remotecontrol)

$ErrorActionPreference = "Stop"

if (-not $env:RC_STORE_PASSWORD) { throw "RC_STORE_PASSWORD is not set" }
if (-not $env:RC_KEY_PASSWORD) { throw "RC_KEY_PASSWORD is not set" }
if (-not $env:JAVA_HOME) { throw "JAVA_HOME is not set" }
if (-not $env:ANDROID_HOME -and -not $env:ANDROID_SDK_ROOT) { throw "ANDROID_HOME or ANDROID_SDK_ROOT is not set" }

$androidHome = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { $env:ANDROID_SDK_ROOT }
$env:ANDROID_SDK_ROOT = $androidHome

$androidDir = Join-Path $PSScriptRoot "..\android"
$keystore = if ($env:RC_KEYSTORE_PATH) { $env:RC_KEYSTORE_PATH } else { Join-Path $androidDir "remotecontrol-release.jks" }
if (-not (Test-Path $keystore)) {
    throw "Keystore not found at $keystore. Create it first (see README.md) or set RC_KEYSTORE_PATH."
}

Push-Location $androidDir
try {
    & ".\gradlew.bat" assembleRelease --no-daemon
    if ($LASTEXITCODE -ne 0) { throw "Gradle failed with exit code $LASTEXITCODE" }
    Write-Host ""
    Write-Host "Release APK: app\build\outputs\apk\release\app-release.apk"
} finally {
    Pop-Location
}
