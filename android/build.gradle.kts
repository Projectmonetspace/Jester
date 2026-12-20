// The Android Gradle plugin is declared in app/build.gradle.kts only, so :agent builds without Google's Maven.
plugins {
    kotlin("jvm") version "2.1.0" apply false
    kotlin("plugin.compose") version "2.1.0" apply false
}
