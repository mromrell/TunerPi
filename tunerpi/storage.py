"""Keep the SD card from filling up: delete the oldest ECU logs first."""
import os
import shutil
from pathlib import Path

LOG_SUFFIXES = ('.msl', '.mlg', '.msl.gz', '.csv')


def free_ok(path, min_free_mb, min_free_pct):
    u = shutil.disk_usage(path)
    return u.free >= min_free_mb * 1024 * 1024 and u.free * 100.0 / u.total >= min_free_pct


def prune(log_dir, min_free_mb=1024, min_free_pct=10.0, min_delete=2, keep_newest=3, protect=(), log=print):
    """When free space is low, delete the oldest logs: at least `min_delete`,
    and more until the free-space target is met.  Never touches the active
    log, the newest `keep_newest` logs, or anything that is not a log file."""
    log_dir = Path(log_dir)
    if free_ok(log_dir, min_free_mb, min_free_pct):
        return []
    protect = {Path(p).resolve() for p in protect}
    logs = sorted((p for p in log_dir.iterdir()
                   if p.is_file() and p.name.lower().endswith(LOG_SUFFIXES) and p.resolve() not in protect),
                  key=lambda p: p.stat().st_mtime)
    candidates = logs[:-keep_newest] if keep_newest else logs
    deleted = []
    for p in candidates:
        if len(deleted) >= min_delete and free_ok(log_dir, min_free_mb, min_free_pct):
            break
        try:
            size = p.stat().st_size
            p.unlink()
            deleted.append(p.name)
            log(f'storage: deleted oldest log {p.name} ({size // 1024} KB)')
        except OSError as exc:
            log(f'storage: could not delete {p.name}: {exc}')
    if deleted and not free_ok(log_dir, min_free_mb, min_free_pct):
        log('storage: still below free-space target after pruning old logs')
    return deleted
