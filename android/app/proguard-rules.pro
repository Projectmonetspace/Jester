# OkHttp ships its own rules; these silence optional platform classes it probes for.
-dontwarn org.bouncycastle.**
-dontwarn org.conscrypt.**
-dontwarn org.openjsse.**
# security-crypto pulls in Tink, which references optional annotations.
-dontwarn com.google.errorprone.annotations.**
-dontwarn javax.annotation.**
# The spec files are read as resources by path: keep them (they are not classes, but be explicit).
-keepdirectories jester-spec/**
# JNA calls these by name and by reflection (the optional wake word library, Vosk.kt).
-keep class com.sun.jna.** { *; }
-keep interface dev.jester.agent.Vosk$Lib { *; }
-dontwarn java.awt.**
# The optional model on the phone (PhoneModels.kt): Google's library finds these by name and by their exact signatures.
-keep class com.google.ai.edge.litertlm.** { *; }
-keep interface com.google.ai.edge.litertlm.** { *; }
