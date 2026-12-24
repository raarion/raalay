// app/build.gradle.kts — RaaLay Android
//
// Frontend & constants DI-SHARE dari root repo lewat assets.srcDirs
// (aturan #4: jangan copy folder, jangan sync manual):
//   - ../../frontend  -> semua file frontend dilayani NanoHTTPD dari assets
//   - ../../shared    -> constants.json dibaca runtime (aturan #5: no hardcode)
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.raalay.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.raalay.app"
        minSdk = 24          // Android 7.0 (aturan #8)
        targetSdk = 34
        versionCode = 1
        versionName = "1.0.0"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    sourceSets {
        getByName("main") {
            // SHARING frontend + shared/constants.json dari repo root
            assets.srcDirs(rootProject.file("../../frontend"), rootProject.file("../../shared"))
        }
    }

    // gagalkan build kalau ada API yang lebih baru dari minSdk (Android 7)
    lint {
        checkOnly += "NewApi"
        abortOnError = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    // NanoHTTPD + companion websocket (aturan: stdlib/ yang disebut docs)
    implementation("org.nanohttpd:nanohttpd:2.3.1")
    implementation("org.nanohttpd:nanohttpd-websocket:2.3.1")
}
