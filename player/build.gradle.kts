plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.muteharam.player"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.muteharam.player"
        minSdk = 26
        targetSdk = 34
        // GitHub's build number: Update app compares it with the newest build on GitHub
        val build = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionCode = build
        versionName = "0.1.$build"
        buildConfigField("int", "BUILD_NUMBER", build.toString())
    }

    buildFeatures {
        buildConfig = true
    }

    // One fixed key for every GitHub build (from the repository's secrets), so a new build installs as an update
    // over the old one ("Update app") instead of Android refusing it as a different app with the same name.
    val keystore = System.getenv("PLAYER_KEYSTORE")
    signingConfigs {
        if (keystore != null && file(keystore).exists()) {
            create("shared") {
                storeFile = file(keystore)
                storePassword = System.getenv("PLAYER_KEYSTORE_PASSWORD")
                keyAlias = "player"
                keyPassword = System.getenv("PLAYER_KEYSTORE_PASSWORD")
            }
        }
    }
    buildTypes {
        getByName("debug") {
            signingConfigs.findByName("shared")?.let { signingConfig = it }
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

dependencies {
    val media3 = "1.5.1"
    implementation("androidx.media3:media3-exoplayer:$media3")
    implementation("androidx.media3:media3-exoplayer-hls:$media3")
    implementation("androidx.media3:media3-exoplayer-dash:$media3")
    implementation("androidx.media3:media3-ui:$media3")
    implementation("androidx.appcompat:appcompat:1.7.0")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
