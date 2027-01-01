plugins {
    id("com.android.application")
}

android {
    namespace = "com.earread.podcast"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.earread.podcast"
        minSdk = 26
        targetSdk = 30
        versionCode = 10
        versionName = "1.3.2"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}