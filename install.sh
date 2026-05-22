#!/usr/bin/env bash
# Per-user installer. No sudo — install swayidle yourself first:
#     sudo apt install swayidle
#
# After this completes, log out + back in (or run cosmic-screensaver-daemon by hand)
# to start the idle watcher.

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "project dir: $PROJECT_DIR"

if ! command -v swayidle >/dev/null 2>&1; then
    echo "swayidle not installed. Run this first, then re-run install.sh:" >&2
    echo "    sudo apt install swayidle" >&2
    exit 1
fi

if [[ ! -x "$PROJECT_DIR/.venv/bin/cosmic-screensaver" ]]; then
    echo "venv not built yet — running uv sync"
    ( cd "$PROJECT_DIR" && uv sync )
fi

chmod +x "$PROJECT_DIR/cosmic-screensaver-daemon"

echo "==> linking entry points into ~/.local/bin"
mkdir -p "$HOME/.local/bin"
ln -sfn "$PROJECT_DIR/.venv/bin/cosmic-screensaver" "$HOME/.local/bin/cosmic-screensaver"
ln -sfn "$PROJECT_DIR/cosmic-screensaver-daemon"   "$HOME/.local/bin/cosmic-screensaver-daemon"

echo "==> writing XDG autostart entry"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/cosmic-screensaver.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=COSMIC Screensaver (Dark Transit)
Comment=GLSL screensaver triggered by swayidle after 5 min idle
Exec=$PROJECT_DIR/cosmic-screensaver-daemon
X-GNOME-Autostart-enabled=true
NoDisplay=false
DESKTOP

echo
echo "Installed."
echo "Test the renderer once:        cosmic-screensaver        (any input dismisses)"
echo "Start the watcher right now:   cosmic-screensaver-daemon &"
echo "Change timeout:                edit COSMIC_SCREENSAVER_TIMEOUT_SECONDS in cosmic-screensaver-daemon, or set the env in the .desktop's Exec="
