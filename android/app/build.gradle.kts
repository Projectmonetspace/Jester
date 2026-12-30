// Jester for Android: an AccessibilityService that reads the screen and acts, plus an overlay HUD.
// Distributed as an APK through GitHub Releases, not the Play Store (see docs/ANDROID.md).
plugins {
    id("com.android.application")
    kotlin("android")
    kotlin("plugin.compose")
}

android {
    namespace = "dev.jester.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "dev.jester.app"
        minSdk = 30          // takeScreenshot() and the accessibility overlay APIs we rely on
        targetSdk = 35
        versionName = System.getenv("JESTER_VERSION_NAME")?.ifBlank { null }
            ?: Regex("""__version__ = "([^"]+)"""").find(rootDir.resolve("../core/jester_core/__init__.py").readText())!!.groupValues[1]
        // 0.6.2 → 602: a phone only installs an update with a higher code. (Up to 0.6.0 it was the build's number, 90.)
        versionCode = Regex("""^(\d+)\.(\d+)\.(\d+)""").find(versionName!!)!!.destructured
            .let { (major, minor, patch) -> major.toInt() * 10_000 + minor.toInt() * 100 + patch.toInt() }
        testInstrumentationRunner = "dev.jester.app.WakeOnDevice"
        buildConfigField("String", "GIT_SHA", "\"${(System.getenv("GITHUB_SHA") ?: "local").take(7)}\"")
    }

    // Release signing comes from CI secrets. Without them, release builds use the debug key so they still
    // install (fine for trying it out; an update signed with a different key needs an uninstall first).
    val ks = System.getenv("JESTER_KEYSTORE")
    signingConfigs {
        if (ks != null) create("release") {
            storeFile = file(ks)
            storePassword = System.getenv("JESTER_KEYSTORE_PASSWORD")
            keyAlias = System.getenv("JESTER_KEY_ALIAS")
            keyPassword = System.getenv("JESTER_KEY_PASSWORD")
        }
    }

    buildTypes {
        // Opt in so ordinary CI, user builds and release signing stay unchanged.
        if (project.hasProperty("jesterPreview")) create("preview") {
            initWith(getByName("debug"))
            isDebuggable = false
            applicationIdSuffix = ".preview"
            versionNameSuffix = "-preview"
            matchingFallbacks += "debug"
            signingConfig = signingConfigs.getByName("debug")
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (project.hasProperty("deviceTest")) proguardFiles("proguard-device-test.pro")
            signingConfig = if (ks != null) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }

    // The test on a real Android (WakeOnDevice) runs the shrunk release build, with the recordings the desktop tests use.
    testBuildType = "release"
    sourceSets["androidTest"].assets.srcDir("../../desktop/tests/data")

    // One APK for all ABIs is fine: the only native code is JNA's (0.1 MB for each).
    packaging {
        resources.excludes += setOf("META-INF/*.kotlin_module", "META-INF/versions/**", "DebugProbesKt.bin", "kotlin/**")
    }

    // JNA also brings processors no Android 8 phone has.
    packaging.jniLibs.excludes += setOf("lib/armeabi/**", "lib/mips/**", "lib/mips64/**")

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true; buildConfig = true }
    lint { abortOnError = false }
    testOptions { unitTests {
        isIncludeAndroidResources = true
        all { it.forkEvery = 1 }  // see Screen.kt
    } }
}

dependencies {
    implementation(project(":agent"))
    // Lets the app call the wake word library, which is not in the APK: you can download it in Settings (WakeFiles.kt).
    implementation("net.java.dev.jna:jna:5.18.1@aar")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.savedstate:savedstate-ktx:1.2.1")
    implementation("androidx.security:security-crypto:1.1.0-alpha06")
    // Opens the real app on a pretend Android in the JVM: no emulator needed. Not part of the APK.
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
}
