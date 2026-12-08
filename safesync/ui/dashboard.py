"""Dashboard summary and immediate-backup actions."""

from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import messagebox
from typing import TYPE_CHECKING

import customtkinter as ctk

from safesync.core.scheduler import JobRunResult
from safesync.services.app_service import DashboardSummary
from safesync.ui import style
from safesync.ui.components import (
    BaseView,
    EmptyState,
    PageHeader,
    format_bytes,
    friendly_error_message,
)

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp


class DashboardView(BaseView):
    """Display recent backup status, storage use, and one-click backup."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create the dashboard page."""
        super().__init__(parent, app)
        PageHeader(
            self,
            "Dashboard",
            "A clear view of your backups and recent activity.",
        ).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(style.SPACE_LG, style.SPACE_SM),
        )

        self.cards = ctk.CTkFrame(self, fg_color=style.COLOR_TRANSPARENT)
        self.cards.grid(
            row=1,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(0, style.SECTION_GAP),
        )
        for column in range(3):
            self.cards.grid_columnconfigure(column, weight=1)
        self.last_value = self._make_card(self.cards, 0, "Last backup", "Loading...")
        self.next_value = self._make_card(self.cards, 1, "Next scheduled run", "Loading...")
        self.size_value = self._make_card(self.cards, 2, "Backup storage", "Loading...")

        actions = ctk.CTkFrame(self, fg_color=style.COLOR_TRANSPARENT)
        actions.grid(
            row=2,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(0, style.SECTION_GAP),
        )
        self.job_menu = ctk.CTkOptionMenu(
            actions,
            values=["No backup jobs"],
            width=240,
            **style.option_menu_style(),
        )
        self.job_menu.pack(side="left", padx=(0, style.SPACE_SM))
        self.backup_button = ctk.CTkButton(
            actions,
            text="Back Up Now",
            command=self._backup_now,
            **style.button_style("primary"),
        )
        self.backup_button.pack(side="left")
        style.apply_button_state_style(self.backup_button, "primary")
        self.status = ctk.CTkLabel(
            actions, text="", text_color=style.COLOR_TEXT_SECONDARY
        )
        self.status.pack(side="left", padx=style.SPACE_SM)
        self.register_action(self.job_menu)
        self.register_action(self.backup_button)

        ctk.CTkLabel(
            self,
            text="Recent activity",
            font=style.FONT_HEADING,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=3,
            column=0,
            sticky="w",
            padx=style.PAGE_PADDING,
            pady=(0, style.SPACE_XS),
        )
        self.activity = ctk.CTkScrollableFrame(
            self, **style.scrollable_card_style()
        )
        self.activity.grid(
            row=4,
            column=0,
            sticky="nsew",
            padx=style.PAGE_PADDING,
            pady=(0, style.PAGE_PADDING),
        )
        self.grid_rowconfigure(4, weight=1)
        self._job_ids: dict[str, str] = {}

    @staticmethod
    def _make_card(parent, column: int, title: str, initial_value: str) -> ctk.CTkLabel:
        card = ctk.CTkFrame(parent, **style.CARD_STYLE)
        card.grid(
            row=0,
            column=column,
            sticky="ew",
            padx=(0 if column == 0 else style.SPACE_XS, style.SPACE_XS),
        )
        ctk.CTkLabel(
            card,
            text=title,
            font=style.FONT_CAPTION,
            text_color=style.COLOR_TEXT_SECONDARY,
        ).pack(
            anchor="w",
            padx=style.CARD_PADDING,
            pady=(style.CARD_PADDING, style.SPACE_XS),
        )
        value = ctk.CTkLabel(card, text=initial_value, font=style.FONT_HEADING)
        value.pack(anchor="w", padx=style.CARD_PADDING, pady=(0, style.CARD_PADDING))
        return value

    def refresh(self) -> None:
        self.status.configure(text="")
        service = self.app.service
        self.app.run_task(
            "Updating dashboard",
            lambda _progress, _token: service.get_dashboard_summary(),
            self._show_summary,
        )

    def _show_summary(self, summary: DashboardSummary) -> None:
        if summary.last_snapshot is None:
            last_text = "No backups yet"
        else:
            last_text = (
                f"{summary.last_snapshot.status.title()} | "
                f"{_format_timestamp(summary.last_snapshot.completed_at)}"
            )
        self.last_value.configure(text=last_text)
        self.next_value.configure(
            text="Not scheduled"
            if summary.next_run_at is None
            else summary.next_run_at.astimezone().strftime("%b %d, %H:%M")
        )
        self.size_value.configure(text=format_bytes(summary.total_size_bytes))
        self._job_ids = {
            f"{job.name} | {job.id[:6]}": job.id for job in summary.jobs if job.enabled
        }
        options = list(self._job_ids) or ["No backup jobs"]
        self.job_menu.configure(values=options)
        self.set_action_state(
            self.job_menu, "normal" if self._job_ids else "disabled"
        )
        if options:
            self.job_menu.set(options[0])
        self.set_action_state(
            self.backup_button, "normal" if self._job_ids else "disabled"
        )
        self.backup_button.configure(text="Back Up Now")
        self._render_activity(summary)
        if summary.errors:
            self.status.configure(
                text="Some storage details could not be read. "
                "Open Settings to review the log.",
                text_color=style.COLOR_WARNING_TEXT,
            )

    def _render_activity(self, summary: DashboardSummary) -> None:
        for child in self.activity.winfo_children():
            child.destroy()
        if not summary.recent_activity:
            EmptyState(
                self.activity,
                "No recent activity yet. Create a backup job to get started.",
                "Open Backup Jobs",
                lambda: self.app.show_view("jobs"),
                owner=self,
            ).pack(anchor="w")
            return
        for entry in summary.recent_activity:
            level = entry.level.upper()
            status, marker_color, status_color = (
                ("Failed", style.COLOR_DANGER, style.COLOR_DANGER_TEXT)
                if level == "ERROR"
                else (
                    ("Warning", style.COLOR_WARNING, style.COLOR_WARNING_TEXT)
                    if level == "WARNING"
                    else ("Success", style.COLOR_SUCCESS, style.COLOR_SUCCESS_TEXT)
                )
            )
            row = ctk.CTkFrame(self.activity, fg_color=style.COLOR_TRANSPARENT)
            row.pack(fill="x", padx=style.SPACE_XS, pady=style.SPACE_XS)
            row.grid_columnconfigure(2, weight=1)
            marker = ctk.CTkFrame(
                row,
                width=style.SPACE_XS,
                height=style.SPACE_XS,
                corner_radius=style.RADIUS_CONTROL,
                fg_color=marker_color,
            )
            marker.grid(row=0, column=0, padx=(style.SPACE_XS, style.SPACE_SM))
            marker.grid_propagate(False)
            ctk.CTkLabel(
                row,
                text=status,
                width=72,
                anchor="w",
                font=style.FONT_CAPTION,
                text_color=status_color,
            ).grid(row=0, column=1, padx=(0, style.SPACE_SM), pady=style.SPACE_SM)
            display_message = (
                friendly_error_message(entry.message)
                if entry.level in ("ERROR", "WARNING")
                else entry.message
            )
            ctk.CTkLabel(
                row,
                text=display_message,
                anchor="w",
                justify="left",
                wraplength=680,
                text_color=style.COLOR_TEXT_PRIMARY,
            ).grid(
                row=0,
                column=2,
                sticky="ew",
                padx=(0, style.SPACE_SM),
                pady=style.SPACE_SM,
            )
            ctk.CTkLabel(
                row,
                text=_format_timestamp(entry.timestamp),
                font=style.FONT_CAPTION,
                text_color=style.COLOR_TEXT_SECONDARY,
                anchor="e",
            ).grid(row=0, column=3, sticky="e", padx=style.SPACE_SM)

    def _backup_now(self) -> None:
        job_id = self._job_ids.get(self.job_menu.get())
        if job_id is None:
            self.app.show_view("jobs")
            return
        self.status.configure(text="Backup is running...")
        service = self.app.service
        self.app.run_task(
            "Backing up files",
            lambda progress, token: service.run_backup(
                job_id, progress_callback=progress, cancel_token=token
            ),
            self._backup_finished,
        )

    def _backup_finished(self, result: JobRunResult) -> None:
        if result.errors:
            self.status.configure(
                text="Backup finished with warnings. See the log for details.",
                text_color=style.COLOR_WARNING_TEXT,
            )
            messagebox.showwarning(
                "Backup needs attention",
                friendly_error_message(result.errors[0]),
                parent=self,
            )
        elif result.backups and all(item.snapshot_path is not None for item in result.backups):
            self.status.configure(
                text="Backup completed successfully.",
                text_color=style.COLOR_SUCCESS_TEXT,
            )
        else:
            self.status.configure(
                text="Backup was cancelled or could not complete.",
                text_color=style.COLOR_WARNING_TEXT,
            )
        self.refresh()


def _format_timestamp(value: str) -> str:
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%b %d, %H:%M")
    except ValueError:
        return value
