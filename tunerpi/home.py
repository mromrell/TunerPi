#!/usr/bin/env python3
"""Touch-first launcher for the BMW TunerPi display.

Neon-sunset "Miami '86" home screen for a teal 1989 325i four-door.
All artwork is drawn with Tk canvas primitives so it works offline in the
car and needs no image files.  Animation pauses automatically whenever the
launcher is hidden (Android Auto / TunerStudio in front) or the logs view is
open, so it never competes with TunerStudio's logging.

Environment:
  TUNERPI_FPS=0     disable animation (static art)
  TUNERPI_FPS=15    animation frame rate (default 15)
"""
import glob
import math
import os
import random
import subprocess
import tkinter as tk

# ---------------------------------------------------------------- palette
NIGHT = '#0b0221'
PANEL = '#170833'
PINK = '#ff2a6d'
HOTPINK = '#ff5fa2'
CYAN = '#05d9e8'
TEAL = '#1aa39a'
TEAL_HI = '#5fe3d4'
TEAL_LO = '#0d6b65'
PURPLE = '#b967ff'
ORANGE = '#ff9a3c'
SUNYEL = '#ffe66d'
TEXT = '#f6eaff'
MUTED = '#b9a6d9'
MINT = '#7de3bb'
SILHOUETTE = '#14031f'

LOG_DIR = '/home/tuner/TunerStudioProjects/1989_BMW_325i_MicroSquirt/DataLogs'

try:
    FPS = max(0, min(30, int(os.environ.get('TUNERPI_FPS', '15'))))
except ValueError:
    FPS = 15


def mix(c1, c2, t):
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gradient(stops, t):
    """stops: [(pos, color), ...] sorted by pos."""
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if t <= p1:
            return mix(c0, c1, (t - p0) / max(1e-6, p1 - p0))
    return stops[-1][1]


# ---------------------------------------------------------------- behaviour
def run(mode):
    if mode == 'logs':
        show_logs()
        return
    busy = BUSY_TEXT.get(mode)
    if busy:
        show_busy(busy, {'stop-android-auto': 4, 'android-auto': 60}.get(mode, 14),
                  '^Crankshaft Slim UI - AndroidAuto$' if mode == 'android-auto' else None)   # instant feedback until the next screen is up
    subprocess.Popen(['/usr/local/bin/tunerpi-mode', mode], start_new_session=True)


BUSY_TEXT = {'android-auto': 'STARTING ANDROID AUTO', 'stop-android-auto': 'EXITING ANDROID AUTO',
             'gauges': 'OPENING GAUGES', 'tunerstudio': 'OPENING TUNERSTUDIO'}
busy_items = []


def clear_busy():
    for item in busy_items:
        canvas.delete(item)
    del busy_items[:]


def show_busy(text, seconds=14, until_window=None):
    clear_busy()
    x0, y0, x1, y1 = W * 0.07, H * 0.30, W * 0.93, H * 0.62
    cy = (y0 + y1) / 2
    busy_items.append(canvas.create_rectangle(x0 - sx(3), y0 - sx(3), x1 + sx(3), y1 + sx(3),
                                              outline=mix(CYAN, NIGHT, 0.55), width=max(2, int(sx(3)))))
    busy_items.append(canvas.create_rectangle(x0, y0, x1, y1, fill=PANEL, outline=CYAN, width=max(2, int(sx(2)))))
    busy_items.append(canvas.create_text(W / 2, cy - sx(10), text=text, fill=CYAN, font=font(14, 'bold italic')))
    dots = canvas.create_text(W / 2, cy + sx(16), text='', fill=HOTPINK, font=font(12, 'bold'))
    busy_items.append(dots)
    steps = int(seconds * 3)

    def step(n):
        if dots not in busy_items:
            return                             # cleared meanwhile
        if n >= steps:
            clear_busy()
            return
        if until_window and n >= 6 and n % 3 == 0 and command("xdotool", "search", "--name", until_window):
            root.after(900, clear_busy)          # the target screen is up; let it take over
            return
        canvas.itemconfig(dots, text='●' * (n % 4 + 1) + '○' * (3 - n % 4))
        root.after(330, lambda: step(n + 1))
    step(0)


def command(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=2).strip()
    except Exception:
        return ''


root = tk.Tk()
root.title('TunerPi')
root.configure(bg=NIGHT)
root.attributes('-fullscreen', True)
# The SPI framebuffer X server intentionally has no window manager.  Tk's
# fullscreen hint alone is therefore ignored; pin the dashboard to the exact
# physical framebuffer dimensions as well.
root.geometry(f'{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0')
root.overrideredirect(True)
root.bind('<Escape>', lambda _event: root.attributes('-fullscreen', False))

W, H = root.winfo_screenwidth(), root.winfo_screenheight()
compact = W <= 800 or H <= 500
S = min(W / 480.0, H / 320.0)          # artwork is authored at 480x320


def sx(v):
    return v * S


def font(size, style='bold'):
    return ('DejaVu Sans', max(6, int(round(size * S))), style)


canvas = tk.Canvas(root, width=W, height=H, bg=NIGHT, highlightthickness=0, bd=0)
canvas.pack(fill='both', expand=True)

HORIZON = sx(168)
CX = W / 2.0

# ---------------------------------------------------------------- sky
SKY = [(0.0, '#12002b'), (0.45, '#4a0a5e'), (0.75, '#c2185b'), (0.92, '#ff6f61'), (1.0, ORANGE)]
band = max(2, int(sx(3)))
for y in range(0, int(HORIZON) + band, band):
    canvas.create_rectangle(0, y, W, y + band, fill=gradient(SKY, y / HORIZON), width=0)

rng = random.Random(1989)
stars = []
for _ in range(34):
    x, y = rng.uniform(0, W), rng.uniform(0, HORIZON * 0.45)
    r = rng.choice((0.6, 0.8, 1.1)) * S
    stars.append(canvas.create_oval(x - r, y - r, x + r, y + r, fill='#ffffff', width=0))

# ---------------------------------------------------------------- retro sun
SUN_X, SUN_R = W - sx(132), sx(64)
sun_top = HORIZON - SUN_R
for y in range(int(sun_top), int(HORIZON)):
    dy = y - HORIZON + 0.0
    half = math.sqrt(max(0.0, SUN_R * SUN_R - dy * dy))
    t = (y - sun_top) / SUN_R                 # 0 top .. 1 horizon
    # widening horizontal cut-outs across the lower half of the sun
    if t > 0.45:
        k = (t - 0.45) / 0.55
        period = sx(9)
        gap = 1.0 + k * sx(4.5)
        if (y - sun_top) % period < gap:
            continue
    canvas.create_line(SUN_X - half, y, SUN_X + half, y, fill=gradient([(0, SUNYEL), (0.55, ORANGE), (1, PINK)], t))

# ---------------------------------------------------------------- ground + neon grid
canvas.create_rectangle(0, HORIZON, W, H, fill=NIGHT, width=0)
for i in range(-14, 15):
    xb = CX + i * sx(46)
    canvas.create_line(CX + i * sx(3), HORIZON, xb, H, fill=mix('#3b0f63', CYAN, 0.45), width=1)
GRID_N = 11
grid_lines = [canvas.create_line(0, HORIZON, W, HORIZON, fill=CYAN) for _ in range(GRID_N)]
canvas.create_line(0, HORIZON, W, HORIZON, fill=HOTPINK, width=max(1, int(sx(2))))
canvas.create_line(0, HORIZON + sx(2), W, HORIZON + sx(2), fill='#7a1f6e', width=1)


def place_grid(phase):
    for k, item in enumerate(grid_lines):
        d = ((k + phase) % GRID_N) / GRID_N
        y = HORIZON + (H - HORIZON) * d ** 2.1
        canvas.coords(item, 0, y, W, y)
        canvas.itemconfig(item, fill=mix('#2a0a4a', CYAN, d * 1.3), width=1 if d < 0.55 else 2)


place_grid(0.0)

# ---------------------------------------------------------------- palms
def frond(cx, cy, angle, length, droop, width):
    """A drooping, tapering palm leaf as a polygon (angle in radians, 0 = right)."""
    pts_top, pts_bot = [], []
    steps = 10
    for i in range(steps + 1):
        u = i / float(steps)
        a = angle - droop * u * u                    # leaf bends further down toward the tip
        x = cx + math.cos(angle) * length * u
        y = cy - math.sin(angle) * length * u + abs(math.cos(angle)) * droop * length * 0.55 * u * u
        w = width * math.sin(math.pi * min(1.0, u * 1.15)) * (1.0 - 0.6 * u)
        nx, ny = -math.sin(a), -math.cos(a)
        pts_top.append((x + nx * w, y + ny * w))
        pts_bot.append((x - nx * w, y - ny * w))
    pts = pts_top + pts_bot[::-1]
    return [c for p in pts for c in p]


class Palm:
    ANGLES = (3.3, 2.75, 2.2, 1.75, 1.35, 0.9, 0.4, -0.15)

    def __init__(self, base_x, base_y, height, lean, scale):
        self.scale = scale
        segs = 10
        left, right = [], []
        for i in range(segs + 1):
            u = i / segs
            x = base_x + lean * u * u * height
            y = base_y - u * height
            w = sx(5.5) * scale * (1.0 - 0.55 * u)
            left.append((x - w, y))
            right.append((x + w, y))
        self.crown = (left[-1][0] + right[-1][0]) / 2, left[-1][1]
        canvas.create_polygon(*[c for p in left + right[::-1] for c in p], fill=SILHOUETTE, outline=SILHOUETTE)
        self.items = [canvas.create_polygon(0, 0, 0, 0, 0, 0, fill=SILHOUETTE, outline=SILHOUETTE)
                      for _ in self.ANGLES]
        cx, cy = self.crown
        canvas.create_oval(cx - sx(5) * scale, cy - sx(4) * scale, cx + sx(5) * scale, cy + sx(4) * scale,
                           fill=SILHOUETTE, width=0)
        self.sway(0.0)

    def sway(self, t):
        cx, cy = self.crown
        for i, (item, a) in enumerate(zip(self.items, self.ANGLES)):
            wobble = 0.05 * math.sin(t * 1.3 + i * 0.7)
            canvas.coords(item, *frond(cx, cy, a + wobble, sx(50) * self.scale, 0.9, sx(6) * self.scale))


palms = [
    Palm(W - sx(36), HORIZON + sx(6), sx(118), -0.25, 0.95),
    Palm(W - sx(92), HORIZON + sx(4), sx(80), 0.2, 0.65),
]

# ---------------------------------------------------------------- teal E30 four-door
CAR_X, CAR_Y, CAR_S = sx(18), sx(246), S * 1.0       # baseline = tyre contact


def cp(x, y):
    return CAR_X + x * CAR_S, CAR_Y + y * CAR_S


def arch(cx, start_x, end_x, r, cy=-17):
    pts = []
    a0 = math.acos(max(-1, min(1, (start_x - cx) / r)))
    a1 = math.acos(max(-1, min(1, (end_x - cx) / r)))
    for i in range(13):
        a = a0 + (a1 - a0) * i / 12
        pts.append((cx + math.cos(a) * r, cy - math.sin(a) * r))
    return pts


REAR_WX, FRONT_WX, WR = 52.0, 184.0, 17.0
body = [(4, -13), (2, -21), (5, -25), (7, -40), (52, -43), (72, -65), (139, -66), (163, -44),
        (220, -38), (228, -34), (226, -24), (230, -20), (228, -12), (205, -12)]
body += arch(FRONT_WX, 205, 163, 21)
body += [(163, -12), (73, -12)]
body += arch(REAR_WX, 73, 31, 21)
body += [(31, -12)]

canvas.create_oval(*cp(-6, -4), *cp(238, 7), fill='#05010f', width=0)                    # shadow
underglow = canvas.create_line(*cp(14, -3), *cp(222, -3), fill=CYAN, width=max(2, int(sx(3))))
canvas.create_polygon(*[c for p in body for c in cp(*p)], fill=TEAL, outline=TEAL_LO, width=1)
# lower-body shade below the side molding
canvas.create_polygon(*[c for p in [(5, -24), (226, -24), (228, -13), (205, -13)] + arch(FRONT_WX, 205, 163, 21)
                        + [(163, -13), (73, -13)] + arch(REAR_WX, 73, 31, 21) + [(31, -13), (4, -14)]
                        for c in cp(*p)], fill=TEAL_LO, outline='')
# shoulder highlight + E30 waist crease
canvas.create_line(*cp(8, -39), *cp(52, -42), *cp(163, -43), *cp(219, -37), fill=TEAL_HI, width=max(1, int(sx(1.5))))
canvas.create_line(*cp(6, -33), *cp(227, -30), fill=mix(TEAL, '#ffffff', 0.25), width=1)
# black side molding / bumpers
canvas.create_line(*cp(6, -24), *cp(227, -24), fill='#111111', width=max(2, int(sx(2.5))))
canvas.create_polygon(*cp(1, -22), *cp(7, -22), *cp(7, -12), *cp(3, -12), fill='#1a1a1a', outline='')
canvas.create_polygon(*cp(222, -22), *cp(231, -21), *cp(229, -12), *cp(222, -12), fill='#1a1a1a', outline='')
# greenhouse: rear door glass + front door glass, chrome trim
glass = [(57, -45), (75, -62), (136, -63), (157, -45)]
canvas.create_polygon(*[c for p in glass for c in cp(*p)], fill='#c9d6e3', outline='')
rear_glass = [(60, -46.5), (76.5, -61), (104, -61.5), (104, -46.5)]
front_glass = [(110, -46.5), (110, -61.5), (135, -61.5), (154, -46.5)]
for g in (rear_glass, front_glass):
    canvas.create_polygon(*[c for p in g for c in cp(*p)], fill='#1d0b38', outline='')
# sunset reflection streaks in the glass
canvas.create_line(*cp(80, -48), *cp(92, -60), fill='#7b2c7a', width=max(2, int(sx(3))))
canvas.create_line(*cp(122, -48), *cp(132, -60), fill='#7b2c7a', width=max(2, int(sx(3))))
canvas.create_line(*cp(127, -48), *cp(134, -56), fill='#a3417f', width=1)
# door shut lines (four-door), handles, mirror
for line in (((107, -45), (107, -14)), ((159, -44), (161, -24)), ((61, -44), (60, -29))):
    canvas.create_line(*cp(*line[0]), *cp(*line[1]), fill=TEAL_LO, width=1)
for hx in (95, 146):
    canvas.create_line(*cp(hx, -36), *cp(hx + 7, -36), fill='#d8e6f0', width=max(1, int(sx(1.5))))
canvas.create_polygon(*cp(152, -45), *cp(160, -51), *cp(162, -45), fill='#111111', outline='')
# lamps
canvas.create_rectangle(*cp(2, -38), *cp(8, -28), fill='#ff2448', outline='')
canvas.create_rectangle(*cp(2, -28), *cp(8, -26), fill=ORANGE, outline='')
canvas.create_rectangle(*cp(224, -33), *cp(228.5, -27), fill='#fff6d6', outline='')
canvas.create_rectangle(*cp(222, -27), *cp(227, -25), fill=ORANGE, outline='')

wheels = []
for wx in (REAR_WX, FRONT_WX):
    canvas.create_oval(*cp(wx - WR, -17 - WR), *cp(wx + WR, -17 + WR), fill='#0a0a0a', outline='#222222')
    canvas.create_oval(*cp(wx - 12, -29), *cp(wx + 12, -5), fill='#cfd8e0', outline='#8796a3')
    spokes = [canvas.create_line(0, 0, 0, 0, fill='#7d8b98', width=max(1, int(sx(1.2)))) for _ in range(6)]
    canvas.create_oval(*cp(wx - 3, -20), *cp(wx + 3, -14), fill='#e8eef3', outline='#7d8b98')
    wheels.append((wx, spokes))


def spin(angle):
    r = 11.0
    for wx, spokes in wheels:
        for i, item in enumerate(spokes):
            a = angle + i * math.pi / 6
            canvas.coords(item, *cp(wx + math.cos(a) * r, -17 + math.sin(a) * r),
                          *cp(wx - math.cos(a) * r, -17 - math.sin(a) * r))


spin(0.0)

# ---------------------------------------------------------------- painted art (preferred)
# tunerpi/make_art.py turns the Miami painting into a looping 480x320 frame set.
# When present it replaces the Tk-primitive scene above; otherwise that scene is
# the fallback, so a missing art folder never breaks the launcher.
ART_DIR = os.environ.get('TUNERPI_ART', '/opt/tunerpi/art')
ART_FPS = 8
art_frames = []
if (W, H) == (480, 320):
    try:
        art_frames = [tk.PhotoImage(file=p)
                      for p in sorted(glob.glob(os.path.join(ART_DIR, '480x320', 'home-*.png')))]
    except tk.TclError:
        art_frames = []
art_item = None
if art_frames:
    canvas.delete('all')
    art_item = canvas.create_image(0, 0, image=art_frames[0], anchor='nw')
    stars = []
    underglow = None
    for _ in range(14):                       # a few twinkling stars over the painted sky
        x, y = rng.uniform(W * 0.18, W * 0.80), rng.uniform(2, H * 0.17)
        r = rng.choice((0.6, 0.8, 1.0)) * S
        stars.append(canvas.create_oval(x - r, y - r, x + r, y + r, fill='#ffffff', width=0))

# ---------------------------------------------------------------- title + status
TX, TY = sx(14), sx(10)
for dx, dy, col in ((3, 3, '#3d0435'), (-1, -1, CYAN)):
    canvas.create_text(TX + sx(dx), TY + sx(dy), text='TUNERPI', anchor='nw', font=font(30, 'bold italic'), fill=col)
title = canvas.create_text(TX, TY, text='TUNERPI', anchor='nw', font=font(30, 'bold italic'), fill=PINK)
canvas.create_text(TX + sx(3), TY + sx(44), text='BMW 325i  ·  E30  ·  MICROSQUIRT', anchor='nw',
                   font=font(8.5, 'bold'), fill=CYAN)
canvas.create_line(TX + sx(3), TY + sx(58), TX + sx(206), TY + sx(58), fill=HOTPINK, width=max(1, int(sx(1.5))))
armed = canvas.create_text(TX + sx(3), TY + sx(64), text='● ECU LOGGING ARMED', anchor='nw', font=font(7.5), fill=MINT)
status = canvas.create_text(TX + sx(3), TY + sx(78), text='', anchor='nw', font=font(7, 'bold'), fill=MUTED)


def update_connection():
    wifi = command('nmcli', '-t', '-f', 'ACTIVE,SSID,SIGNAL', 'device', 'wifi', 'list')
    active = next((line.split(':', 2) for line in wifi.splitlines() if line.startswith('yes:')), None)
    ip = command('nmcli', '-g', 'IP4.ADDRESS', 'device', 'show', 'wlan0').splitlines()
    wifi_text = 'WI-FI OFFLINE'
    if active:
        wifi_text = f'WI-FI {active[1]} {active[2]}%'
    if ip:
        wifi_text += f'  {ip[0].split("/")[0]}'
    bt = command('bluetoothctl', 'show')
    powered = 'Powered: yes' in bt
    discoverable = 'Discoverable: yes' in bt
    bt_text = 'BT READY' if powered and discoverable else 'BT STARTING'
    canvas.itemconfig(status, text=f'{wifi_text}   {bt_text}', fill=MINT if powered and active else ORANGE)
    root.after(2000, update_connection)


# ---------------------------------------------------------------- neon buttons
def neon_button(x0, y0, x1, y1, label, color, action):
    tag = f'btn_{label.replace(" ", "_").replace(chr(10), "_")}'
    canvas.create_rectangle(x0 - sx(2), y0 - sx(2), x1 + sx(2), y1 + sx(2), outline=mix(color, NIGHT, 0.55),
                            width=max(2, int(sx(3))), tags=tag)
    box = canvas.create_rectangle(x0, y0, x1, y1, fill=PANEL, outline=color, width=max(2, int(sx(2))), tags=tag)
    text = canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=label, fill=color, font=font(10.5, 'bold italic'),
                              justify='center', tags=tag)

    def release(_event):
        canvas.itemconfig(box, fill=color)
        canvas.itemconfig(text, fill=NIGHT)

        def restore():
            canvas.itemconfig(box, fill=PANEL)
            canvas.itemconfig(text, fill=color)
        root.after(160, restore)
        root.after(60, action)

    canvas.tag_bind(tag, '<ButtonRelease-1>', release)


buttons = [('GAUGES', PINK, 'gauges'), ('ANDROID\nAUTO', CYAN, 'android-auto'),
           ('LOGS', PURPLE, 'logs'), ('EXIT\nAA', ORANGE, 'stop-android-auto')]
if not compact:
    buttons.insert(3, ('SPLIT\nVIEW', SUNYEL, 'split'))
gap, margin = sx(6), sx(8)
by0, by1 = H - sx(60), H - sx(8)
bw = (W - 2 * margin - gap * (len(buttons) - 1)) / len(buttons)
for i, (label, color, mode) in enumerate(buttons):
    x0 = margin + i * (bw + gap)
    neon_button(x0, by0, x0 + bw, by1, label, color, lambda m=mode: run(m))

# ---------------------------------------------------------------- logs view
logs_view = None


def show_home():
    global logs_view
    if logs_view is not None:
        logs_view.destroy()
        logs_view = None
    canvas.pack(fill='both', expand=True)


def log_files():
    return sorted((p for p in glob.glob(os.path.join(LOG_DIR, '*')) if os.path.isfile(p)),
                  key=os.path.getmtime, reverse=True)


def nav_button(parent, label, color, action):
    return tk.Button(parent, text=label, font=('DejaVu Sans', 10, 'bold italic'), bg=PANEL, fg=color,
                     activebackground=color, activeforeground=NIGHT, highlightbackground=color,
                     highlightthickness=2, relief='flat', command=action)


def show_log(path):
    for child in logs_view.winfo_children():
        child.destroy()
    nav = tk.Frame(logs_view, bg=NIGHT)
    nav.pack(fill='x', padx=8, pady=6)
    nav_button(nav, '← MENU', PINK, show_home).pack(side='left')
    nav_button(nav, '← LOGS', PURPLE, show_logs).pack(side='left', padx=6)
    tk.Label(nav, text=os.path.basename(path), font=('DejaVu Sans', 9, 'bold'), bg=NIGHT, fg=CYAN).pack(side='left', padx=4)
    text = tk.Text(logs_view, bg=PANEL, fg=TEXT, insertbackground=TEXT, relief='flat', wrap='none',
                   font=('DejaVu Sans Mono', 8 if compact else 10))
    scroll = tk.Scrollbar(logs_view, command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    scroll.pack(side='right', fill='y', pady=(0, 6))
    text.pack(fill='both', expand=True, padx=8, pady=(0, 6))
    try:
        with open(path, 'r', errors='replace') as source:
            lines = source.readlines()[-400:]
        text.insert('1.0', ''.join(lines) or '(empty log)')
    except Exception as exc:
        text.insert('1.0', f'Unable to read log: {exc}')
    text.configure(state='disabled')


def show_logs():
    global logs_view
    canvas.pack_forget()
    if logs_view is not None:
        logs_view.destroy()
    logs_view = tk.Frame(root, bg=NIGHT)
    logs_view.pack(fill='both', expand=True)
    nav = tk.Frame(logs_view, bg=NIGHT)
    nav.pack(fill='x', padx=8, pady=6)
    nav_button(nav, '← MENU', PINK, show_home).pack(side='left')
    tk.Label(nav, text='ECU LOGS', font=('DejaVu Sans', 14 if compact else 20, 'bold italic'), bg=NIGHT,
             fg=PINK).pack(side='left', padx=10)
    files = log_files()
    listing = tk.Frame(logs_view, bg=NIGHT)
    listing.pack(fill='both', expand=True, padx=8, pady=(0, 8))
    if not files:
        tk.Label(listing, text='No ECU logs yet. Logging will add files here automatically.', bg=NIGHT, fg=MUTED,
                 font=('DejaVu Sans', 10), wraplength=430).pack(expand=True)
        return
    for path in files[:8]:
        label = f'{os.path.basename(path)}  •  {int(os.path.getsize(path) / 1024)} KB'
        tk.Button(listing, text=label, anchor='w', justify='left', font=('DejaVu Sans', 9 if compact else 12, 'bold'),
                  bg=PANEL, fg=TEXT, activebackground=CYAN, activeforeground=NIGHT, relief='flat',
                  command=lambda p=path: show_log(p)).pack(fill='x', pady=2)


def raise_menu(_event=None):
    clear_busy()
    show_home()
    root.deiconify()
    root.lift()
    root.focus_force()


root.bind('<Control-Escape>', raise_menu)
root.bind('<F7>', lambda _event: show_logs())

# ---------------------------------------------------------------- animation
frame_no = 0


def visible():
    try:
        return logs_view is None and root.state() == 'normal'
    except tk.TclError:
        return False


def tick():
    global frame_no
    if not visible():
        root.after(500, tick)                 # idle cheaply while hidden
        return
    frame_no += 1
    t = frame_no / float(FPS)
    if art_frames:
        canvas.itemconfig(art_item, image=art_frames[int(t * ART_FPS) % len(art_frames)])
    else:
        place_grid((t * 0.9) % GRID_N)
        spin(t * 7.0)
        for palm in palms:
            palm.sway(t)
        canvas.itemconfig(underglow, fill=mix(CYAN, PINK, 0.5 + 0.5 * math.sin(t * 1.6)))
    if frame_no % 3 == 0:
        for item in rng.sample(stars, min(3, len(stars))):
            canvas.itemconfig(item, fill=rng.choice(('#ffffff', '#ffd6f0', '#6b4a8f', '#b8f6ff')))
    canvas.itemconfig(title, fill=MUTED if rng.random() < 0.012 else PINK)          # rare neon flicker
    canvas.itemconfig(armed, fill=MINT if int(t * 1.25) % 2 == 0 else mix(MINT, NIGHT, 0.45))
    root.after(int(1000 / FPS), tick)


update_connection()
if FPS:
    root.after(200, tick)
root.mainloop()
