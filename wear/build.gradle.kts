plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}

android {
    namespace = "ca.simplesecurity.pixelsleep"
    compileSdk = 35

    defaultConfig {
        // Shared with :mobile. See the Data Layer identity note in
        // gradle.properties before changing this.
        applicationId = providers.gradleProperty("pixelsleep.applicationId").get()
        minSdk = 34
        // Deliberately 35, not 36. Targeting API 36 switches the platform to
        // granular android.permission.health.* enforcement and BODY_SENSORS
        // stops granting access to the raw vendor PPG sensor.
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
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
