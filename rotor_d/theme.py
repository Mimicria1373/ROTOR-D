# ROTOR-D — измерение диаграммы направленности антенн
# Copyright (C) 2026  <Mimicria>
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
import os
import tkinter as tk
import tkinter.ttk as ttk
import tkinter.font as tkfont

COLORS = {
    "bg":     "#14151a",
    "panel":  "#1b1c22",
    "card":   "#21222a",
    "border": "#2e3038",
    "fg":     "#e9eaf0",
    "muted":  "#9aa3b2",
    "accent": "#58a6ff",
    "ok":     "#3fb950",
    "warn":   "#d29922",
    "danger": "#f85149",
}

FONT_FAMILY = "DejaVu Sans"


def apply_theme(root):
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    c = COLORS
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        tkfont.nametofont(name).configure(family=FONT_FAMILY, size=10)

    style.configure(".", background=c["bg"], foreground=c["fg"],
                    font=(FONT_FAMILY, 10))
    style.configure("TFrame", background=c["bg"])
    style.configure("Panel.TFrame", background=c["panel"])
    style.configure("Card.TFrame", background=c["card"])
    style.configure("TLabel", background=c["bg"], foreground=c["fg"])
    style.configure("Panel.TLabel", background=c["panel"])
    style.configure("Card.TLabel", background=c["card"])
    style.configure("Muted.TLabel", background=c["bg"], foreground=c["muted"])
    style.configure("Panel.Muted.TLabel", background=c["panel"], foreground=c["muted"])
    style.configure("Title.TLabel", background=c["bg"], foreground=c["fg"],
                    font=(FONT_FAMILY, 20, "bold"))
    style.configure("H2.TLabel", background=c["bg"], foreground=c["fg"],
                    font=(FONT_FAMILY, 13, "bold"))
    style.configure("Panel.H2.TLabel", background=c["panel"], foreground=c["fg"],
                    font=(FONT_FAMILY, 12, "bold"))
    style.configure("Big.TLabel", background=c["bg"], foreground=c["accent"],
                    font=(FONT_FAMILY, 26, "bold"))

    style.configure("TEntry", fieldbackground=c["card"], foreground=c["fg"],
                    insertcolor=c["fg"], bordercolor=c["border"], borderwidth=1)
    style.map("TEntry", bordercolor=[("focus", c["accent"])])

    style.configure("TCombobox", fieldbackground=c["card"], foreground=c["fg"],
                    background=c["card"], arrowcolor=c["fg"], bordercolor=c["border"])
    style.map("TCombobox", fieldbackground=[("readonly", c["card"])],
              foreground=[("readonly", c["fg"])])

    style.configure("TButton", background=c["card"], foreground=c["fg"],
                    bordercolor=c["border"], focusthickness=0, padding=(12, 7))
    style.map("TButton", background=[("active", c["border"])])

    style.configure("Accent.TButton", background=c["accent"],
                    foreground="#0b1220", borderwidth=0, padding=(14, 8),
                    font=(FONT_FAMILY, 10, "bold"))
    style.map("Accent.TButton",
              background=[("active", "#79b8ff"), ("disabled", c["border"])],
              foreground=[("disabled", c["muted"])])

    style.configure("Danger.TButton", background=c["danger"],
                    foreground="#ffffff", borderwidth=0, padding=(12, 8))
    style.map("Danger.TButton", background=[("active", "#ff7b72")])

    style.configure("TNotebook", background=c["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", background=c["panel"], foreground=c["muted"],
                    padding=(16, 8), borderwidth=0)
    style.map("TNotebook.Tab",
              background=[("selected", c["card"])],
              foreground=[("selected", c["fg"])])

    style.configure("Treeview", background=c["card"], fieldbackground=c["card"],
                    foreground=c["fg"], rowheight=24, borderwidth=0)
    style.configure("Treeview.Heading", background=c["panel"], foreground=c["muted"],
                    relief="flat", padding=(8, 6))
    style.map("Treeview", background=[("selected", c["accent"])],
              foreground=[("selected", "#0b1220")])

    style.configure("Horizontal.TProgressbar", troughcolor=c["card"],
                    background=c["accent"], borderwidth=0, thickness=6)

    style.configure("TSeparator", background=c["border"])

    if _want_touch(root):
        apply_touch(root)


def _want_touch(root):
    """Тач-режим: переменная ROTOR_TOUCH=1/0 или авто (экран <= 700 px по высоте)."""
    v = os.environ.get("ROTOR_TOUCH", "auto").lower()
    if v in ("1", "true", "yes", "on"):
        return True
    if v in ("0", "false", "no", "off"):
        return False
    try:
        return root.winfo_screenheight() <= 700
    except Exception:
        return False


def apply_touch(root):
    """Укрупнение интерфейса для тач-экрана 7–10\". Масштаб — ROTOR_SCALE (по умолч. 1.6)."""
    try:
        scale = float(os.environ.get("ROTOR_SCALE", "1.4"))
    except ValueError:
        scale = 1.4
    root.tk.call("tk", "scaling", scale)

    style = ttk.Style(root)
    style.configure(".", font=(FONT_FAMILY, 12))
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
        tkfont.nametofont(name).configure(size=12)
    style.configure("Title.TLabel", font=(FONT_FAMILY, 22, "bold"))
    style.configure("H2.TLabel", font=(FONT_FAMILY, 15, "bold"))
    style.configure("Panel.H2.TLabel", font=(FONT_FAMILY, 14, "bold"))
    style.configure("Big.TLabel", font=(FONT_FAMILY, 28, "bold"))
    style.configure("TButton", padding=(14, 9))
    style.configure("Accent.TButton", padding=(16, 10),
                    font=(FONT_FAMILY, 12, "bold"))
    style.configure("Danger.TButton", padding=(14, 9))
    style.configure("TNotebook.Tab", padding=(16, 10))
    style.configure("Treeview", rowheight=32)
    style.configure("Treeview.Heading", padding=(10, 8))
    style.configure("Horizontal.TProgressbar", thickness=10)


def mpl_dark():
    """Тёмные rcParams для matplotlib."""
    import matplotlib
    c = COLORS
    matplotlib.rcParams.update({
        "figure.facecolor": c["bg"],
        "axes.facecolor": c["panel"],
        "savefig.facecolor": c["bg"],
        "text.color": c["fg"],
        "axes.labelcolor": c["fg"],
        "axes.edgecolor": c["border"],
        "xtick.color": c["muted"],
        "ytick.color": c["muted"],
        "grid.color": "#3a3d47",
        "grid.alpha": 0.6,
    })
