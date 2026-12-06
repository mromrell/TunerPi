"""Write datalogs in TunerStudio's .msl text format (opens in TunerStudio and MegaLogViewer)."""
import math
import os
import time
from pathlib import Path


def _fmt(fmt, value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ''
    try:
        if 'd' in fmt:
            return '%d' % int(round(value))
        return fmt % value
    except (TypeError, ValueError):
        return '%g' % value


class MslWriter:
    def __init__(self, log_dir, definition, signature, author='TunerPi ECU logger', fsync_every=10.0):
        self.d = definition
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        name = time.strftime('%Y-%m-%d_%H.%M.%S') + '.msl'
        self.path = Path(log_dir) / name
        self.tmp_suffix = ''
        self.columns = self.d.datalog
        self.fh = open(self.path, 'w', encoding='latin-1', errors='replace', newline='\n')
        stamp = time.strftime('%a %b %d %H:%M:%S %Z %Y')
        self.fh.write(f'"{signature}"\n')
        self.fh.write(f'"Capture Date: {stamp}, File author: {author}"\n')
        self.fh.write('\t'.join(label for _, label, _ in self.columns) + '\n')
        self.fh.write('\t'.join('s' if n == 'time' else self.d.units(n) for n, _, _ in self.columns) + '\n')
        self.t0 = time.monotonic()
        self.rows = 0
        self.fsync_every = fsync_every
        self._last_sync = self._last_flush = self.t0

    def write(self, values):
        now = time.monotonic()
        values = dict(values)
        values['time'] = now - self.t0
        self.fh.write('\t'.join(_fmt(fmt, values.get(n)) for n, _, fmt in self.columns) + '\n')
        self.rows += 1
        if now - self._last_flush >= 1.0:
            self.fh.flush()
            self._last_flush = now
        if now - self._last_sync >= self.fsync_every:
            os.fsync(self.fh.fileno())        # survive the key being turned off
            self._last_sync = now

    def mark(self, text):
        self.fh.write(f'MARK {text}\n')

    def close(self):
        if self.fh:
            self.fh.flush()
            os.fsync(self.fh.fileno())
            self.fh.close()
            self.fh = None
        return self.path
