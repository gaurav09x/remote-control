plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val rcStorePassword = System.getenv("RC_STORE_PASSWORD")
val rcKeyPassword = System.getenv("RC_KEY_PASSWORD")
val rcKeyAlias = System.getenv("RC_KEY_ALIAS") ?: "remotecontrol"
val rcKeystore = file(System.getenv("RC_KEYSTORE_PATH") ?: "../remotecontrol-release.jks")
val hasReleaseSigning = rcStorePassword != null && rcKeyPassword != null

android {
    namespace = "com.example.remotecontrol"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.example.remotecontrol"
        minSdk = 28
        targetSdk = 35
        versionCode = 10
        versionName = "0.9.0"
    }

    signingConfigs {
        // The release key comes from environment variables only. No secret is
        // stored in the repository. See README.md, "Signed release build".
        if (hasReleaseSigning) {
            create("release") {
                storeFile = rcKeystore
                storePassword = rcStorePassword
                keyAlias = rcKeyAlias
                keyPassword = rcKeyPassword
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            signingConfig = signingConfigs.findByName("release")
        }
    }

    gradle.taskGraph.whenReady {
        val buildingRelease = allTasks.any { it.name.contains("Release", ignoreCase = true) }
        if (buildingRelease) {
            if (!hasReleaseSigning) {
                error("RC_STORE_PASSWORD and RC_KEY_PASSWORD must be set for release builds")
            }
            if (!rcKeystore.isFile) {
                error(
                    "Release keystore not found at ${rcKeystore.absolutePath}. " +
                        "Create android/remotecontrol-release.jks or set RC_KEYSTORE_PATH.",
                )
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }
}

// No third-party runtime dependencies: plain Android framework + Kotlin stdlib.
// JUnit is test-only, for the cross-language protocol vector tests.
dependencies {
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
