#!/bin/bash
# Builds SergeoCleanFiles.app and stores it as release/mac/<version>/SergeoCleanFiles-<version>-mac.zip
# Version comes from cleandata/__init__.py. Usage: tools/build_mac.sh
set -euo pipefail
cd "$(dirname "$0")/.."
# PyInstaller breaks the Qt plugins of the venv it runs in, so it gets its own venv
.venv-build/bin/pip install -q -r requirements.txt pyinstaller 2>/dev/null || true
if [ ! -x .venv-build/bin/pyinstaller ]; then
  python3 -m venv .venv-build
  .venv-build/bin/pip install -q -r requirements.txt pyinstaller
fi
.venv-build/bin/pip install -q -r requirements.txt pyinstaller
VER=$(.venv-build/bin/python -c "from cleandata import __version__; print(__version__)")
DEST="release/mac/$VER"
[ -e "$DEST" ] && { echo "Version $VER already exists in $DEST - bump __version__ first"; exit 1; }
# Build outside Desktop: iCloud adds Finder xattrs there, which break codesign
TMP=$(mktemp -d)
PROJ=$PWD
.venv-build/bin/pyinstaller --noconfirm --clean --distpath "$TMP/dist" --workpath "$TMP/work" --specpath "$TMP" --windowed --name SergeoCleanFiles --icon "$PROJ/assets/icon.icns" \
  --add-data "$PROJ/assets:assets" --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick \
  --exclude-module PySide6.QtNetwork --osx-bundle-identifier com.sergeo.cleanfiles "$PROJ/launcher.py" > build.log 2>&1
xattr -cr "$TMP/dist/SergeoCleanFiles.app"
codesign --force --deep --sign - "$TMP/dist/SergeoCleanFiles.app"
mkdir -p "$DEST"
ditto -c -k --keepParent "$TMP/dist/SergeoCleanFiles.app" "$DEST/SergeoCleanFiles-$VER-mac.zip"
rm -rf "$TMP"
echo "Saved: $DEST/SergeoCleanFiles-$VER-mac.zip"
