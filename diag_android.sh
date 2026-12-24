mkdir -p ashots
adb shell 'echo "chrome --no-first-run --disable-fre --no-default-browser-check" > /data/local/tmp/chrome-command-line'; adb shell am set-debug-app --persistent com.android.chrome
adb shell pm grant com.google.android.youtube android.permission.POST_NOTIFICATIONS; adb shell pm grant com.android.chrome android.permission.POST_NOTIFICATIONS
go(){ n=$1; shift; adb shell "$*" 2>&1 | tail -4; for i in 1 2 3; do sleep 3; adb exec-out screencap -p > ashots/$n-$i.png; done; adb shell dumpsys window | grep -E mCurrentFocus | head -1; adb shell uiautomator dump /sdcard/u.xml >/dev/null 2>&1; adb shell cat /sdcard/u.xml | grep -oE 'text="[^"]{2,60}"' | head -12 | tr '\n' ' '; echo; }
go chrome-first "am start -W -n com.android.chrome/com.google.android.apps.chrome.Main"
go chrome-view "am start -W -a android.intent.action.VIEW -d 'https://www.google.com/search?q=transformer%20in%20llm' -p com.android.chrome"
go play "am start -W -a android.intent.action.VIEW -d 'market://search?q=Minecraft\\&c=apps' -p com.android.vending"
adb shell dumpsys activity activities | grep -E "ResumedActivity|vending" | head -5
adb shell am start -W -n com.android.vending/com.google.android.finsky.activities.MainActivity; sleep 5; adb exec-out screencap -p > ashots/play-plain.png; adb shell dumpsys window | grep mCurrentFocus
