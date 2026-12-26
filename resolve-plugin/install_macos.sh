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
# The plugin reads these if they are exported in the environment.
# Resolve launched from Finder does not load shell profiles, so either:
#   1) run the CineMotion backend and set CINEMOTION_API_URL, or
#   2) launch Resolve from Terminal after exporting the keys below.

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
echo "  1. Start the CineMotion backend, or export KLING_API_KEY"
echo "  2. Open DaVinci Resolve Studio"
echo "  3. Workspace > Scripts > CineMotion"
echo
echo "If Resolve was launched from Finder, start it from Terminal so env vars are visible:"
echo "  set -a; source ~/.cinemotion.env; set +a"
echo "  open -a \"DaVinci Resolve\""
