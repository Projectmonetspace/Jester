package dev.jester.app;

import android.app.Instrumentation;
import android.net.ConnectivityManager;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import dev.jester.agent.PhoneEngine;
import dev.jester.agent.PhoneModels;
import java.io.File;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;

/**
 * On a real Android: the release build downloads both models for the phone and Google's engine, switches the internet off, gets an
 * answer and a step from them, and deletes everything. Run by android-emulator.yml with `-e what model`.
 */
final class ModelOnDevice {
    private static final String KIND = "{\"type\":\"object\",\"properties\":{\"kind\":{\"enum\":[\"question\",\"phone\"]}},\"required\":[\"kind\"],\"additionalProperties\":false}";
    private final Instrumentation i;
    private final StringBuilder out;

    ModelOnDevice(Instrumentation i, StringBuilder out) { this.i = i; this.out = out; }

    private void sh(String command) throws Exception {
        ParcelFileDescriptor fd = i.getUiAutomation().executeShellCommand(command);
        try (InputStream in = new ParcelFileDescriptor.AutoCloseInputStream(fd)) { while (in.read() >= 0) { } }
    }

    private boolean online() { return i.getTargetContext().getSystemService(ConnectivityManager.class).getActiveNetwork() != null; }

    private void internet(boolean on) throws Exception {
        sh("svc wifi " + (on ? "enable" : "disable"));
        sh("svc data " + (on ? "enable" : "disable"));
        for (int t = 0; t < 60 && online() != on; t++) SystemClock.sleep(1000);
        out.append("internet: ").append(online()).append('\n');
    }

    private void memory() throws Exception {
        for (String l : new String(Files.readAllBytes(new File("/proc/self/status").toPath()), StandardCharsets.UTF_8).split("\n"))
            if (l.startsWith("VmHWM") || l.startsWith("VmRSS")) out.append("  ").append(l.replaceAll("\\s+", " ")).append('\n');
    }

    private String ask(PhoneEngine e, String system, String user, String form) {
        long t = SystemClock.elapsedRealtime();
        String said = e.reply(system, user, form, 60, () -> false).getText();
        out.append("  ").append(user).append(" -> ").append(said).append(" (").append(SystemClock.elapsedRealtime() - t).append(" ms)\n");
        return said;
    }

    boolean run() throws Exception {
        PhoneModels files = ((JesterApp) i.getTargetContext().getApplicationContext()).getPhoneModels();
        boolean ok = true;
        for (String id : new String[]{"qwen3.5-0.8b", "gemma-4-e2b"}) {
            if (!online()) internet(true);
            for (int tries = 0; ; tries++) {
                long t = SystemClock.elapsedRealtime();
                try { files.fetch(id, () -> false, p -> kotlin.Unit.INSTANCE); out.append(id).append(": downloaded and checked in ").append((SystemClock.elapsedRealtime() - t) / 1000).append(" s\n"); break; }
                catch (Exception e) {                 // a phone that has just started has no internet yet; a busy server: go on from there
                    out.append("  ").append(e.getMessage()).append('\n');
                    if (tries == 11) throw e;
                    SystemClock.sleep(10_000);
                }
            }
            internet(false);
            ok &= !online();
            long t = SystemClock.elapsedRealtime();
            PhoneEngine e = files.open(id);
            out.append("  started in ").append(SystemClock.elapsedRealtime() - t).append(" ms\n");
            ok &= ask(e, "Answer in one short sentence.", "What is the capital of France?", null).contains("Paris");
            ok &= ask(e, "Is this a question you can answer in words, or something to do on the phone? Reply with JSON.", "Turn on dark theme", KIND).startsWith("{\"kind\":");
            memory();
            e.close();
            ok &= files.delete(id);
        }
        ok &= !new File(i.getTargetContext().getNoBackupFilesDir(), "models").exists();
        internet(true);
        return ok;
    }
}
