# TunerPi apps: home screen, gauges, auto-logger

`tunerpi/` replaces "full TunerStudio on the 3.5-inch screen" with three small apps.

| App | What it does |
| --- | --- |
| `home.py` → `tunerpi-touch` | Neon-sunset home screen with an animated teal E30 four-door. GAUGES / ANDROID AUTO / LOGS / EXIT AA. The art is drawn in code, so it needs no image files and works offline. Animation pauses whenever the screen is hidden. Set `TUNERPI_FPS=0` to turn it off. |
| `dash.py` → `tunerpi-gauges` | Touch gauges. Pages of 1, 2, 4 or 6 gauges. **EDIT → tap a gauge** to choose from every gauge in the TunerStudio project INI (113 for MS2/Extra 3.3.3), grouped as TunerStudio groups them. Raw output channels are also listed under "All channels". The layout is saved to `~/.config/tunerpi/dash.json`. Swipe or tap ‹ › to change page. |
| `ecud.py` → `tunerpi-ecud.service` | Always-on logger. Owns `/dev/microsquirt`. On boot or key-on it opens a new `.msl` log in the project's `DataLogs`. It records every `[Datalog]` column TunerStudio would record, at 15 Hz. If the engine stays at 0 RPM for 2 minutes the file closes, and the next engine start opens a new file. It publishes live values to `/run/tunerpi/live.json` for the gauges. |

## Why not TunerStudio's own auto-logging

The project runs **TunerStudio MS Lite**, and automatic logging is a paid (registered) feature. The full Java GUI also can't fit a 480×320 screen. The logger reads the ECU directly. It uses TunerStudio's own `mainController.ini` and the project's `ecuSettings` (CELSIUS, CAN_COMMANDS_OFF), so the channels, scaling and log columns match TunerStudio. The `.msl` files open in TunerStudio and MegaLogViewer.

TunerStudio is still installed for tuning. Run `tunerpi-mode tunerstudio` (over SSH or noVNC). It pauses the logger while it holds the serial port and restarts the logger when TunerStudio exits.

## Storage

Pruning runs before each new log and once a minute. The target is at least **1 GB free and at least 10%**. When free space is below either target, it deletes the **oldest** logs: at least 2 at a time, and more until the target is met. It never deletes the active log, the 3 newest logs, or non-log files. Tune these in `/etc/tunerpi/ecud.json`. The old logrotate `copytruncate` rule for `*.msl` is removed, because it could truncate a log while it was being written.

## Deploy / rollback

```powershell
& .\tools\Deploy-TunerPiApps.ps1             # copy, back up, install, restart logger + home screen
& .\tools\Deploy-TunerPiApps.ps1 -Rollback   # restore everything the last install replaced
```

On the Pi: `sudo bash /opt/tunerpi-src/install-tunerpi-apps.sh [--rollback]`. Backups are kept in `/opt/tunerpi-backups/apps/<timestamp>/`.

## Test without the car

```bash
python3 tunerpi/ecud.py --simulate --config my.json --log-dir /tmp/logs   # fake drive cycle
TUNERPI_TEST_PROJECT=<project dir> python3 tunerpi/tests/test_link_storage.py
```

The tests run a fake MicroSquirt on a pseudo-terminal. They cover the newserial (CRC32 envelope) and legacy protocols, decoding, the `.msl` format and log pruning.

## Verify on the car (first drive)

1. `systemctl status tunerpi-ecud` should report `ECU connected: MS2Extra comms333eM` soon after key-on.
2. A new `DataLogs/YYYY-MM-DD_HH.MM.SS.msl` file should appear, and the gauge header should show `● REC`.
3. RPM, CLT and AFR should match the AEM gauges. The AFR offset noted in `troubleshooting_log.md` comes from the ECU calibration, not from this app.

## Wireless Android Auto (Pi Wi-Fi + Bluetooth)

- Crankshaft core/ui-slim 2.0 (OpenCarDev apt repo). 1.1.x showed a flashing video area on this display; 2.0 does not.
  Rollback: `sudo apt-get install crankshaft-core=1.1.0-21 crankshaft-ui-slim=1.1.0-4` (configs backed up under `/opt/tunerpi-backups/`).
- Profile `/etc/crankshaft/profiles/host_profiles.json`: `connectionMode: wireless`, hotspot `TunerPi-AA` on 5 GHz channel 36.
- `tunerpi-aa-bt.service` (`aa_bt.py`, always on): pairing agent, Hands-Free profile, and the Android Auto Bluetooth handshake
  (hands the phone the hotspot name/key and port 5277). The SDP record must carry a real RFCOMM channel.
- Tapping ANDROID AUTO: home screen shows "STARTING ANDROID AUTO" at once, `tunerpi-mode android-auto` raises hotspot, core and UI;
  the phone normally rejoins by itself in about 15 s. If it does not within 12 s the Pi nudges a Bluetooth reconnect.
- No microphone on the Pi, so no voice commands.
