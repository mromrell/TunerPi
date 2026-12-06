#!/usr/bin/env python3
"""tunerpi-ecud: always-on MicroSquirt logger and live-data source for the dash.

* Starts at boot (systemd).  As soon as the ECU answers on /dev/microsquirt
  (key on), a new .msl log is opened in the TunerStudio project's DataLogs.
* Every [Datalog] column TunerStudio would log is recorded at ~15 Hz.
* If the engine sits at 0 RPM for `idle_close_s`, the file is closed; the
  next engine start opens a fresh log, so each drive is its own file.
* Before every new log, and once a minute, old logs are pruned when free
  space drops below the target (oldest first, at least two at a time).
* Live values for every output channel are published to /run/tunerpi/live.json
  for the touchscreen gauges (and anything else that wants them).
"""
import argparse
import json
import math
import os
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ms_ini import load_project          # noqa: E402
from ms_link import LinkError, MSLink    # noqa: E402
from msl_log import MslWriter            # noqa: E402
from storage import prune                # noqa: E402

DEFAULTS = {
    'project_dir': '/home/tuner/TunerStudioProjects/1989_BMW_325i_MicroSquirt',
    'port': '/dev/microsquirt',
    'baud': 115200,
    'sample_hz': 15,
    'live_path': '/run/tunerpi/live.json',
    'live_hz': 10,
    'idle_close_s': 120,          # close the log after the engine has been off this long
    'log_while_engine_off': True, # key-on, engine-off data is logged too (until idle_close_s)
    'min_free_mb': 1024,
    'min_free_pct': 10,
    'min_delete': 2,
    'keep_newest': 3,
}

running = True


def log(msg):
    print(time.strftime('%H:%M:%S'), msg, flush=True)


def load_config(path):
    cfg = dict(DEFAULTS)
    if path and Path(path).exists():
        try:
            cfg.update(json.loads(Path(path).read_text()))
        except ValueError as exc:
            log(f'config: ignoring {path}: {exc}')
    return cfg


def publish(path, state):
    tmp = f'{path}.tmp'
    clean = {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in state['values'].items()}
    with open(tmp, 'w') as fh:
        json.dump({**state, 'values': clean}, fh, separators=(',', ':'))
    os.replace(tmp, path)


class Simulator:
    """Plausible M20 drive cycle, pushed through encode/decode like real data."""

    def __init__(self, definition):
        self.d, self.t0 = definition, time.monotonic()
        self.signature = definition.signature + ' (SIMULATED)'

    def open(self):
        return self.signature

    def read_block(self):
        t = time.monotonic() - self.t0
        phase = t % 90
        if phase < 8:
            rpm, tps = 0, 0                                # key on, engine off
        elif phase < 20:
            rpm, tps = 850 + 40 * math.sin(t * 3), 2       # idle
        else:
            rpm = 2600 + 1700 * math.sin((phase - 20) / 6.0) ** 2
            tps = 10 + 60 * max(0.0, math.sin((phase - 20) / 6.0))
        load = 35 + tps * 0.85
        vals = {'seconds': int(t) % 65536, 'rpm': rpm, 'map': load if rpm else 84.0, 'tps': tps,
                'coolant': min(88.0, 25 + t * 0.6), 'mat': 24 + 6 * math.sin(t / 30), 'batteryVoltage': 13.9 if rpm else 12.4,
                'afr1': 14.7 - tps * 0.03 + 0.2 * math.sin(t * 2), 'afrtgt1': 14.7 - tps * 0.03, 'advance': 10 + rpm / 200,
                'pulseWidth1': 2.0 + load / 30 if rpm else 0, 'egoCorrection1': 100 + 3 * math.sin(t), 'veCurr1': 40 + load / 2,
                'baroCorrection': 100, 'warmupEnrich': max(100, 130 - t * 0.5), 'airCorrection': 100,
                'gammaEnrich': 100, 'dwell': 3.2, 'barometer': 84.0, 'engine': 1 if rpm else 0, 'ready': 1 if rpm else 0}
        return self.d.encode(vals)

    def close(self):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default='/etc/tunerpi/ecud.json')
    ap.add_argument('--simulate', action='store_true', help='generate fake ECU data (no car needed)')
    ap.add_argument('--log-dir', help='override DataLogs directory')
    args = ap.parse_args()
    cfg = load_config(args.config)

    def stop(*_):
        global running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    project = Path(cfg['project_dir'])
    log_dir = Path(args.log_dir) if args.log_dir else project / 'DataLogs'
    log_dir.mkdir(parents=True, exist_ok=True)
    Path(cfg['live_path']).parent.mkdir(parents=True, exist_ok=True)
    d = load_project(project)
    log(f'definition: {d.signature}, {len(d.channels)} channels, {len(d.gauges)} gauges, {len(d.datalog)} log columns')

    link = Simulator(d) if args.simulate else MSLink(d, cfg['port'], cfg['baud'])
    writer, connected, signature = None, False, ''
    engine_off_since = None
    last_prune = last_live = 0.0
    period = 1.0 / max(1, cfg['sample_hz'])
    live_period = 1.0 / max(1, cfg['live_hz'])
    errors = 0
    state = {'connected': False, 'simulated': args.simulate, 'signature': '', 'logging': False,
             'log_file': None, 'rows': 0, 'values': {}, 'ts': 0}

    def close_log(reason):
        nonlocal writer
        if writer:
            path = writer.close()
            log(f'log closed ({reason}): {path.name}, {writer.rows} rows')
            writer = None

    def open_log():
        nonlocal writer, last_prune
        prune(log_dir, cfg['min_free_mb'], cfg['min_free_pct'], cfg['min_delete'], cfg['keep_newest'], log=log)
        last_prune = time.monotonic()
        writer = MslWriter(log_dir, d, signature)
        log(f'logging to {writer.path.name}')

    while running:
        tick = time.monotonic()
        if not connected:
            if not args.simulate and not os.path.exists(cfg['port']):
                state.update(connected=False, logging=False)
                if tick - last_live > 1:
                    publish(cfg['live_path'], {**state, 'ts': time.time()}); last_live = tick
                time.sleep(1.0)
                continue
            try:
                signature = link.open()
                connected, errors = True, 0
                log(f'ECU connected: {signature}')
                if signature.split(' ')[0] != d.signature.split(' ')[0]:
                    log(f'WARNING: ECU signature differs from project INI ({d.signature})')
                engine_off_since = None
                open_log()                         # key on / boot -> log immediately
            except (LinkError, OSError) as exc:
                log(f'ECU not answering: {exc}')
                link.close()
                time.sleep(2.0)
                continue
        try:
            block = link.read_block()
            errors = 0
        except (LinkError, OSError) as exc:
            errors += 1
            if errors >= 5:
                log(f'ECU link lost: {exc}')
                close_log('link lost')
                link.close()
                connected = False
                state.update(connected=False, logging=False)
            continue
        values = d.decode(block)
        rpm = values.get('rpm') or 0
        if rpm > 0:
            engine_off_since = None
            if writer is None:
                open_log()                         # engine started -> new drive log
        else:
            engine_off_since = engine_off_since or tick
            if writer and tick - engine_off_since > cfg['idle_close_s']:
                close_log('engine off')
        if writer and (rpm > 0 or cfg['log_while_engine_off']):
            writer.write(values)
        if tick - last_prune > 60:
            prune(log_dir, cfg['min_free_mb'], cfg['min_free_pct'], cfg['min_delete'], cfg['keep_newest'],
                  protect=[writer.path] if writer else (), log=log)
            last_prune = tick
        if tick - last_live >= live_period:
            state.update(connected=True, signature=signature, logging=writer is not None,
                         log_file=writer.path.name if writer else None, rows=writer.rows if writer else 0,
                         values=values, ts=time.time())
            publish(cfg['live_path'], state)
            last_live = tick
        time.sleep(max(0.0, period - (time.monotonic() - tick)))

    close_log('shutdown')
    link.close()
    state.update(connected=False, logging=False)
    publish(cfg['live_path'], {**state, 'ts': time.time()})


if __name__ == '__main__':
    main()
