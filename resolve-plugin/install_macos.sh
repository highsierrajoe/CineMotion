#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
DEST="${HOME}/Library/Application Support/Blackmagic Design/DaVinci Resolve/Fusion/Scripts/Utility"
ENV_FILE="${HOME}/.cinemotion.env"

mkdir -p "$DEST"
cp "$ROOT/CineMotion.py" "$DEST/CineMotion.py"
rm -rf "$DEST/cinemotion"
cp -R "$ROOT/cinemotion" "$DEST/cinemotion"

if [ ! -f "$ENV_FILE" ]; then
  cat > "$ENV_FILE" <<'EOF'
# CineMotion Resolve plugin
# The plugin loads this file at startup, so Resolve can be opened from the Dock.
# Existing process environment variables are left unchanged.

CINEMOTION_API_URL=http://localhost:3001
KLING_API_KEY=
KLING_ACCESS_KEY=
KLING_SECRET_KEY=
KLING_BASE_URL=https://api-singapore.klingai.com
KLING_MODEL=kling-4.0
KLING_IMAGE_MODEL=kling-4.0
# off keeps Flagship Trial jobs on kling-4.0 / 4.5-preview / 4.0-flash.
# Set auto or on only if you have a Kling Advanced pack for kling-v3.
KLING_CAMERA_CONTROL=off
KLING_CAMERA_CONTROL_MODEL=kling-v3
EOF
  echo "Wrote $ENV_FILE"
fi

echo "Installed CineMotion to:"
echo "  $DEST/CineMotion.py"
echo
echo "Next:"
echo "  1. Start the CineMotion backend, or set KLING_API_KEY in ~/.cinemotion.env"
echo "  2. Open DaVinci Resolve Studio from the Dock or Finder"
echo "  3. Workspace > Scripts > CineMotion"
