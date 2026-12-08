"""Theme and default backup preference controls."""

from __future__ import annotations

import logging
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING

import customtkinter as ctk

from safesync.data.settings import Settings
from safesync.ui import style
from safesync.ui.components import (
    BaseView,
    PageHeader,
    friendly_error,
    select_directory,
)
from safesync.utils.paths import get_log_dir, open_directory

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp


class SettingsView(BaseView):
    """Edit persisted appearance and default backup settings."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create the settings page."""
        super().__init__(parent, app)
        PageHeader(
            self,
            "Settings",
            "Set your preferred appearance and defaults for new backup jobs.",
        ).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(style.SPACE_LG, style.SPACE_SM),
        )

        panel = ctk.CTkFrame(self, **style.CARD_STYLE)
        panel.grid(
            row=1,
            column=0,
            sticky="new",
            padx=style.PAGE_PADDING,
            pady=(0, style.SPACE_SM),
        )
        panel.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            panel,
            text="Appearance",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=0,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        self.theme_menu = ctk.CTkOptionMenu(
            panel,
            values=["System", "Light", "Dark"],
            command=self._preview_theme,
            **style.option_menu_style(),
        )
        self.theme_menu.grid(
            row=0,
            column=1,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        self.register_action(self.theme_menu)

        ctk.CTkLabel(
            panel,
            text="Default destination",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=1,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        destination_row = ctk.CTkFrame(panel, fg_color=style.COLOR_TRANSPARENT)
        destination_row.grid(
            row=1,
            column=1,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        destination_row.grid_columnconfigure(0, weight=1)
        self.destination_entry = ctk.CTkEntry(
            destination_row,
            placeholder_text="No default; choose a folder per job",
            **style.entry_style(),
        )
        self.destination_entry.grid(
            row=0, column=0, sticky="ew", padx=(0, style.SPACE_XS)
        )
        self.destination_button = ctk.CTkButton(
            destination_row,
            text="Choose...",
            width=92,
            command=self._choose_destination,
            **style.button_style("secondary"),
        )
        self.destination_button.grid(row=0, column=1)
        style.apply_button_state_style(self.destination_button, "secondary")
        self.register_action(self.destination_entry)
        self.register_action(self.destination_button)

        ctk.CTkLabel(
            panel,
            text="Default retention",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=2,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        self.retention_entry = ctk.CTkEntry(
            panel, width=120, **style.entry_style()
        )
        self.retention_entry.grid(
            row=2,
            column=1,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        self.register_action(self.retention_entry)

        self.compress_var = tk.BooleanVar(value=False)
        self.compress_check = ctk.CTkCheckBox(
            panel,
            text="Compress new snapshots by default",
            variable=self.compress_var,
            **style.checkbox_style(),
        )
        self.compress_check.grid(
            row=3,
            column=1,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, style.CARD_PADDING),
        )
        self.register_action(self.compress_check)

        ctk.CTkLabel(
            panel,
            text="Application logs",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=4,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        log_row = ctk.CTkFrame(panel, fg_color=style.COLOR_TRANSPARENT)
        log_row.grid(
            row=4,
            column=1,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=style.CARD_PADDING,
        )
        log_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            log_row,
            text="Rotating diagnostic logs are stored in the SafeSync data folder.",
            anchor="w",
            justify="left",
            text_color=style.COLOR_TEXT_SECONDARY,
            wraplength=440,
        ).grid(row=0, column=0, sticky="w", padx=(0, style.SPACE_SM))
        self.log_folder_button = ctk.CTkButton(
            log_row,
            text="Open log folder",
            width=140,
            command=self._open_log_folder,
            **style.button_style("secondary"),
        )
        self.log_folder_button.grid(row=0, column=1, sticky="e")
        style.apply_button_state_style(self.log_folder_button, "secondary")
        self.register_action(self.log_folder_button)

        footer = ctk.CTkFrame(self, fg_color=style.COLOR_TRANSPARENT)
        footer.grid(row=2, column=0, sticky="ew", padx=style.PAGE_PADDING)
        footer.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(
            footer,
            text="",
            anchor="w",
            text_color=style.COLOR_TEXT_SECONDARY,
            font=style.FONT_CAPTION,
        )
        self.status.grid(row=0, column=0, sticky="ew")
        self.save_button = ctk.CTkButton(
            footer,
            text="Save settings",
            command=self._save,
            width=160,
            **style.button_style("primary"),
        )
        self.save_button.grid(row=0, column=1, sticky="e")
        style.apply_button_state_style(self.save_button, "primary")
        self.register_action(self.save_button)
        self._load_settings()

    def _load_settings(self) -> None:
        settings = self.app.service.get_settings()
        self.theme_menu.set(settings.theme.title())
        self._preview_theme(settings.theme.title())
        self.destination_entry.delete(0, "end")
        if settings.default_destination is not None:
            self.destination_entry.insert(0, str(settings.default_destination))
        self.retention_entry.delete(0, "end")
        self.retention_entry.insert(0, str(settings.default_retention_count))
        self.compress_var.set(settings.default_compress)

    def _preview_theme(self, theme: str) -> None:
        ctk.set_appearance_mode(theme.lower())
        self.app._update_navigation(self.app._current_view_name)

    def _choose_destination(self) -> None:
        path = select_directory(self, "Choose the default backup destination")
        if path is not None:
            self.destination_entry.delete(0, "end")
            self.destination_entry.insert(0, str(path))

    def _open_log_folder(self) -> None:
        try:
            log_directory = get_log_dir()
            log_directory.mkdir(parents=True, exist_ok=True)
            open_directory(log_directory)
        except OSError as error:
            logging.getLogger("safesync").exception(
                "Could not open the SafeSync log folder"
            )
            messagebox.showerror(
                "Could not open log folder",
                friendly_error(error),
                parent=self,
            )

    def _save(self) -> None:
        try:
            retention = int(self.retention_entry.get())
            if retention < 1:
                raise ValueError
        except ValueError:
            self.status.configure(
                text="Default retention must be a whole number of at least 1.",
                text_color=style.COLOR_DANGER_TEXT,
            )
            return
        destination_text = self.destination_entry.get().strip()
        settings = Settings(
            theme=self.theme_menu.get().lower(),
            default_destination=(
                Path(destination_text).expanduser() if destination_text else None
            ),
            default_retention_count=retention,
            default_compress=self.compress_var.get(),
        )
        service = self.app.service
        self.app.run_task(
            "Saving settings",
            lambda _progress, _token: service.save_settings(settings),
            lambda _result: self.status.configure(
                text="Settings saved.",
                text_color=style.COLOR_SUCCESS_TEXT,
            ),
        )
