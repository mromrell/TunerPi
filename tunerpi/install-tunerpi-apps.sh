#!/bin/bash
# Install / update the TunerPi apps on an already-provisioned Pi (run as root).
#
#   sudo ./install-tunerpi-apps.sh            install or update
#   sudo ./install-tunerpi-apps.sh --rollback restore the files saved by the last install
#
# What it changes:
#   * /opt/tunerpi/                      Python apps (home screen, gauges, ECU logger)
#   * tunerpi-ecud.service               always-on MicroSquirt logger (owns /dev/microsquirt)
#   * /usr/local/bin/tunerpi-touch       Miami-style home screen
#   * /usr/local/bin/tunerpi-gauges      compact touch gauges
#   * /usr/local/bin/tunerpi-mode        adds "gauges"; "tunerstudio" now pauses the logger
#                                        while the full TunerStudio GUI owns the serial port
#   * TunerStudio no longer auto-starts on the 3.5" screen (the logger replaces it)
#   * the old logrotate rule for *.msl is removed (it truncated the live log);
#     tunerpi-ecud prunes the oldest logs by free space instead
# Nothing in the ECU or the tune is touched.  Every replaced file is backed up first.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=/opt/tunerpi
USER_NAME=tuner
USER_HOME=/home/${USER_NAME}
BACKUP_ROOT=/opt/tunerpi-backups/apps
MANAGED=(
  /usr/local/bin/tunerpi-touch
  /usr/local/bin/tunerpi-gauges
  /usr/local/bin/tunerpi-mode
  /usr/local/bin/tunerpi-nav
  /etc/systemd/system/tunerpi-ecud.service
  /etc/systemd/system/tunerpi-aa-bt.service
  /etc/systemd/system/tunerpi-touchfilter.service
  /etc/tunerpi/ecud.json
  /etc/logrotate.d/bmw-tunerstudio
  "${USER_HOME}/.config/autostart/bmw-tunerstudio.desktop"
)

[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }

if [ "${1:-}" = "--rollback" ]; then
  LAST="$(ls -1d "${BACKUP_ROOT}"/* 2>/dev/null | tail -n 1)"
  [ -n "${LAST}" ] || { echo "no backup found" >&2; exit 1; }
  systemctl disable --now tunerpi-ecud.service 2>/dev/null || true
  for f in "${MANAGED[@]}"; do
    if [ -e "${LAST}${f}.absent" ]; then rm -f "${f}"
    elif [ -e "${LAST}${f}" ]; then cp -a "${LAST}${f}" "${f}"; fi
  done
  rm -f /etc/sudoers.d/91-tunerpi-ecud
  [ -d "${LAST}/opt/tunerpi" ] && { rm -rf "${APP}"; cp -a "${LAST}/opt/tunerpi" "${APP}"; }
  systemctl daemon-reload
  echo "rolled back to ${LAST}"
  exit 0
fi

STAMP="$(date +%Y%m%d-%H%M%S)"
BK="${BACKUP_ROOT}/${STAMP}"
mkdir -p "${BK}"
for f in "${MANAGED[@]}"; do
  mkdir -p "${BK}$(dirname "${f}")"
  if [ -e "${f}" ]; then cp -a "${f}" "${BK}${f}"; else touch "${BK}${f}.absent"; fi
done
[ -d "${APP}" ] && { mkdir -p "${BK}/opt"; cp -a "${APP}" "${BK}/opt/tunerpi"; }
echo "backup: ${BK}"

# ---------------------------------------------------------------- apps
install -d -m 0755 "${APP}" /etc/tunerpi /var/log/tunerpi
for f in ms_expr.py ms_ini.py ms_link.py msl_log.py storage.py ecud.py dash.py home.py make_art.py aa_bt.py touchfilter.py; do
  install -m 0755 "${SRC}/${f}" "${APP}/${f}"
done
# Painted Miami artwork: source paintings + frames pre-rendered for the 480x320 SPI display.
for f in home-bg.png dash-bg.png; do
  [ -f "${SRC}/${f}" ] && install -m 0644 "${SRC}/${f}" "${APP}/${f}"
done
python3 "${APP}/make_art.py" "${APP}" "${APP}/art" || echo "warning: art build failed; screens fall back to drawn art"
python3 -m py_compile "${APP}"/*.py

cat > /usr/local/bin/tunerpi-touch <<'EOF'
#!/bin/sh
exec /usr/bin/python3 /opt/tunerpi/home.py "$@"
EOF
cat > /usr/local/bin/tunerpi-gauges <<'EOF'
#!/bin/sh
# Only one gauge window at a time; tapping GAUGES again just raises it.
if pgrep -f '/opt/tunerpi/dash.py' >/dev/null; then
  xdotool search --name '^TunerPi Gauges$' windowraise 2>/dev/null || true
  exit 0
fi
exec /usr/bin/python3 /opt/tunerpi/dash.py "$@"
EOF
chmod 0755 /usr/local/bin/tunerpi-touch /usr/local/bin/tunerpi-gauges

[ -f /etc/tunerpi/ecud.json ] || cat > /etc/tunerpi/ecud.json <<'EOF'
{
  "project_dir": "/home/tuner/TunerStudioProjects/1989_BMW_325i_MicroSquirt",
  "port": "/dev/microsquirt",
  "baud": 115200,
  "sample_hz": 15,
  "idle_close_s": 120,
  "log_while_engine_off": true,
  "min_free_mb": 1024,
  "min_free_pct": 10,
  "min_delete": 2,
  "keep_newest": 3
}
EOF

cat > /etc/systemd/system/tunerpi-ecud.service <<'EOF'
[Unit]
Description=TunerPi MicroSquirt logger (auto-log every drive, prune old logs)
After=local-fs.target

[Service]
Type=simple
User=tuner
Group=tuner
SupplementaryGroups=dialout
RuntimeDirectory=tunerpi
RuntimeDirectoryMode=0755
RuntimeDirectoryPreserve=yes
ExecStart=/usr/bin/python3 /opt/tunerpi/ecud.py --config /etc/tunerpi/ecud.json
Restart=always
RestartSec=2
Nice=-2

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/tunerpi-aa-bt.service <<'EOF'
[Unit]
Description=TunerPi Bluetooth pairing agent + wireless Android Auto handshake
After=bluetooth.service
Requires=bluetooth.service

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/tunerpi/aa_bt.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/tunerpi-touchfilter.service <<'EOF'
[Unit]
Description=TunerPi touch tap filter (de-jitter resistive panel)

[Service]
Type=simple
ExecStart=/usr/bin/python3 /opt/tunerpi/touchfilter.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
python3 -c 'import evdev' 2>/dev/null || apt-get install -y python3-evdev >/dev/null 2>&1 || echo "warning: python3-evdev missing; touch filter will not run"

# ---------------------------------------------------------------- mode switcher
cat > /usr/local/bin/tunerpi-mode <<'EOF'
#!/bin/bash
set -euo pipefail
as_tuner() {
  if [ "$(id -u)" -eq 0 ]; then sudo -u tuner env DISPLAY=:1 XAUTHORITY=/home/tuner/.Xauthority "$@"; else env DISPLAY=:1 "$@"; fi
}
# The slim UI maps touches over a rect ~10% shorter than the picture it draws, so taps land low.
# While Android Auto is up, squeeze touch Y by 0.9 to compensate; every other mode uses identity.
aa_touch() {
  if [ "$1" = on ]; then M='1 0 0 0 0.9025 0.0031 0 0 1'; else M='1 0 0 0 1 0 0 0 1'; fi
  # the tap filter creates a second device with the same name; set both
  for id in $(as_tuner env DISPLAY=:1 xinput list --short 2>/dev/null | grep 'ADS7846 Touchscreen' | grep -o 'id=[0-9]*' | cut -d= -f2); do
    as_tuner env DISPLAY=:1 xinput set-prop "$id" 'Coordinate Transformation Matrix' $M >/dev/null 2>&1 || true
  done
}
home_wifi() {
  sudo nmcli connection down TunerPi-AA || true
  sudo nmcli connection up netplan-wlan0-OldEthelsPantaloons-2.4 || true
}
case "${1:-}" in
  gauges)
    aa_touch off
    sudo systemctl stop crankshaft-ui-slim.service || true
    sudo systemctl start tunerpi-ecud.service || true
    as_tuner /usr/local/bin/tunerpi-gauges >/var/log/tunerpi/gauges.log 2>&1 &
    ;;
  tunerstudio)
    aa_touch off
    # Full TunerStudio GUI (tuning in the garage).  It needs the serial port,
    # so the logger pauses and resumes when TunerStudio exits.
    sudo systemctl stop crankshaft-ui-slim.service || true
    pkill -f '[T]unerStudioMS.jar' || true
    sudo systemctl stop tunerpi-ecud.service || true
    ( TUNERPI_DISPLAY=:1 /usr/local/bin/start-bmw-tunerstudio >/var/log/tunerpi/tunerstudio.log 2>&1 || true
      sudo systemctl start tunerpi-ecud.service ) &
    ;;
  android-auto)
    pkill -f '/opt/tunerpi/dash.py' || true
    sudo nmcli connection up TunerPi-AA || true
    sudo systemctl start tunerpi-aa-bt.service || true      # normally already running (always-on pairing agent)
    sudo systemctl start crankshaft-core.service
    for _ in $(seq 1 30); do ss -ltn | grep -q ":8080 " && break; sleep 1; done; sleep 4   # UI shows "lost connection" if core is not up yet
    sudo systemctl start crankshaft-ui-slim-display-setup.service
    sudo systemctl start crankshaft-ui-slim.service
    # Nudge the paired phone: a fresh Bluetooth connection is what makes Android Auto start wireless projection.
    # Skipped when the phone already reconnected by itself (nudging then would break that session).
    ( sleep 12
      if ss -tn state established '( sport = :5277 )' | grep -q ':5277'; then exit 0; fi
      for mac in $(bluetoothctl devices Paired | awk '{print $2}'); do
        bluetoothctl disconnect "$mac" >/dev/null 2>&1; sleep 1
        bluetoothctl connect "$mac" >/dev/null 2>&1
      done ) >/dev/null 2>&1 &
    # No window manager on the SPI X server: place the slim UI at its native 480x288 (800x480 logical),
    # shifted up 6px so its title banner hides under the nav tab; touch Y is corrected by aa_touch.
    ( for _ in $(seq 1 40); do
        w=$(as_tuner xdotool search --name '^Crankshaft Slim UI - AndroidAuto$' 2>/dev/null | head -n 1)
        if [ -n "$w" ]; then
          as_tuner xdotool windowsize "$w" 541 325 windowmove "$w" -29 -4 windowraise "$w"
          aa_touch on
          for n in $(as_tuner xdotool search --name '^tk #2$' 2>/dev/null); do as_tuner xdotool windowraise "$n"; done
          break
        fi
        sleep 1
      done ) >/dev/null 2>&1 &
    ;;
  logs)
    as_tuner xdotool search --name '^TunerPi$' windowraise || true
    as_tuner xdotool key --clearmodifiers F7 || true
    ;;
  split)
    sudo systemctl stop crankshaft-ui-slim.service || true
    as_tuner /usr/local/bin/tunerpi-gauges >/var/log/tunerpi/gauges.log 2>&1 &
    sleep 3
    sudo -u tuner env DISPLAY=:0 XAUTHORITY=/home/tuner/.Xauthority QT_QPA_PLATFORM=xcb /usr/bin/crankshaft-ui-slim &
    sleep 5
    wmctrl -r 'Crankshaft Slim UI - AndroidAuto' -e 0,0,0,640,480 || true
    ;;
  stop-android-auto)
    aa_touch off
    sudo systemctl stop crankshaft-ui-slim.service || true
    sudo systemctl stop crankshaft-core.service || true
    home_wifi
    ;;
  menu)
    aa_touch off
    sudo systemctl stop crankshaft-ui-slim.service || true
    sudo systemctl stop crankshaft-core.service || true
    pkill -f '/opt/tunerpi/dash.py' || true
    if pgrep -f '[T]unerStudioMS.jar' >/dev/null; then
      pkill -f '[T]unerStudioMS.jar' || true          # logger restarts when TunerStudio exits
    fi
    sudo systemctl start tunerpi-ecud.service || true
    home_wifi
    as_tuner xdotool search --name '^TunerPi$' windowraise || true
    as_tuner xdotool key --clearmodifiers ctrl+Escape || true
    for n in $(as_tuner xdotool search --name '^tk #2$' 2>/dev/null); do as_tuner xdotool windowraise "$n"; done
    ;;
  *)
    echo "Usage: tunerpi-mode {gauges|tunerstudio|android-auto|logs|split|stop-android-auto|menu}" >&2
    exit 64
    ;;
esac
EOF
chmod 0755 /usr/local/bin/tunerpi-mode

# Top-corner nav tab (hamburger + large menu incl. AA SETTINGS).
install -m 0755 "${SRC}/nav.py" /usr/local/bin/tunerpi-nav

# Android Auto: 280 dpi zoom for the 3-inch panel; UI at 0.6 scale so its window is exactly 480x288.
python3 - <<'PY'
import json, re
p = '/etc/crankshaft/profiles/host_profiles.json'
try:
    d = json.load(open(p))
    for prof in d:
        for dev in prof.get('devices', []):
            if dev.get('type') == 'AndroidAuto':
                dev['settings']['resolution'] = '800x480'
                dev['settings']['video.density'] = 280
    json.dump(d, open(p, 'w'), indent=2)
except Exception as e:
    print('warning: profile not updated:', e)
f = '/etc/systemd/system/crankshaft-ui-slim.service.d/tunerpi-fb-display.conf'
try:
    t = open(f).read()
    open(f, 'w').write(re.sub(r'QT_SCALE_FACTOR=[0-9.]+', 'QT_SCALE_FACTOR=0.6', t))
except Exception as e:
    print('warning: scale not set:', e)
PY

# ---------------------------------------------------------------- TunerStudio autostart off, old logrotate off
DESK="${USER_HOME}/.config/autostart/bmw-tunerstudio.desktop"
if [ -f "${DESK}" ]; then
  grep -q '^Hidden=true' "${DESK}" || echo 'Hidden=true' >> "${DESK}"
  sed -i 's/^X-GNOME-Autostart-enabled=true/X-GNOME-Autostart-enabled=false/' "${DESK}"
fi
rm -f /etc/logrotate.d/bmw-tunerstudio

# Let the tuner session start/stop the logger from the touch screen without a password.
cat > /etc/sudoers.d/91-tunerpi-ecud <<'EOF'
tuner ALL=(root) NOPASSWD: /usr/bin/systemctl start tunerpi-ecud.service, /usr/bin/systemctl stop tunerpi-ecud.service
EOF
chmod 0440 /etc/sudoers.d/91-tunerpi-ecud
visudo -cf /etc/sudoers.d/91-tunerpi-ecud >/dev/null

chown -R "${USER_NAME}:${USER_NAME}" "${USER_HOME}/.config" 2>/dev/null || true
usermod -aG dialout "${USER_NAME}" || true

systemctl daemon-reload
systemctl enable tunerpi-ecud.service tunerpi-aa-bt.service tunerpi-touchfilter.service
systemctl restart tunerpi-touchfilter.service || true
echo "installed.  Start now with:  sudo systemctl restart tunerpi-ecud.service && sudo -u tuner DISPLAY=:1 pkill -f /opt/tunerpi/home.py; sudo -u tuner DISPLAY=:1 /usr/local/bin/tunerpi-touch &"
echo "rollback:   sudo $0 --rollback"

# Crankshaft packages enable their own UI at boot when upgraded; the touch launcher starts it on demand instead.
systemctl disable crankshaft-ui-slim.service crankshaft-ui-slim-display-setup.service 2>/dev/null || true
