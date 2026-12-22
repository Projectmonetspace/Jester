// The agent core in plain Kotlin: same contract as jester_core (Python), checked against /spec/fixtures.
plugins {
    `java-library`
    kotlin("jvm")
}

// Bytecode for Java 17 (Android's desugared level) from whatever JDK runs Gradle (17 or newer).
kotlin {
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) }
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

// /spec is the single source of truth: copy it into the jar as resources under jester-spec/.
val specDir = rootDir.resolve("../spec")
val syncSpec by tasks.registering(Sync::class) {
    from(specDir) { exclude("fixtures/**") }
    into(layout.buildDirectory.dir("generated/spec/jester-spec"))
}
val syncFixtures by tasks.registering(Sync::class) {
    from(specDir.resolve("fixtures"))
    into(layout.buildDirectory.dir("generated/fixtures/jester-spec/fixtures"))
}
sourceSets {
    main { resources.srcDir(layout.buildDirectory.dir("generated/spec")) }
    test { resources.srcDir(layout.buildDirectory.dir("generated/fixtures")) }
}
tasks.processResources { dependsOn(syncSpec) }
tasks.processTestResources { dependsOn(syncFixtures) }

dependencies {
    api("com.squareup.okhttp3:okhttp:4.12.0") // in the public API (Router, providers)
    // Calls the optional wake word library (Vosk.kt). The app brings JNA's Android build, with its phone libraries.
    compileOnly("net.java.dev.jna:jna:5.18.1")
    testImplementation("net.java.dev.jna:jna:5.18.1")
    testImplementation(kotlin("test"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

tasks.test {
    useJUnitPlatform()
    testLogging { events("failed"); exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL }
}
