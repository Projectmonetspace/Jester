# OkHttp ships its own rules; these silence optional platform classes it probes for.
-dontwarn org.bouncycastle.**
-dontwarn org.conscrypt.**
-dontwarn org.openjsse.**
# security-crypto pulls in Tink, which references optional annotations.
-dontwarn com.google.errorprone.annotations.**
-dontwarn javax.annotation.**
# The spec files are read as resources by path: keep them (they are not classes, but be explicit).
-keepdirectories jester-spec/**
