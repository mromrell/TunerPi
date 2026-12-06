#!/usr/bin/env python3
"""Tap filter for the resistive ADS7846 touch panel.

Resistive panels jitter, so a plain tap looks like a tiny drag and Android Auto cancels it.
This grabs the raw device and re-emits it through uinput (same name, so Xorg applies the same
calibration) with: a median of the first samples as the touch-down point, the finger pinned to
that point until it really moves (SLOP raw units), and light smoothing afterwards.
"""
import time
from evdev import InputDevice, UInput, ecodes as e, list_devices

NAME = 'ADS7846 Touchscreen'
SLOP = 140          # raw ADC units (~16 px on this panel)
SETTLE = 3          # samples used for the touch-down point


def find():
    for path in list_devices():
        d = InputDevice(path)
        if d.name == NAME and not d.phys.startswith('py-evdev'):
            return d
    return None


def med(v):
    v = sorted(v)
    return v[len(v) // 2]


def main():
    dev = None
    while dev is None:
        dev = find()
        if dev is None:
            time.sleep(2)
    caps = dev.capabilities()
    caps.pop(e.EV_SYN, None)
    ui = UInput(caps, name=NAME, version=dev.info.version)
    dev.grab()
    x = y = p = 0
    down = False
    started = False
    pts = []
    anchor = None
    last = None
    for ev in dev.read_loop():
        if ev.type == e.EV_ABS:
            if ev.code == e.ABS_X:
                x = ev.value
            elif ev.code == e.ABS_Y:
                y = ev.value
            elif ev.code == e.ABS_PRESSURE:
                p = ev.value
        elif ev.type == e.EV_KEY and ev.code == e.BTN_TOUCH:
            if ev.value:
                down, started, pts, anchor, last = True, False, [], None, None
            else:
                if down and started:
                    ui.write(e.EV_ABS, e.ABS_PRESSURE, 0)
                    ui.write(e.EV_KEY, e.BTN_TOUCH, 0)
                    ui.syn()
                elif down and pts:        # very short tap: still deliver it
                    ax = med([a for a, _ in pts]); ay = med([b for _, b in pts])
                    ui.write(e.EV_ABS, e.ABS_X, ax); ui.write(e.EV_ABS, e.ABS_Y, ay)
                    ui.write(e.EV_ABS, e.ABS_PRESSURE, max(p, 1)); ui.write(e.EV_KEY, e.BTN_TOUCH, 1); ui.syn()
                    ui.write(e.EV_ABS, e.ABS_PRESSURE, 0); ui.write(e.EV_KEY, e.BTN_TOUCH, 0); ui.syn()
                down = False
        elif ev.type == e.EV_SYN and down:
            if not started:
                pts.append((x, y))
                if len(pts) >= SETTLE:
                    anchor = (med([a for a, _ in pts]), med([b for _, b in pts]))
                    last = anchor
                    started = True
                    ui.write(e.EV_ABS, e.ABS_X, anchor[0]); ui.write(e.EV_ABS, e.ABS_Y, anchor[1])
                    ui.write(e.EV_ABS, e.ABS_PRESSURE, max(p, 1)); ui.write(e.EV_KEY, e.BTN_TOUCH, 1); ui.syn()
            else:
                if anchor is not None and (abs(x - anchor[0]) > SLOP or abs(y - anchor[1]) > SLOP):
                    anchor = None          # real drag: follow the finger from here on
                if anchor is None:
                    nx = (last[0] * 2 + x) // 3
                    ny = (last[1] * 2 + y) // 3
                    last = (nx, ny)
                    ui.write(e.EV_ABS, e.ABS_X, nx); ui.write(e.EV_ABS, e.ABS_Y, ny)
                    ui.write(e.EV_ABS, e.ABS_PRESSURE, max(p, 1)); ui.syn()


if __name__ == '__main__':
    main()
