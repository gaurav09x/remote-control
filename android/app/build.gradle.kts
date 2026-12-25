plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.remotecontrol"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.example.remotecontrol"
        minSdk = 28
        targetSdk = 35
        versionCode = 6
        versionName = "0.6.0"
    }

    signingConfigs {
        val storePass = System.getenv("RC_STORE_PASSWORD")
        val keyPass = System.getenv("RC_KEY_PASSWORD")
        if (storePass != null && keyPass != null) {
            create("release") {
                storeFile = file("../remotecontrol-release.jks")
                storePassword = storePass
                keyAlias = "remotecontrol"
                keyPassword = keyPass
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    gradle.taskGraph.whenReady {
        if (allTasks.any { it.name.contains("Release", ignoreCase = true) }) {
            if (System.getenv("RC_STORE_PASSWORD") == null || System.getenv("RC_KEY_PASSWORD") == null) {
                error("RC_STORE_PASSWORD and RC_KEY_PASSWORD must be set for release builds")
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
