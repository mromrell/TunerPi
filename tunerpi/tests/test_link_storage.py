"""Fake MicroSquirt on a pty: exercises envelope + legacy protocol, decoding, MSL and pruning."""
import os, sys, struct, threading, zlib, tempfile, shutil, time
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from ms_ini import load_project
from ms_link import MSLink
from msl_log import MslWriter
import storage

PROJECT = os.environ.get('TUNERPI_TEST_PROJECT', '/home/tuner/TunerStudioProjects/1989_BMW_325i_MicroSquirt')
if not (Path(PROJECT) / 'projectCfg' / 'mainController.ini').exists():
    print('SKIP: set TUNERPI_TEST_PROJECT to a TunerStudio project folder'); sys.exit(0)
d = load_project(PROJECT)
BLOCK = d.encode({'rpm': 3210, 'coolant': 85.0, 'map': 92.5, 'batteryVoltage': 14.1, 'afr1': 13.4})

def fake_ecu(fd, legacy):
    try:
        _fake_ecu(fd, legacy)
    except Exception as exc:
        import traceback; traceback.print_exc()

def _fake_ecu(fd, legacy):
    buf = b''
    while True:
        try:
            chunk = os.read(fd, 1024)
        except OSError:
            return
        if not chunk:
            return
        buf += chunk
        while buf:
            if legacy:
                cmd, buf = buf[:1], buf[1:]
                os.write(fd, d.signature.encode() + b'\0' if cmd == b'Q' else BLOCK)
                continue
            if len(buf) < 2: break
            n = struct.unpack('>H', buf[:2])[0]
            if len(buf) < 2 + n + 4: break
            payload, crc = buf[2:2 + n], struct.unpack('>I', buf[2 + n:6 + n])[0]
            buf = buf[6 + n:]
            assert zlib.crc32(payload) & 0xffffffff == crc
            body = (b'\x00' + d.signature.encode()) if payload == b'Q' else (b'\x01' + BLOCK)
            os.write(fd, struct.pack('>H', len(body)) + body + struct.pack('>I', zlib.crc32(body) & 0xffffffff))

def check(legacy):
    master, slave = os.openpty()
    threading.Thread(target=fake_ecu, args=(master, legacy), daemon=True).start()
    link = MSLink(d, os.ttyname(slave))
    sig = link.open()
    assert sig.startswith('MS2Extra comms333eM'), sig
    vals = d.decode(link.read_block())
    assert round(vals['rpm']) == 3210 and abs(vals['coolant'] - 85) < 0.1 and abs(vals['afr1'] - 13.4) < 0.05, vals
    link.close()
    return link.mode, vals

for legacy in (False, True):
    mode, vals = check(legacy)
    print('link ok:', mode)

tmp = Path(tempfile.mkdtemp())
w = MslWriter(tmp, d, d.signature)
for _ in range(5): w.write(vals)
p = w.close()
lines = p.read_text(encoding='latin-1').splitlines()
assert lines[0].startswith('"MS2Extra') and len(lines[2].split('\t')) == len(d.datalog) == len(lines[4].split('\t'))
print('msl ok:', p.name, len(lines), 'lines,', len(d.datalog), 'columns')

for i in range(8):
    f = tmp / f'old{i}.msl'; f.write_text('x'); os.utime(f, (1000 + i, 1000 + i))
(tmp / 'notes.txt').write_text('keep me')
free_mb = shutil.disk_usage(tmp).free // 2**20
deleted = storage.prune(tmp, min_free_mb=free_mb * 10, min_free_pct=0, min_delete=2, keep_newest=3, protect=[p])
assert deleted[:2] == ['old0.msl', 'old1.msl'] and (tmp / 'notes.txt').exists() and p.exists(), deleted
assert storage.prune(tmp, min_free_mb=1, min_free_pct=0) == []
print('prune ok: deleted', deleted, '(never the active log, newest 3, or non-logs)')
print('ALL TESTS PASSED')
