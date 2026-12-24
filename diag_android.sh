mkdir -p ashots
for p in com.android.chrome com.google.android.youtube com.android.vending com.google.android.apps.maps com.spotify.music; do
 echo "== $p $(adb shell dumpsys package $p | grep versionName | head -1)"
 for a in android.intent.action.WEB_SEARCH android.intent.action.SEARCH android.media.action.MEDIA_PLAY_FROM_SEARCH; do echo "$a: $(adb shell cmd package resolve-activity --brief -a $a $p 2>&1 | tail -1) / $(adb shell cmd package query-activities --brief -a $a 2>&1 | grep $p | tr '\n' ' ')"; done
 echo "market: $(adb shell cmd package resolve-activity --brief -a android.intent.action.VIEW -d 'market://search?q=x' $p 2>&1 | tail -1)"
done
adb shell pm set-app-links --package com.android.chrome 0 all >/dev/null 2>&1
adb shell 'echo "chrome --no-first-run --disable-fre --no-default-browser-check" > /data/local/tmp/chrome-command-line'; adb shell am set-debug-app --persistent com.android.chrome
go(){ n=$1; shift; adb shell "$*" 2>&1 | tail -2; for i in 1 2 3; do sleep 3; adb exec-out screencap -p > ashots/$n-$i.png; done; adb shell dumpsys window | grep -E mCurrentFocus | head -1; adb shell uiautomator dump /sdcard/u.xml >/dev/null 2>&1; adb shell cat /sdcard/u.xml | grep -oE 'text="[^"]{2,60}"' | head -12 | tr '\n' ' '; echo; }
go chrome-websearch "am start -W -a android.intent.action.WEB_SEARCH -p com.android.chrome --es query 'transformer in llm'"
go chrome-search "am start -W -a android.intent.action.SEARCH -p com.android.chrome --es query 'black holes'"
go youtube "am start -W -a android.intent.action.SEARCH -p com.google.android.youtube --es query 'lofi music'"
go play "am start -W -a android.intent.action.VIEW -d 'market://search?q=Minecraft&c=apps' -p com.android.vending"
