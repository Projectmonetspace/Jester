package dev.jester.app;

import android.app.Instrumentation;
import android.net.ConnectivityManager;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import dev.jester.agent.PhoneEngine;
import dev.jester.agent.PhoneModels;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import org.json.JSONObject;

/**
 * On a real Android: the release build downloads both models for the phone and Google's engine, switches the internet off, gets an
 * answer and a step from them, and deletes everything. Run by android-emulator.yml with `-e what model`.
 */
final class ModelOnDevice {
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
        JSONObject spec;                              // what the app itself asks, from the installed app
        try (InputStream in = i.getTargetContext().getClassLoader().getResourceAsStream("jester-spec/phone_models.json")) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] b = new byte[4096];
            for (int n; (n = in.read(b)) > 0; ) all.write(b, 0, n);
            spec = new JSONObject(all.toString("UTF-8"));
        }
        String sort = spec.getJSONObject("prompts").getString("sort"), answer = spec.getJSONObject("prompts").getString("answer");
        String form = spec.getJSONObject("schemas").getJSONObject("sort").toString();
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
            ok &= ask(e, answer, "What is the capital of France?", null).contains("Paris");
            ok &= new JSONObject(ask(e, sort, "What is the capital of France?", form)).getString("kind").equals("question");
            ok &= new JSONObject(ask(e, sort, "Turn on dark theme", form)).getString("kind").equals("phone");
            memory();
            e.close();
            ok &= files.delete(id);
        }
        ok &= !new File(i.getTargetContext().getNoBackupFilesDir(), "models").exists();
        internet(true);
        return ok;
    }
}
