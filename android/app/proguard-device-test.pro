# Only for WakeOnDevice (-PdeviceTest): the names it calls. Everything else is shrunk as in the release.
-keep class dev.jester.app.JesterApp { dev.jester.agent.WakeFiles getWakeFiles(); }
-keep class dev.jester.agent.WakeFiles { public *; }
-keep interface dev.jester.agent.Ears { *; }
-keep class dev.jester.agent.LocalEars$Heard { public *; }
-keep interface kotlin.jvm.functions.Function1 { *; }
-keep class kotlin.Unit { *; }
