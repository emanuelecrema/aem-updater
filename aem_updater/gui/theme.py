"""Shared look & feel for the CustomTkinter + ttk widgets."""

from __future__ import annotations

from tkinter import ttk

import customtkinter as ctk

TREEVIEW_STYLE = "Aem.Treeview"

MUTED_TEXT = ("#475569", "#cbd5e1")
SECONDARY_BUTTON = {"fg_color": ("#cbd5e1", "#334155"), "text_color": ("#0f172a", "#f8fafc")}

_LIGHT = {
    "background": "#f8fafc",
    "foreground": "#111827",
    "heading_background": "#dbeafe",
    "heading_foreground": "#0f172a",
    "selected_background": "#bfdbfe",
    "selected_foreground": "#0f172a",
}
_DARK = {
    "background": "#1f2937",
    "foreground": "#e5e7eb",
    "heading_background": "#334155",
    "heading_foreground": "#f8fafc",
    "selected_background": "#2563eb",
    "selected_foreground": "#ffffff",
}


def setup_appearance() -> None:
    ctk.set_appearance_mode("system")
    ctk.set_default_color_theme("green")


def style_treeview() -> None:
    """ttk.Treeview is not themed by CustomTkinter: match light/dark mode manually."""
    palette = _DARK if ctk.get_appearance_mode() == "Dark" else _LIGHT
    style = ttk.Style()
    style.theme_use("clam")
    style.configure(
        TREEVIEW_STYLE,
        rowheight=34,
        background=palette["background"],
        fieldbackground=palette["background"],
        foreground=palette["foreground"],
        borderwidth=0,
    )
    style.configure(
        f"{TREEVIEW_STYLE}.Heading",
        font=("TkDefaultFont", 10, "bold"),
        background=palette["heading_background"],
        foreground=palette["heading_foreground"],
        relief="flat",
    )
    style.map(
        TREEVIEW_STYLE,
        background=[("selected", palette["selected_background"])],
        foreground=[("selected", palette["selected_foreground"])],
    )
