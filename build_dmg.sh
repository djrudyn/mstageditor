#!/bin/bash
# Build "MS Tag Editor.app" and a drag-to-install DMG on macOS (Intel or Apple Silicon).
# Usage:  ./build_dmg.sh          (uses python3.12 if present, else python3)
# Output: dist/MSTagEditor.dmg
set -euo pipefail
cd "$(dirname "$0")"
APP="MS Tag Editor"
PY="$(command -v python3.12 || command -v python3)"
echo "==> Using $PY ($($PY --version)) on $(uname -m)"
[ -d .build-venv ] || "$PY" -m venv .build-venv
source .build-venv/bin/activate
python -m pip install -q --upgrade pip
python -m pip install -q -r requirements.txt "pyinstaller>=6.6" pillow
echo "==> Running tests (skipped if ffmpeg is missing)"
if command -v ffmpeg >/dev/null; then QT_QPA_PLATFORM=offscreen python -m pytest -q -p no:asyncio; \
else QT_QPA_PLATFORM=offscreen python -m pytest -q -p no:asyncio tests/test_lookup.py tests/test_textcase.py; fi
echo "==> Raising the version number"
python - <<'PY'
import re
s = open("version.py").read()
major, minor = map(int, re.search(r'"(\d+)\.(\d+)"', s).groups())
major, minor = divmod(major * 100 + minor + 1, 100)
open("version.py", "w").write(f'VERSION = "{major:02d}.{minor:02d}"\n')
print(f"    V {major:02d}.{minor:02d}")
PY
echo "==> Building app bundle"
rm -rf build dist
pyinstaller --noconfirm --clean --windowed --name "$APP" \
  --osx-bundle-identifier com.djrudyn.mstageditor \
  --exclude-module tkinter --exclude-module pytest \
  --icon assets/icon.png --add-data "assets:assets" \
  app.py
/usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "dist/$APP.app/Contents/Info.plist" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $(python -c 'from version import VERSION; print(VERSION)')" "dist/$APP.app/Contents/Info.plist" 2>/dev/null || true
echo "==> Ad-hoc code signing"
codesign --force --deep --sign - "dist/$APP.app"
echo "==> Creating DMG"
STAGE="dist/dmg"; mkdir -p "$STAGE"
cp -R "dist/$APP.app" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -volname "$APP" -srcfolder "$STAGE" -ov -format UDZO "dist/MSTagEditor.dmg" >/dev/null
rm -rf "$STAGE"
echo
echo "Done: $(pwd)/dist/MSTagEditor.dmg"
echo "Open it and drag '$APP' onto Applications."
