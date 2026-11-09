#!/bin/bash
# Builds KaiMeetingRoom (release) and makes ~/Applications/KaiMeetingRoom.app. No sudo.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$HOME/Applications/KaiMeetingRoom.app"
ID="com.suprasidh.kaimeetingroom"

swift build -c release --package-path "$DIR"
BIN="$(swift build -c release --package-path "$DIR" --show-bin-path)/KaiMeetingRoom"

codesign --force --sign - --identifier "$ID" "$BIN"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS"
cp "$BIN" "$APP/Contents/MacOS/KaiMeetingRoom"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleExecutable</key><string>KaiMeetingRoom</string>
<key>CFBundleIdentifier</key><string>$ID</string>
<key>CFBundleName</key><string>KaiMeetingRoom</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>CFBundleURLTypes</key><array><dict>
<key>CFBundleURLName</key><string>$ID.link</string>
<key>CFBundleURLSchemes</key><array><string>kairoom</string></array>
</dict></array>
</dict></plist>
PLIST
xattr -cr "$APP" || true
codesign --force --deep --sign - "$APP"
codesign --verify --verbose "$APP"
echo "Built $APP"
