#!/usr/bin/env python3
"""Top-corner navigation tab for the 480x320 TunerPi screen (hamburger + big-button menu)."""
import os
import subprocess
import tkinter as tk

ENV = {**os.environ, 'DISPLAY': ':1'}
BG, BLUE, ORANGE, GREY = '#10151c', '#1f78d1', '#d98922', '#435466'
AA_TITLE = '^Crankshaft Slim UI - AndroidAuto$'

root = tk.Tk()
root.overrideredirect(True)
root.attributes('-topmost', True)
root.configure(bg=BLUE)
root.geometry('72x34+408+0')
panel = None
filler = None
topbar = None


def xdo(*args):
    return subprocess.run(['xdotool', *args], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout


def close_panel():
    global panel
    if panel is not None:
        panel.destroy()
        panel = None


def mode(name):
    subprocess.Popen(['sudo', '/usr/local/bin/tunerpi-mode', name])
    close_panel()


def dashboard(logs=False):
    subprocess.Popen(['sudo', '/usr/local/bin/tunerpi-mode', 'menu'])
    root.after(750, lambda: xdo('search', '--name', '^TunerPi$', 'windowraise'))
    root.after(900, lambda: xdo('key', '--clearmodifiers', 'ctrl+Escape'))
    if logs:
        root.after(1200, lambda: xdo('key', '--clearmodifiers', 'F7'))
    close_panel()


def aa_settings():
    """Open the Android Auto UI settings (its gear is hidden under this tab)."""
    close_panel()
    if not xdo('search', '--name', AA_TITLE).strip():
        return
    root.withdraw()
    root.after(250, lambda: xdo('mousemove', '456', '14', 'click', '1'))
    root.after(900, root.deiconify)


def toggle():
    global panel
    if panel is not None:
        close_panel()
        return
    panel = tk.Toplevel(root)
    panel.overrideredirect(True)
    panel.attributes('-topmost', True)
    panel.configure(bg=BG)
    panel.geometry('230x248+250+36')
    for label, command, color in (
        ('DASHBOARD', lambda: dashboard(False), BLUE),
        ('GAUGES', lambda: mode('gauges'), ORANGE),
        ('ANDROID AUTO', lambda: mode('android-auto'), BLUE),
        ('AA SETTINGS', aa_settings, GREY),
        ('LOGS', lambda: dashboard(True), GREY),
    ):
        tk.Button(panel, text=label, command=command, font=('DejaVu Sans', 12, 'bold'), bg=color, fg='white',
                  activebackground=color, relief='flat').pack(fill='x', padx=6, pady=3, ipady=6)


tk.Button(root, text='☰', command=toggle, font=('DejaVu Sans', 18, 'bold'), bg=BLUE, fg='white',
          activebackground=BLUE, relief='flat').pack(fill='both', expand=True)


def keep_visible():
    global filler, topbar
    aa_up = bool(xdo('search', '--name', AA_TITLE).strip())
    if aa_up and filler is None:
        # The projection window is 541x325 at (-29,-4); its picture ends at y=314.
        filler = tk.Toplevel(root)
        filler.overrideredirect(True)
        filler.configure(bg='black')
        filler.geometry('480x6+0+314')
        # Dark title bar over the projection window's own banner.
        topbar = tk.Toplevel(root)
        topbar.overrideredirect(True)
        topbar.configure(bg=BG)
        topbar.geometry('408x34+0+0')
        tk.Label(topbar, text='ANDROID AUTO', bg=BG, fg='#7fd8e8', font=('DejaVu Sans', 11, 'bold')).pack(expand=True)
    elif not aa_up and filler is not None:
        filler.destroy()
        filler = None
        topbar.destroy()
        topbar = None
    if filler is not None:
        filler.lift()
        topbar.lift()
    root.lift()
    if panel is not None:
        panel.lift()
    root.after(1000, keep_visible)


keep_visible()
root.mainloop()
