package dev.jester.app;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import dev.jester.agent.Ears;
import dev.jester.agent.WakeFiles;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.Arrays;

/**
 * On a real Android: the release build of the app downloads the detector, loads libvosk.so and hears recordings of "Jester", "stop"
 * and other talk. (Everything else is tested on a simulated phone, where that library can't run.) Run by android-emulator.yml.
 * Plain Java without a test library, because the app it runs in has been shrunk and lacks what such a library expects.
 */
public class WakeOnDevice extends Instrumentation {
    private String what = "wake";

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        if (arguments != null) what = arguments.getString("what", what);
        start();
    }

    @Override public void onStart() {
        StringBuilder out = new StringBuilder("\nAndroid " + Build.VERSION.RELEASE + ", " + Build.SUPPORTED_ABIS[0] + "\n");
        boolean ok = false;
        try {
            ok = what.equals("notice") ? new NoticeOnDevice(this, out).run() : what.equals("model") ? new ModelOnDevice(this, out).run() : wake(out);
        } catch (Throwable e) {
            out.append(e).append('\n').append(android.util.Log.getStackTraceString(e));
        }
        Bundle result = new Bundle();
        result.putString(REPORT_KEY_STREAMRESULT, out + (ok ? "PASS" : "FAIL") + "\n");
        finish(ok ? Activity.RESULT_OK : Activity.RESULT_CANCELED, result);
    }

    private boolean wake(StringBuilder out) throws Exception {
        boolean ok = false;
        WakeFiles files = ((JesterApp) getTargetContext().getApplicationContext()).getWakeFiles();
        for (boolean hindi : new boolean[]{false, true}) {
            for (int tries = 0; ; tries++) {
                try { files.fetch(hindi, progress -> kotlin.Unit.INSTANCE); break; }
                catch (Exception e) {                 // a phone that has just started has no internet yet
                    if (tries == 11) throw e;
                    SystemClock.sleep(10_000);
                }
            }
            out.append(hindi ? "Hindi files" : "detector").append(" downloaded: ").append(files.here(hindi)).append('\n');
            Ears ears = files.open("jester", hindi);
            String heard = "";
            for (String name : new String[]{"wake", "stop", "talk"}) {
                byte[] pcm = wav(name + ".wav");
                long t = SystemClock.elapsedRealtime();
                String kind = ears.hear(pcm).getKind();
                heard += (heard.isEmpty() ? "" : ", ") + (kind.isEmpty() ? "nothing" : kind);
                out.append(name).append(".wav (").append(pcm.length / 32).append(" ms of sound): \"").append(kind).append("\" in ")
                    .append(SystemClock.elapsedRealtime() - t).append(" ms\n");
            }
            ears.close();
            ok = heard.equals("wake, stop, nothing") && (!hindi || ok);
        }
        return ok;
    }

    /** The sound of a 16 kHz mono recording, without its 44 byte header. */
    private byte[] wav(String name) throws Exception {
        try (InputStream in = getContext().getAssets().open(name)) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] b = new byte[8192];
            for (int n; (n = in.read(b)) > 0; ) all.write(b, 0, n);
            return Arrays.copyOfRange(all.toByteArray(), 44, all.size());
        }
    }
}
