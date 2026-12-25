# Build the Android release APK locally.
# Set RC_STORE_PASSWORD and RC_KEY_PASSWORD in your environment before running.
# Set JAVA_HOME and ANDROID_HOME (or ANDROID_SDK_ROOT) as well.

$ErrorActionPreference = "Stop"

if (-not $env:RC_STORE_PASSWORD) { throw "RC_STORE_PASSWORD is not set" }
if (-not $env:RC_KEY_PASSWORD) { throw "RC_KEY_PASSWORD is not set" }
if (-not $env:JAVA_HOME) { throw "JAVA_HOME is not set" }
if (-not $env:ANDROID_HOME -and -not $env:ANDROID_SDK_ROOT) { throw "ANDROID_HOME or ANDROID_SDK_ROOT is not set" }

$androidHome = if ($env:ANDROID_HOME) { $env:ANDROID_HOME } else { $env:ANDROID_SDK_ROOT }
$env:ANDROID_SDK_ROOT = $androidHome

$gradle = Join-Path $env:JAVA_HOME "bin\gradle.exe"
if (-not (Test-Path $gradle)) {
    # fallback to system gradle
    $gradle = "gradle"
}

Push-Location (Join-Path $PSScriptRoot "..\android")
try {
    & $gradle assembleRelease --no-daemon
} finally {
    Pop-Location
}
