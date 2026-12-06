#!/usr/bin/env python3
"""TunerPi Gauges: compact touch dashboard for the 480x320 dash screen.

Shows any gauge defined in the TunerStudio project (plus any raw output
channel), in pages of 1, 2, 4 or 6 gauges.  Live values come from
tunerpi-ecud (/run/tunerpi/live.json), so the gauges never touch the serial
port and logging carries on no matter what the screen shows.

Touch:
  swipe left/right or tap ◀ ▶  change page
  EDIT                          tap a gauge to swap it, change layout, add/remove pages
  MENU                          back to the TunerPi home screen
"""
import json
import math
import os
import subprocess
import sys
import time
import tkinter as tk
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ms_ini import load_project  # noqa: E402

PROJECT = os.environ.get('TUNERPI_PROJECT', '/home/tuner/TunerStudioProjects/1989_BMW_325i_MicroSquirt')
LIVE = os.environ.get('TUNERPI_LIVE', '/run/tunerpi/live.json')
CONFIG = Path(os.environ.get('TUNERPI_DASH_CONFIG', os.path.expanduser('~/.config/tunerpi/dash.json')))

NIGHT, PANEL, PANEL2 = '#0b0221', '#170833', '#22104a'
PINK, CYAN, PURPLE, ORANGE, TEAL, MINT = '#ff2a6d', '#05d9e8', '#b967ff', '#ff9a3c', '#1aa39a', '#7de3bb'
TEXT, MUTED, DIM = '#f6eaff', '#b9a6d9', '#4a3a6b'

# Seeded from the project's own "BMW Wide Touch" TunerStudio dash.
DEFAULT_PAGES = [
    {'layout': 6, 'gauges': ['rpm', 'afr1', 'coolant', 'map', 'throttle', 'batteryVoltage']},
    {'layout': 6, 'gauges': ['advance', 'mat', 'pulseWidth1', 'egoCorrection1', 'dutyCycle1', 'boostpsig']},
    {'layout': 2, 'gauges': ['rpm', 'afr1']},
]
LAYOUTS = {1: (1, 1), 2: (2, 1), 4: (2, 2), 6: (3, 2)}


def mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Catalog:
    """Every gauge TunerStudio defines, plus every output channel as a fallback gauge."""

    def __init__(self, definition):
        self.d = definition
        self.items = {}            # key -> dict(title, units, lo, hi, warn..., channel, category, digits)
        for g in definition.gauges.values():
            if g.channel in definition.channels:
                self.items[g.name] = {**g.as_dict(), 'key': g.name}
        covered = {v['channel'] for v in self.items.values()}
        for name, ch in definition.channels.items():
            if name in covered or name.startswith(('deadValue', 'secl')):
                continue
            self.items['ch:' + name] = {'key': 'ch:' + name, 'name': name, 'channel': name, 'title': name,
                                        'units': ch.units, 'lo': 0.0, 'hi': 0.0, 'lo_danger': -1e9, 'lo_warn': -1e9,
                                        'hi_warn': 1e9, 'hi_danger': 1e9, 'digits': 1, 'category': 'All channels'}
        self.by_channel = {}
        for k, v in self.items.items():
            self.by_channel.setdefault(v['channel'], k)

    def resolve(self, ref):
        if ref in self.items:
            return self.items[ref]
        if ref in self.by_channel:
            return self.items[self.by_channel[ref]]
        return None

    def categories(self):
        cats = []
        for v in self.items.values():
            if v['category'] not in cats:
                cats.append(v['category'])
        return cats

    def in_category(self, cat):
        return sorted((v for v in self.items.values() if v['category'] == cat), key=lambda v: v['title'].lower())


def load_pages():
    try:
        pages = json.loads(CONFIG.read_text())['pages']
        if pages:
            return pages
    except (OSError, ValueError, KeyError):
        pass
    return json.loads(json.dumps(DEFAULT_PAGES))


def save_pages(pages):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix('.tmp')
    tmp.write_text(json.dumps({'pages': pages}, indent=1))
    os.replace(tmp, CONFIG)


class Dash:
    def __init__(self, root, catalog):
        self.root, self.cat = root, catalog
        self.W, self.H = root.winfo_screenwidth(), root.winfo_screenheight()
        self.S = min(self.W / 480.0, self.H / 320.0)
        self.pages = load_pages()
        self.page = 0
        self.editing = False
        self.picker = None
        self.live = {'connected': False, 'values': {}}
        self.live_mtime = 0
        self.tiles = []
        self.blink = False
        # Painted Miami backdrop (still image, so it costs the logger nothing).
        self.bg = None
        art = os.path.join(os.environ.get('TUNERPI_ART', '/opt/tunerpi/art'), '480x320', 'dash.png')
        if (self.W, self.H) == (480, 320) and os.path.exists(art):
            try:
                self.bg = tk.PhotoImage(file=art)
            except tk.TclError:
                self.bg = None
        self.c = tk.Canvas(root, width=self.W, height=self.H, bg=NIGHT, highlightthickness=0)
        self.c.pack(fill='both', expand=True)
        self.c.bind('<ButtonPress-1>', self.on_press)
        self.c.bind('<ButtonRelease-1>', self.on_release)
        self._press = None
        self.draw()
        self.poll()

    # ------------------------------------------------------------ helpers
    def s(self, v):
        return v * self.S

    def font(self, size, style='bold'):
        return ('DejaVu Sans', max(6, int(round(size * self.S))), style)

    # ------------------------------------------------------------ layout
    def draw(self):
        c = self.c
        c.delete('all')
        self.tiles = []
        W, H, s = self.W, self.H, self.s
        if self.bg is not None:
            c.create_image(0, 0, image=self.bg, anchor='nw')
        top = s(30)
        c.create_rectangle(0, 0, W, top, fill=PANEL, width=0)
        c.create_line(0, top, W, top, fill=PINK, width=max(1, int(s(1.5))))
        self.button(s(4), s(3), s(70), top - s(3), '◀ MENU', PINK, self.menu)
        self.button(s(74), s(3), s(102), top - s(3), '‹', CYAN, lambda: self.goto(self.page - 1))
        self.button(W - s(132), s(3), W - s(104), top - s(3), '›', CYAN, lambda: self.goto(self.page + 1))
        self.button(W - s(100), s(3), W - s(4), top - s(3), 'DONE' if self.editing else 'EDIT',
                    ORANGE if self.editing else PURPLE, self.toggle_edit)
        self.status = c.create_text((s(106) + W - s(136)) / 2, top / 2, text='', fill=MUTED, font=self.font(8))
        dots_y = H - s(5)
        n = len(self.pages)
        for i in range(n):
            x = W / 2 + (i - (n - 1) / 2) * s(12)
            c.create_oval(x - s(3), dots_y - s(3), x + s(3), dots_y + s(3), fill=PINK if i == self.page else DIM, width=0)
        page = self.pages[self.page]
        cols, rows = LAYOUTS.get(page.get('layout', 6), (3, 2))
        gx0, gy0, gx1, gy1 = s(4), top + s(5), W - s(4), H - (s(44) if self.editing else s(12))
        tw, th = (gx1 - gx0) / cols, (gy1 - gy0) / rows
        refs = page['gauges']
        for idx in range(cols * rows):
            r, col = divmod(idx, cols)
            x0, y0 = gx0 + col * tw + s(3), gy0 + r * th + s(3)
            x1, y1 = x0 + tw - s(6), y0 + th - s(6)
            ref = refs[idx] if idx < len(refs) else None
            self.tiles.append(self.make_tile(idx, ref, x0, y0, x1, y1))
        if self.editing:
            self.edit_bar()
        self.update_values()

    def button(self, x0, y0, x1, y1, label, color, action, tag=None):
        tag = tag or f'b{id(action)}{x0:.0f}{y0:.0f}'
        box = self.c.create_rectangle(x0, y0, x1, y1, fill=PANEL2, outline=color, width=max(1, int(self.s(1.5))), tags=(tag, 'btn'))
        txt = self.c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, fill=color, font=self.font(9, 'bold italic'), tags=(tag, 'btn'))

        def fire(_e):
            self.c.itemconfig(box, fill=color); self.c.itemconfig(txt, fill=NIGHT)
            self.root.after(120, lambda: (self.c.itemconfig(box, fill=PANEL2), self.c.itemconfig(txt, fill=color)))
            self.root.after(40, action)
            return 'break'
        self.c.tag_bind(tag, '<ButtonRelease-1>', fire)

    def make_tile(self, idx, ref, x0, y0, x1, y1):
        c, s = self.c, self.s
        g = self.cat.resolve(ref) if ref else None
        tag = f'tile{idx}'
        frame = c.create_rectangle(x0, y0, x1, y1, fill=PANEL, outline=TEAL, width=max(1, int(s(1.5))), tags=tag,
                                **({'stipple': 'gray75'} if self.bg is not None else {}))
        tile = {'g': g, 'frame': frame, 'idx': idx, 'box': (x0, y0, x1, y1)}
        w, h = x1 - x0, y1 - y0
        if g is None:
            c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text='+ ADD GAUGE' if self.editing else '',
                          fill=MUTED, font=self.font(9), tags=tag)
            c.tag_bind(tag, '<ButtonRelease-1>', lambda e, i=idx: self.tile_tap(i))
            return tile
        big = min(w / s(150), h / s(130))
        c.create_text(x0 + s(6), y0 + s(4), text=g['title'].upper()[:22], anchor='nw', fill=CYAN,
                      font=self.font(7.5 * max(1, big * 0.8)), tags=tag)
        cx, cy = (x0 + x1) / 2, y0 + h * 0.58
        r = min(w * 0.40, h * 0.40)
        tile['arc_box'] = (cx - r, cy - r, cx + r, cy + r)
        lw = max(3, int(r * 0.13))
        c.create_arc(*tile['arc_box'], start=-30, extent=240, style='arc', outline=DIM, width=lw, tags=tag)
        lo, hi = g['lo'], g['hi']
        if hi > lo:
            for a, b, col in ((lo, g['lo_danger'], PINK), (g['lo_danger'], g['lo_warn'], ORANGE),
                              (g['hi_warn'], g['hi_danger'], ORANGE), (g['hi_danger'], hi, PINK)):
                a, b = max(lo, a), min(hi, b)
                if b > a:
                    ea, eb = self.angle(g, a), self.angle(g, b)
                    c.create_arc(cx - r * 1.12, cy - r * 1.12, cx + r * 1.12, cy + r * 1.12, start=eb, extent=ea - eb,
                                 style='arc', outline=col, width=max(1, int(lw * 0.3)), tags=tag)
        tile['arc'] = c.create_arc(*tile['arc_box'], start=210, extent=0, style='arc', outline=MINT, width=lw, tags=tag)
        tile['value'] = c.create_text(cx, cy - r * 0.05, text='--', fill=TEXT, font=self.font(20 * big, 'bold italic'), tags=tag)
        tile['units'] = c.create_text(cx, cy + r * 0.42, text=g['units'], fill=MUTED, font=self.font(7 * max(1, big * 0.8)), tags=tag)
        if hi > lo:
            fmt = '%.' + str(int(g.get('digits', 0))) + 'f' if abs(hi) < 100 else '%d'
            c.create_text(cx - r * 0.78, cy + r * 0.82, text=fmt % lo, fill=DIM, font=self.font(6), tags=tag)
            c.create_text(cx + r * 0.78, cy + r * 0.82, text=fmt % hi if '%d' not in fmt else '%d' % hi, fill=DIM,
                          font=self.font(6), tags=tag)
        if self.editing:
            c.create_rectangle(x0, y1 - s(16), x1, y1, fill=PURPLE, width=0, tags=tag)
            c.create_text((x0 + x1) / 2, y1 - s(8), text='TAP TO CHANGE', fill=NIGHT, font=self.font(7), tags=tag)
        c.tag_bind(tag, '<ButtonRelease-1>', lambda e, i=idx: self.tile_tap(i))
        return tile

    @staticmethod
    def angle(g, v):
        lo, hi = g['lo'], g['hi']
        t = (v - lo) / (hi - lo) if hi > lo else 0
        return 210 - 240 * max(0.0, min(1.0, t))

    def edit_bar(self):
        s, W, H = self.s, self.W, self.H
        y0, y1 = H - s(40), H - s(12)
        n_layout = self.pages[self.page].get('layout', 6)
        x = s(6)
        for n in (1, 2, 4, 6):
            self.button(x, y0, x + s(46), y1, f'{n} UP', CYAN if n == n_layout else MUTED, lambda n=n: self.set_layout(n),
                        tag=f'lay{n}')
            x += s(50)
        self.button(W - s(176), y0, W - s(92), y1, '+ PAGE', MINT, self.add_page, tag='addp')
        self.button(W - s(88), y0, W - s(6), y1, '− PAGE', PINK, self.del_page, tag='delp')

    # ------------------------------------------------------------ actions
    def menu(self):
        subprocess.Popen(['/usr/local/bin/tunerpi-mode', 'menu'], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.root.after(400, self.root.destroy)

    def goto(self, i):
        self.page = i % len(self.pages)
        self.draw()

    def toggle_edit(self):
        self.editing = not self.editing
        self.draw()

    def set_layout(self, n):
        self.pages[self.page]['layout'] = n
        save_pages(self.pages)
        self.draw()

    def add_page(self):
        self.pages.insert(self.page + 1, {'layout': 4, 'gauges': []})
        save_pages(self.pages)
        self.goto(self.page + 1)

    def del_page(self):
        if len(self.pages) > 1:
            self.pages.pop(self.page)
            save_pages(self.pages)
            self.goto(min(self.page, len(self.pages) - 1))

    def tile_tap(self, idx):
        if self.editing:
            self.open_picker(idx)

    def on_press(self, e):
        self._press = (e.x, e.y, time.monotonic())

    def on_release(self, e):
        if not self._press or self.picker:
            return
        dx = e.x - self._press[0]
        if abs(dx) > self.s(70) and abs(e.y - self._press[1]) < self.s(60) and time.monotonic() - self._press[2] < 0.8:
            self.goto(self.page + (-1 if dx > 0 else 1))
        self._press = None

    # ------------------------------------------------------------ picker
    def open_picker(self, idx):
        self.picker = Picker(self, idx)

    def picked(self, idx, key):
        refs = self.pages[self.page]['gauges']
        while len(refs) <= idx:
            refs.append(None)
        refs[idx] = key
        save_pages(self.pages)
        self.picker = None
        self.draw()

    # ------------------------------------------------------------ live data
    def poll(self):
        try:
            st = os.stat(LIVE)
            if st.st_mtime != self.live_mtime:
                self.live_mtime = st.st_mtime
                with open(LIVE) as fh:
                    self.live = json.load(fh)
        except (OSError, ValueError):
            self.live = {'connected': False, 'values': {}}
        self.blink = not self.blink
        if not self.picker:
            self.update_values()
        self.root.after(100, self.poll)

    def update_values(self):
        c, live = self.c, self.live
        stale = time.time() - live.get('ts', 0) > 3
        ok = live.get('connected') and not stale
        if ok and live.get('logging'):
            rec = ('● ' if self.blink or int(time.time() * 2) % 2 else '○ ') + 'REC ' + (live.get('log_file') or '')[5:16]
            c.itemconfig(self.status, text=rec + ('  SIM' if live.get('simulated') else ''), fill=PINK)
        elif ok:
            c.itemconfig(self.status, text='ECU OK · NOT LOGGING', fill=ORANGE)
        else:
            c.itemconfig(self.status, text='NO ECU DATA', fill=MUTED)
        values = live.get('values', {}) if ok else {}
        for t in self.tiles:
            g = t['g']
            if not g or 'value' not in t:
                continue
            v = values.get(g['channel'])
            if v is None:
                c.itemconfig(t['value'], text='--', fill=DIM)
                c.itemconfig(t['arc'], extent=0)
                c.itemconfig(t['frame'], outline=DIM)
                continue
            digits = int(g.get('digits', 0))
            c.itemconfig(t['value'], text=f'{v:.{digits}f}' if abs(v) < 100000 else f'{v:.3g}')
            danger = v <= g['lo_danger'] or v >= g['hi_danger']
            warn = v <= g['lo_warn'] or v >= g['hi_warn']
            col = PINK if danger else ORANGE if warn else MINT
            if g['hi'] > g['lo']:
                c.itemconfig(t['arc'], start=self.angle(g, v), extent=210 - self.angle(g, v), outline=col)
            c.itemconfig(t['value'], fill=(PINK if self.blink else TEXT) if danger else ORANGE if warn else TEXT)
            c.itemconfig(t['frame'], outline=col if (danger or warn) else TEAL)


class Picker:
    """Full-screen chooser: categories on the left, gauges on the right."""
    ROWS = 6

    def __init__(self, dash, idx):
        self.dash, self.idx = dash, idx
        self.cats = dash.cat.categories()
        self.cat = self.cats[0] if self.cats else ''
        self.offset = 0
        self.c = dash.c
        self.draw()

    def draw(self):
        d, c, s = self.dash, self.c, self.dash.s
        W, H = d.W, d.H
        c.delete('all')
        c.create_rectangle(0, 0, W, H, fill=NIGHT, width=0)
        c.create_text(s(8), s(15), text=f'CHOOSE GAUGE · SLOT {self.idx + 1}', anchor='w', fill=PINK,
                      font=d.font(11, 'bold italic'))
        d.button(W - s(90), s(3), W - s(4), s(27), 'CANCEL', ORANGE, self.cancel, tag='pcancel')
        d.button(W - s(180), s(3), W - s(94), s(27), 'CLEAR', MUTED, lambda: self.choose(None), tag='pclear')
        cw = s(150)
        ch = (H - s(36)) / max(1, len(self.cats))
        for i, cat in enumerate(self.cats):
            y0 = s(34) + i * ch
            col = CYAN if cat == self.cat else MUTED
            d.button(s(4), y0, cw, y0 + ch - s(3), (cat[:15] + '…' if len(cat) > 16 else cat), col, lambda cat=cat: self.set_cat(cat), tag=f'pc{i}')
        items = d.cat.in_category(self.cat)
        self.offset = max(0, min(self.offset, max(0, len(items) - self.ROWS)))
        rh = (H - s(70)) / self.ROWS
        x0, x1 = cw + s(6), W - s(4)
        current = d.pages[d.page]['gauges'][self.idx] if self.idx < len(d.pages[d.page]['gauges']) else None
        live = d.live.get('values', {})
        for r, g in enumerate(items[self.offset:self.offset + self.ROWS]):
            y0 = s(34) + r * rh
            col = PINK if g['key'] == current else TEXT
            v = live.get(g['channel'])
            label = f"{g['title'][:24]}" + (f"   {v:.{int(g.get('digits', 0))}f} {g['units']}" if v is not None else f"   {g['units']}")
            d.button(x0, y0, x1, y0 + rh - s(3), label, col, lambda k=g['key']: self.choose(k), tag=f'pg{r}')
        y0 = H - s(34)
        d.button(x0, y0, (x0 + x1) / 2 - s(2), H - s(4), '▲ UP', CYAN, lambda: self.scroll(-self.ROWS), tag='pup')
        d.button((x0 + x1) / 2 + s(2), y0, x1, H - s(4), '▼ DOWN', CYAN, lambda: self.scroll(self.ROWS), tag='pdn')
        pages = max(1, math.ceil(len(items) / self.ROWS))
        c.create_text((x0 + x1) / 2, s(29), text=f'{len(items)} gauges · page {self.offset // self.ROWS + 1}/{pages}',
                      fill=DIM, font=d.font(6.5))

    def set_cat(self, cat):
        self.cat, self.offset = cat, 0
        self.draw()

    def scroll(self, n):
        self.offset += n
        self.draw()

    def choose(self, key):
        self.dash.picked(self.idx, key)

    def cancel(self):
        self.dash.picker = None
        self.dash.draw()


def main():
    root = tk.Tk()
    root.title('TunerPi Gauges')
    root.configure(bg=NIGHT)
    root.geometry(f'{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0')
    root.overrideredirect(True)
    root.bind('<Escape>', lambda _e: root.destroy())
    try:
        definition = load_project(PROJECT)
    except Exception as exc:                  # show the problem on screen instead of dying silently
        tk.Label(root, text=f'Cannot load TunerStudio project:\n{exc}', bg=NIGHT, fg=PINK, wraplength=440).pack(expand=True)
        root.mainloop()
        return
    Dash(root, Catalog(definition))
    root.mainloop()


if __name__ == '__main__':
    main()
