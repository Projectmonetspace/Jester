mkdir -p ashots
adb shell 'echo "chrome --no-first-run --disable-fre --no-default-browser-check" > /data/local/tmp/chrome-command-line'; adb shell am set-debug-app --persistent com.android.chrome
adb shell pm grant com.google.android.youtube android.permission.POST_NOTIFICATIONS; adb shell pm grant com.android.chrome android.permission.POST_NOTIFICATIONS
go(){ n=$1; shift; adb shell "$*" 2>&1 | tail -4; for i in 1 2 3; do sleep 3; adb exec-out screencap -p > ashots/$n-$i.png; done; adb shell dumpsys window | grep -E mCurrentFocus | head -1; adb shell uiautomator dump /sdcard/u.xml >/dev/null 2>&1; adb shell cat /sdcard/u.xml | grep -oE 'text="[^"]{2,60}"' | head -12 | tr '\n' ' '; echo; }
go chrome-first "am start -W -n com.android.chrome/com.google.android.apps.chrome.Main"
go chrome-search "am start -W -a android.intent.action.SEARCH -n com.android.chrome/com.google.android.apps.chrome.IntentDispatcher --es query 'transformer in llm'"
go chrome-search2 "am start -W -a android.intent.action.SEARCH -n com.android.chrome/com.google.android.apps.chrome.IntentDispatcher --es query 'black holes'"
go youtube "am start -W -a android.intent.action.SEARCH -p com.google.android.youtube --es query 'lofi music'"
go play "am start -W -a android.intent.action.VIEW -d 'market://search?q=Minecraft\&c=apps' -p com.android.vending"
