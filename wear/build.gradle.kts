plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

android {
    namespace = "ca.simplesecurity.pixelsleep"
    compileSdk = 36

    defaultConfig {
        // Shared with :mobile. See the Data Layer identity note in
        // gradle.properties before changing this.
        applicationId = providers.gradleProperty("pixelsleep.applicationId").get()
        minSdk = 34
        // API 36. Wear OS 6 and later grant body-sensor access, including the
        // raw vendor PPG sensor, through android.permission.health.READ_HEART_RATE.
        // Targeting 35 and asking for BODY_SENSORS registered the sensor but
        // delivered no events on a Pixel Watch 5 running Wear OS 7.
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
    }

    signingConfigs {
        // Fixed key shared by both modules, so the phone and watch apps always
        // carry the same certificate and updates install in place. See
        // signing/README.md. Stated here explicitly because the default
        // ~/.android/debug.keystore is not reliably picked up on CI runners.
        getByName("debug") {
            storeFile = rootProject.file("signing/debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
        debug {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        viewBinding = true
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.wear)
    implementation(libs.play.services.wearable)
}
