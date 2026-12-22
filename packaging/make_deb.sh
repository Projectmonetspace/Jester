#!/bin/sh
# dist/Jester (from PyInstaller) as a .deb for Debian, Ubuntu and Mint: packaging/make_deb.sh VERSION [OUTDIR]
set -eu
VERSION="$1"; OUT="${2:-out}"
HERE=$(cd "$(dirname "$0")/.." && pwd)
ROOT=$(mktemp -d); trap 'rm -rf "$ROOT"' EXIT
chmod 755 "$ROOT"
mkdir -p "$ROOT/DEBIAN" "$ROOT/opt" "$ROOT/usr/bin" "$ROOT/usr/share/applications" \
  "$ROOT/usr/share/icons/hicolor/512x512/apps" "$ROOT/usr/share/doc/jester"
cp -a "$HERE/dist/Jester" "$ROOT/opt/jester"
ln -s /opt/jester/jester-cli "$ROOT/usr/bin/jester"
cp "$HERE/build/icons/jester-512.png" "$ROOT/usr/share/icons/hicolor/512x512/apps/jester.png"
cat "$HERE/LICENSE" "$HERE/NOTICE.md" > "$ROOT/usr/share/doc/jester/copyright"
cat > "$ROOT/usr/share/applications/jester.desktop" <<D
[Desktop Entry]
Type=Application
Name=Jester
Comment=Does things on your screen, with the AI model you choose
Exec=/opt/jester/Jester
Icon=jester
Terminal=false
Categories=Utility;
StartupNotify=false
D
cat > "$ROOT/DEBIAN/control" <<D
Package: jester
Version: $(echo "$VERSION" | tr - '~')
Architecture: amd64
Maintainer: Jester contributors <noreply@github.com>
Installed-Size: $(du -sk "$ROOT/opt" | cut -f1)
Depends: libc6 (>= 2.35), libegl1, libgl1, libxkbcommon0, libxkbcommon-x11-0, libfontconfig1, libdbus-1-3, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-shape0
Recommends: libportaudio2, gir1.2-atspi-2.0, at-spi2-core
Section: utils
Priority: optional
Homepage: https://github.com/Projectmonetspace/Jester
Description: Sees your screen and does what you ask, with the AI model you choose
 Type or say a task; Jester clicks, types and scrolls until it is done. It asks
 before it sends, buys or deletes anything, and never types passwords.
D
mkdir -p "$OUT"
dpkg-deb --root-owner-group -Zxz --build "$ROOT" "$OUT/jester_${VERSION}_amd64.deb"
