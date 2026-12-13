#!/usr/bin/env bash
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOME_DIR="${HOME}"
BIN="${HOME_DIR}/.local/bin"
CONFIG_DIR="${HOME_DIR}/.config/waycast"
UNIT_DIR="${HOME_DIR}/.config/systemd/user"
DBUS_DIR="${HOME_DIR}/.local/share/dbus-1/services"
STATE="${HOME_DIR}/.local/state/waycast"
KRUNNER_DIRS=("${HOME_DIR}/.local/share/krunner/dbusplugins" "${HOME_DIR}/.local/share/krunner/runners")
PYTHON="$(command -v python3)"

mkdir -p "$BIN" "$CONFIG_DIR" "$UNIT_DIR" "$DBUS_DIR" "$STATE"
for dir in "${KRUNNER_DIRS[@]}"; do
  mkdir -p "$dir"
done

cat > "$BIN/waycast-runner" <<EOF
#!/usr/bin/env sh
exec env PYTHONPATH="${REPO}\${PYTHONPATH:+:\$PYTHONPATH}" "${PYTHON}" -m waycast.runner "\$@"
EOF
chmod +x "$BIN/waycast-runner"

cat > "$BIN/waycast-event" <<EOF
#!/usr/bin/env sh
exec env PYTHONPATH="${REPO}\${PYTHONPATH:+:\$PYTHONPATH}" "${PYTHON}" -m waycast.event_cli "\$@"
EOF
chmod +x "$BIN/waycast-event"

for dir in "${KRUNNER_DIRS[@]}"; do
  install -m 644 "$REPO/packaging/waycast-runner.desktop" "$dir/waycast-runner.desktop"
done

sed "s|@RUNNER@|$BIN/waycast-runner|g" \
  "$REPO/packaging/org.kde.waycast.runner.service.in" \
  > "$DBUS_DIR/org.kde.waycast.runner.service"

if [ ! -f "$CONFIG_DIR/events.toml" ]; then
  cp "$REPO/packaging/events.example.toml" "$CONFIG_DIR/events.toml"
  echo "wrote $CONFIG_DIR/events.toml"
fi

if [ ! -f "$CONFIG_DIR/config.toml" ]; then
  cp "$REPO/packaging/config.example.toml" "$CONFIG_DIR/config.toml"
  echo "wrote $CONFIG_DIR/config.toml"
fi

sed "s|@BIN@|$BIN|g" \
  "$REPO/packaging/waycast-watch.service.in" \
  > "$UNIT_DIR/waycast-watch.service"

systemctl --user daemon-reload >/dev/null 2>&1 || true

busctl --user call org.freedesktop.DBus /org/freedesktop/DBus \
  org.freedesktop.DBus ReloadConfig >/dev/null 2>&1 || true

if [ "${1:-}" != "--no-restart" ]; then
  kquitapp6 krunner >/dev/null 2>&1 || true
  sleep 1
  setsid krunner >/dev/null 2>&1 &
fi

echo "installed waycast runner  -> $BIN/waycast-runner"
echo "installed waycast-event   -> $BIN/waycast-event"
echo "trigger in KRunner: 'wc <task>'  (Alt+Space)"
echo "verify: busctl --user call org.kde.waycast.runner /waycast org.kde.krunner1 Match s 'wc /status'"
echo "events: edit $CONFIG_DIR/events.toml, then:"
echo "  waycast-event send --kind build --status failed --directory \$PWD --message 'build failed'"
echo "  systemctl --user enable --now waycast-watch.service   # mic/device watcher"
echo "harness: edit $CONFIG_DIR/config.toml ([harness] adapter = opencode | commandcode)"
