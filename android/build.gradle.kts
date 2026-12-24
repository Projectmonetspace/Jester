// The Android Gradle plugin goes on the root classpath (next to the Kotlin plugin, which needs to see it) only
// when an Android SDK is present, so :agent alone builds without Google's Maven.
buildscript {
    val sdk = System.getenv("ANDROID_HOME") ?: System.getenv("ANDROID_SDK_ROOT")
        ?: file("local.properties").takeIf { it.exists() }?.readLines()
            ?.firstOrNull { it.startsWith("sdk.dir=") }?.substringAfter("=")
    repositories {
        google { content { includeGroupByRegex("com\\.android.*|androidx.*|com\\.google\\.android.*|com\\.google\\.testing.*") } }
        mavenCentral()
    }
    dependencies {
        if (sdk != null && file(sdk).exists()) classpath("com.android.tools.build:gradle:8.7.3")
    }
}

plugins {
    kotlin("jvm") version "2.1.0" apply false
    kotlin("android") version "2.5.0" apply false
    kotlin("plugin.compose") version "2.1.0" apply false
}
