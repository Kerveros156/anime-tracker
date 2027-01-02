import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Every build gets a strictly newer versionCode so the app can install
// updates from the desktop app without uninstalling the old copy.
val buildStamp = ((System.currentTimeMillis() - 1577836800000L) / 1000L).toInt()
val buildVersionName = "0.2." + SimpleDateFormat("yyyyMMdd.HHmmss", Locale.US).apply {
    timeZone = TimeZone.getTimeZone("UTC")
}.format(Date())

android {
    namespace = "com.animetracker.mobile"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.animetracker.mobile"
        minSdk = 24
        targetSdk = 34
        versionCode = buildStamp
        versionName = buildVersionName

        // GeckoView ships native libraries for four ABIs (~314 MB APK).
        // Real phones are ARM; keeping only ARM ABIs halves every update
        // download while still covering older 32-bit devices.
        ndk {
            abiFilters += listOf("arm64-v8a", "armeabi-v7a")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }

    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
        resources {
            excludes += setOf("META-INF/AL2.0", "META-INF/LGPL2.1")
        }
    }
}

dependencies {
    implementation("org.mozilla.geckoview:geckoview:142.0.20250827004350")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("androidx.core:core-ktx:1.15.0")
}

tasks.register("writeAndroidUpdateManifest") {
    group = "build"
    description = "Writes APK metadata (version, size, SHA-256) so the phone can self-update."
    val apkFile = layout.buildDirectory.file("outputs/apk/debug/app-debug.apk")
    val manifestFile = layout.buildDirectory.file("outputs/apk/debug/app-debug.json")
    inputs.file(apkFile)
    outputs.file(manifestFile)
    doLast {
        val apk = apkFile.get().asFile
        val out = manifestFile.get().asFile
        if (!apk.isFile) return@doLast
        val digest = MessageDigest.getInstance("SHA-256")
        apk.inputStream().use { input ->
            val buffer = ByteArray(1024 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read <= 0) break
                digest.update(buffer, 0, read)
            }
        }
        val hex = digest.digest().joinToString("") { "%02x".format(it) }
        val builtAt = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }.format(Date())
        out.writeText(
            """
            {
              "version_code": $buildStamp,
              "version_name": "$buildVersionName",
              "size": ${apk.length()},
              "sha256": "$hex",
              "built_at": "$builtAt"
            }
            """.trimIndent() + "\n"
        )
    }
}

tasks.configureEach {
    if (name == "assembleDebug") {
        finalizedBy("writeAndroidUpdateManifest")
    }
}
