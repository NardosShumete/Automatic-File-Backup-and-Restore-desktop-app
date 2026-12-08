"""Backup job creation, editing, and deletion."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING

import customtkinter as ctk

from safesync.data.database import Job
from safesync.ui import style
from safesync.ui.components import (
    BaseView,
    EmptyState,
    PageHeader,
    friendly_error,
    select_directory,
)

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp

SCHEDULE_OPTIONS = {
    "Manual": "manual",
    "Daily": "daily",
    "Weekly": "weekly",
    "Every N minutes": "interval",
}


class JobsView(BaseView):
    """Provide a form and list for persisted backup jobs."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create the jobs page."""
        super().__init__(parent, app)
        PageHeader(
            self,
            "Backup Jobs",
            "Choose what to protect, where snapshots go, and when they run.",
        ).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(style.SPACE_LG, style.SPACE_SM),
        )

        body = ctk.CTkFrame(self, fg_color=style.COLOR_TRANSPARENT)
        body.grid(row=1, column=0, sticky="nsew", padx=style.PAGE_PADDING)
        body.grid_columnconfigure(0, weight=2)
        body.grid_columnconfigure(1, weight=3)
        body.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(
            body,
            text="Your jobs",
            font=style.FONT_HEADING,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=0, column=0, sticky="w", pady=(0, style.SPACE_XS)
        )
        self.job_list = ctk.CTkScrollableFrame(
            body, **style.scrollable_card_style()
        )
        self.job_list.grid(
            row=1,
            column=0,
            sticky="nsew",
            padx=(0, style.SPACE_SM),
            pady=(0, style.SPACE_SM),
        )

        self.form = ctk.CTkScrollableFrame(
            body, **style.scrollable_card_style()
        )
        self.form.grid(
            row=0,
            column=1,
            rowspan=2,
            sticky="nsew",
            pady=(0, style.SPACE_SM),
        )
        self.form.grid_columnconfigure(0, weight=1)
        form_header = ctk.CTkFrame(self.form, fg_color=style.COLOR_TRANSPARENT)
        form_header.grid(
            row=0,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.CARD_PADDING, style.SPACE_XS),
        )
        form_header.grid_columnconfigure(0, weight=1)
        self.form_title = ctk.CTkLabel(
            form_header,
            text="Create a job",
            font=style.FONT_HEADING,
            text_color=style.COLOR_TEXT_PRIMARY,
        )
        self.form_title.grid(row=0, column=0, sticky="w")
        self.new_button = ctk.CTkButton(
            form_header,
            text="New",
            width=72,
            command=self._new_job,
            **style.button_style("secondary"),
        )
        self.new_button.grid(row=0, column=1, sticky="e")
        style.apply_button_state_style(self.new_button, "secondary")
        self.register_action(self.new_button)

        row = 1
        self.name_entry = self._add_entry("Job name", row)
        row += 2

        self._add_label("Source folders", row)
        self.source_summary = ctk.CTkLabel(
            self.form,
            text="No source folders selected",
            anchor="w",
            justify="left",
            wraplength=480,
            text_color=style.COLOR_TEXT_SECONDARY,
        )
        self.source_summary.grid(
            row=row + 1,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, style.SPACE_XS),
        )
        row += 2
        source_actions = ctk.CTkFrame(self.form, fg_color=style.COLOR_TRANSPARENT)
        source_actions.grid(
            row=row,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(0, style.SPACE_XS),
        )
        self.add_source_button = ctk.CTkButton(
            source_actions,
            text="Add folder...",
            width=120,
            command=self._add_source,
            **style.button_style("secondary"),
        )
        self.add_source_button.pack(side="left", padx=(0, style.SPACE_XS))
        self.remove_source_button = ctk.CTkButton(
            source_actions,
            text="Remove last",
            width=110,
            command=self._remove_source,
            **style.button_style("secondary"),
        )
        self.remove_source_button.pack(side="left")
        style.apply_button_state_style(self.add_source_button, "secondary")
        style.apply_button_state_style(self.remove_source_button, "secondary")
        self.register_action(self.add_source_button)
        self.register_action(self.remove_source_button)
        row += 1

        destination_row = self._add_entry("Backup destination", row)
        self.destination_entry = destination_row
        row += 2
        destination_actions = ctk.CTkFrame(self.form, fg_color=style.COLOR_TRANSPARENT)
        destination_actions.grid(
            row=row,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(0, style.SPACE_XS),
        )
        self.destination_button = ctk.CTkButton(
            destination_actions,
            text="Choose destination...",
            width=160,
            command=self._choose_destination,
            **style.button_style("secondary"),
        )
        self.destination_button.pack(side="left")
        style.apply_button_state_style(self.destination_button, "secondary")
        self.register_action(self.destination_button)
        row += 1

        self._add_label("Schedule", row)
        self.schedule_menu = ctk.CTkOptionMenu(
            self.form,
            values=list(SCHEDULE_OPTIONS),
            command=self._schedule_changed,
            **style.option_menu_style(),
        )
        self.schedule_menu.grid(
            row=row + 1,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, style.SPACE_XS),
        )
        self.register_action(self.schedule_menu)
        row += 2
        self.schedule_hint = ctk.CTkLabel(
            self.form,
            text="Schedule value",
            anchor="w",
            text_color=style.COLOR_TEXT_SECONDARY,
            font=style.FONT_CAPTION,
        )
        self.schedule_hint.grid(
            row=row,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(0, style.SPACE_XS),
        )
        self.schedule_entry = ctk.CTkEntry(self.form, **style.entry_style())
        self.schedule_entry.grid(
            row=row + 1,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(0, style.SPACE_XS),
        )
        self.register_action(self.schedule_entry)
        row += 2

        options = ctk.CTkFrame(self.form, fg_color=style.COLOR_TRANSPARENT)
        options.grid(
            row=row,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=style.SPACE_XS,
        )
        self.compress_var = tk.BooleanVar(value=False)
        self.compress_check = ctk.CTkCheckBox(
            options,
            text="Compress snapshots (ZIP)",
            variable=self.compress_var,
            **style.checkbox_style(),
        )
        self.compress_check.pack(anchor="w", pady=style.SPACE_XS)
        self.watch_var = tk.BooleanVar(value=False)
        self.watch_check = ctk.CTkCheckBox(
            options,
            text="Back up after file changes",
            variable=self.watch_var,
            **style.checkbox_style(),
        )
        self.watch_check.pack(anchor="w", pady=style.SPACE_XS)
        self.enabled_var = tk.BooleanVar(value=True)
        self.enabled_check = ctk.CTkCheckBox(
            options,
            text="Job enabled",
            variable=self.enabled_var,
            **style.checkbox_style(),
        )
        self.enabled_check.pack(anchor="w", pady=style.SPACE_XS)
        for widget in (self.compress_check, self.watch_check, self.enabled_check):
            self.register_action(widget)
        row += 1

        self.retention_entry = self._add_entry("Snapshots to keep (minimum 1)", row)
        self.retention_entry.insert(0, "10")
        row += 1
        self.error_label = ctk.CTkLabel(
            self.form,
            text="",
            anchor="w",
            justify="left",
            text_color=style.COLOR_DANGER_TEXT,
            font=style.FONT_CAPTION,
        )
        self.error_label.grid(
            row=row,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, 0),
        )
        row += 1
        footer = ctk.CTkFrame(self.form, fg_color=style.COLOR_TRANSPARENT)
        footer.grid(
            row=row,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, style.CARD_PADDING),
        )
        self.save_button = ctk.CTkButton(
            footer,
            text="Save job",
            command=self._save_job,
            **style.button_style("primary"),
        )
        self.save_button.pack(anchor="w")
        self.delete_button = ctk.CTkButton(
            footer,
            text="Delete job",
            command=self._delete_job,
            state="disabled",
            **style.button_style("danger"),
        )
        self.delete_button.pack(anchor="w", pady=(style.SPACE_SM, 0))
        style.apply_button_state_style(self.save_button, "primary")
        style.apply_button_state_style(self.delete_button, "danger")
        self.register_action(self.save_button)
        self.register_action(self.delete_button)

        self._source_paths: list[Path] = []
        self._editing_job: Job | None = None
        self._job_buttons: list[ctk.CTkButton] = []
        self.schedule_menu.set("Manual")
        self._schedule_changed("Manual")

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        for button in self._job_buttons:
            style.set_button_state(button, "disabled" if busy else "normal")

    def _add_label(self, text: str, row: int) -> None:
        ctk.CTkLabel(
            self.form,
            text=text,
            anchor="w",
            font=style.FONT_BODY,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=row,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_SM, 0),
        )

    def _add_entry(self, label: str, row: int) -> ctk.CTkEntry:
        self._add_label(label, row)
        entry = ctk.CTkEntry(self.form, **style.entry_style())
        entry.grid(
            row=row + 1,
            column=0,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(style.SPACE_XS, style.SPACE_XS),
        )
        self.register_action(entry)
        return entry

    def refresh(self) -> None:
        service = self.app.service
        self.app.run_task(
            "Loading backup jobs",
            lambda _progress, _token: service.list_jobs(),
            self._show_jobs,
        )

    def _show_jobs(self, jobs: list[Job]) -> None:
        for child in self.job_list.winfo_children():
            child.destroy()
        for button in self._job_buttons:
            self.unregister_action(button)
        self._job_buttons.clear()
        if not jobs:
            EmptyState(
                self.job_list,
                "No backup jobs yet. Create one to start protecting your files.",
                "Create a job",
                self._new_job,
                owner=self,
            ).pack(anchor="w")
            return
        for job in jobs:
            button = ctk.CTkButton(
                self.job_list,
                text=f"{job.name}\n{len(job.source_paths)} source folder(s)",
                anchor="w",
                command=lambda selected=job: self._load_job(selected),
                **style.button_style("secondary"),
            )
            style.apply_button_state_style(button, "secondary")
            self.register_action(button)
            button.pack(fill="x", padx=style.SPACE_XS, pady=style.SPACE_XS)
            self._job_buttons.append(button)

    def _load_job(self, job: Job) -> None:
        self._editing_job = job
        self.form_title.configure(text="Edit job")
        self.name_entry.delete(0, "end")
        self.name_entry.insert(0, job.name)
        self._source_paths = list(job.source_paths)
        self._update_source_summary()
        self.destination_entry.delete(0, "end")
        self.destination_entry.insert(0, str(job.destination))
        schedule_name = next(
            key for key, value in SCHEDULE_OPTIONS.items() if value == job.schedule_type
        )
        self.schedule_menu.set(schedule_name)
        self.set_action_state(self.schedule_entry, "normal")
        self.schedule_entry.delete(0, "end")
        if job.schedule_value:
            self.schedule_entry.insert(0, job.schedule_value)
        self._schedule_changed(schedule_name)
        self.compress_var.set(job.compress)
        self.watch_var.set(job.watch_enabled)
        self.enabled_var.set(job.enabled)
        self.retention_entry.delete(0, "end")
        self.retention_entry.insert(0, str(job.retention_count))
        self.set_action_state(self.delete_button, "normal")
        self.error_label.configure(text="", text_color=style.COLOR_TEXT_SECONDARY)

    def _new_job(self) -> None:
        self._editing_job = None
        self.form_title.configure(text="Create a job")
        self.name_entry.delete(0, "end")
        self._source_paths.clear()
        self._update_source_summary()
        self.destination_entry.delete(0, "end")
        self.schedule_menu.set("Manual")
        self.set_action_state(self.schedule_entry, "normal")
        self.schedule_entry.delete(0, "end")
        self._schedule_changed("Manual")
        self.compress_var.set(False)
        self.watch_var.set(False)
        self.enabled_var.set(True)
        self.retention_entry.delete(0, "end")
        self.retention_entry.insert(0, "10")
        self.set_action_state(self.delete_button, "disabled")
        self.error_label.configure(text="", text_color=style.COLOR_TEXT_SECONDARY)

    def _add_source(self) -> None:
        path = select_directory(self, "Choose a source folder")
        if path is not None and path not in self._source_paths:
            self._source_paths.append(path)
            self._update_source_summary()

    def _remove_source(self) -> None:
        if self._source_paths:
            self._source_paths.pop()
            self._update_source_summary()

    def _update_source_summary(self) -> None:
        text = "\n".join(str(path) for path in self._source_paths)
        self.source_summary.configure(text=text or "No source folders selected")

    def _choose_destination(self) -> None:
        path = select_directory(self, "Choose the backup destination")
        if path is not None:
            self.destination_entry.delete(0, "end")
            self.destination_entry.insert(0, str(path))

    def _schedule_changed(self, value: str) -> None:
        schedule = SCHEDULE_OPTIONS[value]
        hints = {
            "manual": "No schedule value is needed.",
            "daily": "Time in 24-hour format, for example 08:30.",
            "weekly": "Weekday and time, for example mon@08:30.",
            "interval": "Interval in minutes, for example 60.",
        }
        self.schedule_hint.configure(text=hints[schedule])
        self.set_action_state(
            self.schedule_entry,
            "disabled" if schedule == "manual" else "normal",
        )

    def _save_job(self) -> None:
        name = self.name_entry.get().strip()
        destination_text = self.destination_entry.get().strip()
        schedule_type = SCHEDULE_OPTIONS[self.schedule_menu.get()]
        schedule_value = self.schedule_entry.get().strip() or None
        try:
            if not destination_text:
                raise ValueError("Choose a backup destination folder.")
            retention = int(self.retention_entry.get())
            self.app.service.validate_job_configuration(
                name=name,
                source_paths=self._source_paths,
                destination=Path(destination_text),
                schedule_type=schedule_type,
                schedule_value=schedule_value,
                retention_count=retention,
            )
        except (ValueError, OSError) as error:
            self.error_label.configure(
                text=(
                    str(error)
                    if isinstance(error, ValueError)
                    else friendly_error(error)
                ),
                text_color=style.COLOR_DANGER_TEXT,
            )
            return
        self.error_label.configure(text="", text_color=style.COLOR_TEXT_SECONDARY)
        job_id = None if self._editing_job is None else self._editing_job.id
        source_paths = tuple(self._source_paths)
        compress = self.compress_var.get()
        watch_enabled = self.watch_var.get()
        enabled = self.enabled_var.get()
        service = self.app.service
        self.app.run_task(
            "Saving backup job",
            lambda _progress, _token: service.save_job(
                job_id=job_id,
                name=name,
                source_paths=source_paths,
                destination=Path(destination_text),
                schedule_type=schedule_type,
                schedule_value=schedule_value,
                compress=compress,
                retention_count=retention,
                enabled=enabled,
                watch_enabled=watch_enabled,
            ),
            self._job_saved,
        )

    def _job_saved(self, job: Job) -> None:
        self._editing_job = job
        self.form_title.configure(text="Edit job")
        self.set_action_state(self.delete_button, "normal")
        self.error_label.configure(text="Job saved.", text_color=style.COLOR_SUCCESS_TEXT)
        self.refresh()

    def _delete_job(self) -> None:
        if self._editing_job is None:
            return
        if not messagebox.askyesno(
            "Delete backup job?",
            f'Delete "{self._editing_job.name}" and its history? '
            "Existing snapshot files will remain on the backup drive.",
            parent=self,
        ):
            return
        job_id = self._editing_job.id
        service = self.app.service
        self.app.run_task(
            "Deleting backup job",
            lambda _progress, _token: service.delete_job(job_id),
            self._job_deleted,
        )

    def _job_deleted(self, _deleted: bool) -> None:
        self._new_job()
        self.refresh()
