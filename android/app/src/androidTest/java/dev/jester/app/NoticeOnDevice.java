package dev.jester.app;

import android.app.Instrumentation;
import android.app.NotificationManager;
import android.os.ParcelFileDescriptor;
import android.os.SystemClock;
import android.service.notification.StatusBarNotification;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;

/**
 * On a real Android: another app's notification and arriving at a place each bring up the reminder that waits for them. The
 * notification comes from the shell, the places from a pretend GPS. Run by android-emulator.yml with `-e what notice`.
 */
final class NoticeOnDevice {
    private static final String APP = "dev.jester.app";
    private final Instrumentation i;
    private final StringBuilder out;

    NoticeOnDevice(Instrumentation i, StringBuilder out) { this.i = i; this.out = out; }

    private String sh(String command) throws Exception {
        ParcelFileDescriptor fd = i.getUiAutomation().executeShellCommand(command);
        try (InputStream in = new ParcelFileDescriptor.AutoCloseInputStream(fd)) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] b = new byte[4096];
            for (int n; (n = in.read(b)) > 0; ) all.write(b, 0, n);
            String said = all.toString("UTF-8").trim();
            if (!said.isEmpty()) out.append("  ").append(command).append(": ").append(said).append('\n');
            return said;
        }
    }

    private void remind(String text, Map<String, Object> when) {
        i.runOnMainSync(() -> {
            Object said = Scheduled.INSTANCE.getSchedules().add(text, when, "remind");
            Scheduled.INSTANCE.arm();
            out.append(said).append(" problem: ").append(Noticing.INSTANCE.problem()).append('\n');
        });
    }

    private boolean shown(String text) {
        for (StatusBarNotification n : i.getTargetContext().getSystemService(NotificationManager.class).getActiveNotifications())
            if (text.contentEquals(String.valueOf(n.getNotification().extras.getCharSequence("android.text")))) return true;
        return false;
    }

    private boolean await(String text, String again) throws Exception {
        long start = SystemClock.elapsedRealtime();
        while (SystemClock.elapsedRealtime() - start < 90_000) {
            if (again != null) sh(again);
            SystemClock.sleep(2000);
            if (shown(text)) {
                out.append(text).append(": shown after ").append(SystemClock.elapsedRealtime() - start).append(" ms\n");
                return true;
            }
        }
        out.append(text).append(": never shown\n");
        return false;
    }

    private static String at(double lat) { return "cmd location providers set-test-provider-location fused --location " + lat + ",77.2 --accuracy 5"; }

    boolean run() throws Exception {
        for (String p : new String[]{"POST_NOTIFICATIONS", "ACCESS_COARSE_LOCATION", "ACCESS_FINE_LOCATION", "ACCESS_BACKGROUND_LOCATION"})
            sh("pm grant " + APP + " android.permission." + p);
        sh("cmd notification allow_listener " + APP + "/" + APP + ".NoticeService");
        sh("cmd location set-location-enabled true");
        sh("settings put global location_background_throttle_interval_ms 0");
        sh("appops set com.android.shell android:mock_location allow");

        Map<String, Object> notice = new HashMap<>();
        notice.put("type", "notice"); notice.put("app", "Shell"); notice.put("package", "com.android.shell");
        notice.put("words", "delivered"); notice.put("each", false);
        remind("fetch the parcel", notice);
        SystemClock.sleep(3000);
        sh("cmd notification post -t Order one On-its-way");
        SystemClock.sleep(4000);
        boolean early = shown("fetch the parcel");
        out.append("another text left it alone: ").append(!early).append('\n');
        sh("cmd notification post -t Order two Delivered");
        boolean told = await("fetch the parcel", null);

        i.runOnMainSync(() -> out.append("place: ").append(Noticing.INSTANCE.getPlaces().save("home", 28.6, 77.2)).append('\n'));
        sh("cmd location providers add-test-provider fused");
        sh("cmd location providers set-test-provider-enabled fused true");
        Map<String, Object> leave = new HashMap<>();
        leave.put("type", "place"); leave.put("place", "home"); leave.put("on", "leave"); leave.put("each", false);
        Map<String, Object> arrive = new HashMap<>(leave);
        arrive.put("on", "arrive");
        remind("lock the door", leave);
        remind("call Mum", arrive);
        for (int n = 0; n < 5; n++) { sh(at(28.6)); SystemClock.sleep(1000); }
        boolean still = shown("lock the door") || shown("call Mum");
        out.append("staying there left it alone: ").append(!still).append('\n');
        boolean left = await("lock the door", at(28.7));
        boolean came = await("call Mum", at(28.6));
        sh("cmd location providers remove-test-provider fused");
        return told && !early && !still && left && came;
    }
}
