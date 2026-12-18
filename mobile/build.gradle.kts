plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

android {
    namespace = "ca.simplesecurity.pixelsleep.phone"
    compileSdk = 35

    defaultConfig {
        // Shared with :wear. The Data Layer will not connect two APKs whose
        // package names differ. See gradle.properties.
        applicationId = providers.gradleProperty("pixelsleep.applicationId").get()
        minSdk = 30
        targetSdk = 35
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
        release { isMinifyEnabled = false }
        debug { isMinifyEnabled = false }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { viewBinding = true }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.appcompat)
    implementation(libs.google.material)
    implementation(libs.play.services.wearable)
}
