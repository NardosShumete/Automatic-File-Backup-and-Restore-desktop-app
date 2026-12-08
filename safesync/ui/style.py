"""Shared visual tokens and widget styles for the SafeSync interface."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from typing import Any

import customtkinter as ctk

SIDEBAR_WIDTH = 240
MIN_WINDOW_WIDTH = 1024
MIN_WINDOW_HEIGHT = 700

SPACE_XS = 8
SPACE_SM = 16
SPACE_MD = 24
SPACE_LG = 32
SPACE_XL = 40
SPACE_2XL = 48
PAGE_PADDING = SPACE_MD
SECTION_GAP = SPACE_MD
CARD_PADDING = SPACE_MD

RADIUS_CONTROL = 8
RADIUS_CARD = 16
RADIUS_LARGE = 20

FONT_FALLBACKS = ("Segoe UI", "Arial", "Liberation Sans", "DejaVu Sans")
FONT_FAMILY = "TkDefaultFont"
TYPE_SCALE = {"title": 28, "heading": 18, "body": 14, "caption": 12}
FONT_TITLE = (FONT_FAMILY, TYPE_SCALE["title"], "bold")
FONT_HEADING = (FONT_FAMILY, TYPE_SCALE["heading"], "bold")
FONT_BODY = (FONT_FAMILY, TYPE_SCALE["body"])
FONT_CAPTION = (FONT_FAMILY, TYPE_SCALE["caption"])

COLOR_APP_BACKGROUND = ("#F8FAFC", "#0F172A")
COLOR_SIDEBAR = ("#F1F5F9", "#0B1220")
COLOR_CARD = ("#FFFFFF", "#1E293B")
COLOR_BORDER = ("#E2E8F0", "#334155")
COLOR_TEXT_PRIMARY = ("#0F172A", "#F1F5F9")
COLOR_TEXT_SECONDARY = ("#475569", "#94A3B8")
COLOR_PRIMARY = ("#2563EB", "#2563EB")
COLOR_PRIMARY_HOVER = ("#1D4ED8", "#3B82F6")
COLOR_SUCCESS = ("#16A34A", "#22C55E")
COLOR_WARNING = ("#D97706", "#F59E0B")
COLOR_DANGER = ("#DC2626", "#EF4444")
COLOR_DANGER_HOVER = ("#B91C1C", "#F87171")

COLOR_SUCCESS_TEXT = ("#15803D", "#4ADE80")
COLOR_WARNING_TEXT = ("#92400E", "#FBBF24")
COLOR_DANGER_TEXT = ("#B91C1C", "#F87171")
COLOR_DISABLED_BACKGROUND = ("#CBD5E1", "#334155")
COLOR_DISABLED_TEXT = ("#334155", "#CBD5E1")
COLOR_FOCUS = ("#0F172A", "#F1F5F9")
COLOR_HOVER = ("#E2E8F0", "#334155")
COLOR_TRANSPARENT = "transparent"
COLOR_ON_PRIMARY = ("#FFFFFF", "#FFFFFF")
COLOR_DANGER_ON_BACKGROUND = ("#FFFFFF", "#0F172A")
COLOR_NONE = ""

CARD_STYLE = {
    "corner_radius": RADIUS_CARD,
    "fg_color": COLOR_CARD,
    "border_width": 1,
    "border_color": COLOR_BORDER,
}

BUTTON_HEIGHT = 40
BUTTON_HEIGHT_PRIMARY = 48
BUTTON_STYLES = {
    "primary": {
        "height": BUTTON_HEIGHT_PRIMARY,
        "corner_radius": RADIUS_CONTROL,
        "fg_color": COLOR_PRIMARY,
        "hover_color": COLOR_PRIMARY_HOVER,
        "text_color": COLOR_ON_PRIMARY,
        "text_color_disabled": COLOR_DISABLED_TEXT,
    },
    "secondary": {
        "height": BUTTON_HEIGHT,
        "corner_radius": RADIUS_CONTROL,
        "fg_color": COLOR_CARD,
        "hover_color": COLOR_HOVER,
        "text_color": COLOR_TEXT_PRIMARY,
        "text_color_disabled": COLOR_DISABLED_TEXT,
        "border_width": 1,
        "border_color": COLOR_BORDER,
    },
    "danger": {
        "height": BUTTON_HEIGHT,
        "corner_radius": RADIUS_CONTROL,
        "fg_color": COLOR_DANGER,
        "hover_color": COLOR_DANGER_HOVER,
        "text_color": COLOR_DANGER_ON_BACKGROUND,
        "text_color_disabled": COLOR_DISABLED_TEXT,
    },
    "navigation": {
        "height": 48,
        "corner_radius": RADIUS_CONTROL,
        "fg_color": COLOR_TRANSPARENT,
        "hover_color": COLOR_HOVER,
        "text_color": COLOR_TEXT_PRIMARY,
        "text_color_disabled": COLOR_DISABLED_TEXT,
        "anchor": "w",
    },
}


def entry_style() -> dict[str, Any]:
    return {
        "fg_color": COLOR_CARD,
        "border_color": COLOR_BORDER,
        "text_color": COLOR_TEXT_PRIMARY,
        "placeholder_text_color": COLOR_TEXT_SECONDARY,
        "corner_radius": RADIUS_CONTROL,
    }


def option_menu_style() -> dict[str, Any]:
    return {
        "fg_color": COLOR_CARD,
        "button_color": COLOR_BORDER,
        "button_hover_color": COLOR_HOVER,
        "text_color": COLOR_TEXT_PRIMARY,
        "text_color_disabled": COLOR_DISABLED_TEXT,
        "dropdown_fg_color": COLOR_CARD,
        "dropdown_text_color": COLOR_TEXT_PRIMARY,
        "dropdown_hover_color": COLOR_HOVER,
        "corner_radius": RADIUS_CONTROL,
    }


def checkbox_style() -> dict[str, Any]:
    return {
        "fg_color": COLOR_PRIMARY,
        "hover_color": COLOR_PRIMARY_HOVER,
        "border_color": COLOR_TEXT_SECONDARY,
        "checkmark_color": COLOR_ON_PRIMARY,
        "text_color": COLOR_TEXT_PRIMARY,
        "text_color_disabled": COLOR_DISABLED_TEXT,
        "corner_radius": RADIUS_CONTROL,
    }


def scrollable_card_style() -> dict[str, Any]:
    return {
        **CARD_STYLE,
        "scrollbar_fg_color": COLOR_CARD,
        "scrollbar_button_color": COLOR_BORDER,
        "scrollbar_button_hover_color": COLOR_TEXT_SECONDARY,
    }


def configure_fonts(root: Any) -> None:
    global FONT_FAMILY, FONT_TITLE, FONT_HEADING, FONT_BODY, FONT_CAPTION

    try:
        system_family = str(
            tkfont.nametofont("TkDefaultFont", root=root).actual("family")
        )
        available = {family.casefold(): family for family in tkfont.families(root)}
    except tk.TclError:
        return
    for candidate in (system_family, *FONT_FALLBACKS):
        if candidate.casefold() in available:
            FONT_FAMILY = available[candidate.casefold()]
            break
    FONT_TITLE = (FONT_FAMILY, TYPE_SCALE["title"], "bold")
    FONT_HEADING = (FONT_FAMILY, TYPE_SCALE["heading"], "bold")
    FONT_BODY = (FONT_FAMILY, TYPE_SCALE["body"])
    FONT_CAPTION = (FONT_FAMILY, TYPE_SCALE["caption"])


def color_for_mode(color: Any) -> str:
    if not isinstance(color, tuple):
        return color
    return color[1] if ctk.get_appearance_mode().lower() == "dark" else color[0]


def button_style(kind: str) -> dict[str, Any]:
    return dict(BUTTON_STYLES[kind])


def apply_button_state_style(widget: Any, kind: str) -> None:
    widget._safesync_button_kind = kind
    widget.configure(**button_style(kind))
    if not getattr(widget, "_safesync_button_state_bound", False):
        widget.bind(
            "<Enter>",
            lambda _event, target=widget: _set_button_hover_text(target),
            add="+",
        )
        widget.bind(
            "<Leave>",
            lambda _event, target=widget: _reset_button_text(target),
            add="+",
        )
        widget._safesync_button_state_bound = True
    if widget.cget("state") == "disabled":
        set_button_state(widget, "disabled")


def set_button_state(widget: Any, state: str) -> None:
    widget.configure(state=state)
    if state == "disabled":
        widget.configure(
            fg_color=COLOR_DISABLED_BACKGROUND,
            hover_color=COLOR_DISABLED_BACKGROUND,
            text_color=COLOR_DISABLED_TEXT,
            text_color_disabled=COLOR_DISABLED_TEXT,
            hover=False,
        )
    else:
        current_style = button_style(widget._safesync_button_kind)
        widget.configure(
            fg_color=current_style["fg_color"],
            hover_color=current_style["hover_color"],
            text_color=current_style["text_color"],
            hover=True,
        )


def _set_button_hover_text(widget: Any) -> None:
    if (
        widget.cget("state") != "disabled"
        and widget._safesync_button_kind == "primary"
        and ctk.get_appearance_mode().lower() == "dark"
    ):
        widget.configure(text_color=COLOR_TEXT_PRIMARY[0])


def _reset_button_text(widget: Any) -> None:
    if widget.cget("state") != "disabled":
        widget.configure(text_color=button_style(widget._safesync_button_kind)["text_color"])
