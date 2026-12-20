// Jester for Android.
//   :agent  pure Kotlin (JVM): the agent loop, parsing, safety, providers. Tested on any JDK, no Android SDK.
//   :app    the Android app (AccessibilityService, overlay HUD). Needs the Android SDK (ANDROID_HOME or local.properties).
pluginManagement {
    repositories {
        google {
            content { includeGroupByRegex("com\\.android.*|androidx.*|com\\.google\\.android.*") }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositories {
        google {
            content { includeGroupByRegex("com\\.android.*|androidx.*|com\\.google\\.android.*") }
        }
        mavenCentral()
    }
}
rootProject.name = "jester-android"
include(":agent")

val sdk = System.getenv("ANDROID_HOME") ?: System.getenv("ANDROID_SDK_ROOT")
    ?: file("local.properties").takeIf { it.exists() }?.readLines()
        ?.firstOrNull { it.startsWith("sdk.dir=") }?.substringAfter("=")
if (sdk != null && file(sdk).exists()) {
    include(":app")
} else {
    logger.lifecycle("Android SDK not found: building :agent only (set ANDROID_HOME to build the app)")
}
