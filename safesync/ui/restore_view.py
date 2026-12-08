"""Snapshot selection, file browsing, and safe restore controls."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import TYPE_CHECKING, Callable

import customtkinter as ctk

from safesync.core.restore_engine import RestoreResult
from safesync.data.database import FileIndexEntry, Job, SnapshotRecord
from safesync.services.app_service import ConflictPolicy
from safesync.ui import style
from safesync.ui.components import (
    BaseView,
    EmptyState,
    PageHeader,
    friendly_error_message,
    select_directory,
)

if TYPE_CHECKING:
    from safesync.ui.app import SafeSyncApp


class RestoreView(BaseView):
    """Browse job snapshots and restore selected files safely."""

    def __init__(self, parent: tk.Misc, app: SafeSyncApp) -> None:
        """Create the restore page."""
        super().__init__(parent, app)
        PageHeader(
            self,
            "Restore",
            "Choose a backup snapshot, select files, and restore them safely.",
        ).grid(
            row=0,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(style.SPACE_LG, style.SPACE_SM),
        )

        selectors = ctk.CTkFrame(self, **style.CARD_STYLE)
        selectors.grid(
            row=1,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(0, style.SPACE_SM),
        )
        selectors.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            selectors, text="Backup job", text_color=style.COLOR_TEXT_PRIMARY
        ).grid(
            row=0, column=0, sticky="w", padx=style.CARD_PADDING, pady=style.SPACE_SM
        )
        self.job_menu = ctk.CTkOptionMenu(
            selectors,
            values=["Loading..."],
            command=self._job_selected,
            **style.option_menu_style(),
        )
        self.job_menu.grid(
            row=0, column=1, sticky="ew", padx=style.CARD_PADDING, pady=style.SPACE_SM
        )
        ctk.CTkLabel(
            selectors, text="Snapshot", text_color=style.COLOR_TEXT_PRIMARY
        ).grid(
            row=1,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(0, style.CARD_PADDING),
        )
        self.snapshot_menu = ctk.CTkOptionMenu(
            selectors,
            values=["Select a job first"],
            command=self._snapshot_selected,
            **style.option_menu_style(),
        )
        self.snapshot_menu.grid(
            row=1,
            column=1,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=(0, style.CARD_PADDING),
        )

        tree_header = ctk.CTkFrame(self, fg_color=style.COLOR_TRANSPARENT)
        tree_header.grid(
            row=2,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(0, style.SPACE_XS),
        )
        tree_header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            tree_header,
            text="Files in this snapshot",
            font=style.FONT_HEADING,
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=0, column=0, sticky="w"
        )
        self.select_all_button = ctk.CTkButton(
            tree_header,
            text="Select all",
            width=96,
            command=self._select_all,
            **style.button_style("secondary"),
        )
        self.select_all_button.grid(row=0, column=1, padx=(0, style.SPACE_XS))
        self.clear_button = ctk.CTkButton(
            tree_header,
            text="Clear",
            width=72,
            command=self._clear_selection,
            **style.button_style("secondary"),
        )
        self.clear_button.grid(row=0, column=2)
        style.apply_button_state_style(self.select_all_button, "secondary")
        style.apply_button_state_style(self.clear_button, "secondary")
        self.register_action(self.job_menu)
        self.register_action(self.snapshot_menu)
        self.register_action(self.select_all_button)
        self.register_action(self.clear_button)

        self.file_tree = ctk.CTkScrollableFrame(
            self, **style.scrollable_card_style()
        )
        self.file_tree.grid(
            row=3,
            column=0,
            sticky="nsew",
            padx=style.PAGE_PADDING,
            pady=(0, style.SPACE_SM),
        )
        self.grid_rowconfigure(3, weight=1)
        self.empty_files = EmptyState(
            self.file_tree,
            "Choose a job and snapshot to browse backed-up files.",
            "Open Backup Jobs",
            lambda: self.app.show_view("jobs"),
            owner=self,
        )
        self.empty_files.pack(anchor="w")
        self._file_vars: dict[str, tk.BooleanVar] = {}
        self._file_checkboxes: list[ctk.CTkCheckBox] = []
        self._file_entries: list[FileIndexEntry] = []
        self._render_generation = 0
        self._select_all_value = False

        options = ctk.CTkFrame(self, **style.CARD_STYLE)
        options.grid(
            row=4,
            column=0,
            sticky="ew",
            padx=style.PAGE_PADDING,
            pady=(0, style.PAGE_PADDING),
        )
        options.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(
            options,
            text="If a file already exists",
            text_color=style.COLOR_TEXT_PRIMARY,
        ).grid(
            row=0,
            column=0,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.SPACE_SM,
        )
        self.conflict_menu = ctk.CTkOptionMenu(
            options,
            values=["Skip", "Keep both", "Overwrite"],
            **style.option_menu_style(),
        )
        self.conflict_menu.set("Skip")
        self.conflict_menu.grid(
            row=0,
            column=1,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=style.SPACE_SM,
        )
        self.restore_elsewhere_var = tk.BooleanVar(value=False)
        self.restore_elsewhere_check = ctk.CTkCheckBox(
            options,
            text="Restore to a different folder",
            variable=self.restore_elsewhere_var,
            command=self._restore_target_toggled,
            **style.checkbox_style(),
        )
        self.restore_elsewhere_check.grid(
            row=1,
            column=0,
            columnspan=2,
            sticky="w",
            padx=style.CARD_PADDING,
            pady=(0, style.SPACE_XS),
        )
        target_row = ctk.CTkFrame(options, fg_color=style.COLOR_TRANSPARENT)
        target_row.grid(
            row=2,
            column=0,
            columnspan=2,
            sticky="ew",
            padx=style.CARD_PADDING,
        )
        target_row.grid_columnconfigure(0, weight=1)
        self.target_label = ctk.CTkLabel(
            target_row,
            text="Files will return to their original folder.",
            anchor="w",
            text_color=style.COLOR_TEXT_SECONDARY,
        )
        self.target_label.grid(row=0, column=0, sticky="ew")
        self.target_button = ctk.CTkButton(
            target_row,
            text="Choose folder...",
            width=130,
            command=self._choose_target,
            state="disabled",
            **style.button_style("secondary"),
        )
        self.target_button.grid(row=0, column=1, padx=(style.SPACE_XS, 0))
        style.apply_button_state_style(self.target_button, "secondary")
        self.register_action(self.conflict_menu)
        self.register_action(self.restore_elsewhere_check)
        self.register_action(self.target_button)

        footer = ctk.CTkFrame(options, fg_color=style.COLOR_TRANSPARENT)
        footer.grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="ew",
            padx=style.CARD_PADDING,
            pady=style.SPACE_SM,
        )
        footer.grid_columnconfigure(0, weight=1)
        self.status = ctk.CTkLabel(
            footer,
            text="",
            anchor="w",
            text_color=style.COLOR_TEXT_SECONDARY,
            font=style.FONT_CAPTION,
        )
        self.status.grid(row=0, column=0, sticky="ew")
        self.restore_button = ctk.CTkButton(
            footer,
            text="Restore selected",
            command=self._restore,
            **style.button_style("primary"),
        )
        self.restore_button.grid(row=0, column=1)
        self.delete_button = ctk.CTkButton(
            options,
            text="Delete snapshot",
            command=self._delete_snapshot,
            state="disabled",
            **style.button_style("danger"),
        )
        self.delete_button.grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="e",
            padx=style.CARD_PADDING,
            pady=(0, style.CARD_PADDING),
        )
        style.apply_button_state_style(self.restore_button, "primary")
        style.apply_button_state_style(self.delete_button, "danger")
        self.register_action(self.delete_button)
        self.register_action(self.restore_button)

        self._jobs: dict[str, Job] = {}
        self._snapshots: dict[str, SnapshotRecord] = {}
        self._selected_job: Job | None = None
        self._selected_snapshot: SnapshotRecord | None = None
        self._target: Path | None = None

    def set_busy(self, busy: bool) -> None:
        super().set_busy(busy)
        for checkbox in self._file_checkboxes:
            checkbox.configure(state="disabled" if busy else "normal")

    def refresh(self) -> None:
        service = self.app.service
        self.app.run_task(
            "Loading backup jobs",
            lambda _progress, _token: service.list_jobs(),
            self._show_jobs,
        )

    def _show_jobs(self, jobs: list[Job]) -> None:
        self._jobs = {
            f"{job.name} | {job.id[:6]}": job for job in jobs
        }
        options = list(self._jobs) or ["No backup jobs"]
        self.job_menu.configure(values=options)
        self.set_action_state(
            self.job_menu, "normal" if self._jobs else "disabled"
        )
        self.job_menu.set(options[0])
        if self._jobs:
            self._job_selected(options[0])
        else:
            self._selected_job = None
            self._show_empty_files(
                "No backup jobs yet. Create one to start protecting your files.",
                "Create a job",
                lambda: self.app.show_view("jobs"),
            )
            self.snapshot_menu.configure(values=["No snapshots"])
            self.set_action_state(self.snapshot_menu, "disabled")
            self.snapshot_menu.set("No snapshots")

    def _job_selected(self, label: str) -> None:
        job = self._jobs.get(label)
        if job is None:
            return
        self._selected_job = job
        self._selected_snapshot = None
        self._render_generation += 1
        self._file_vars.clear()
        self.set_action_state(self.delete_button, "disabled")
        service = self.app.service
        self.app.run_task(
            "Loading snapshots",
            lambda _progress, _token: service.get_snapshots(job.id),
            self._show_snapshots,
        )

    def _show_snapshots(self, snapshots: list[SnapshotRecord]) -> None:
        self._snapshots = {
            f"{item.completed_at[:19].replace('T', ' ')} | {item.status.title()} | "
            f"{item.files_copied + item.files_linked} files | #{item.id}": item
            for item in snapshots
        }
        options = list(self._snapshots) or ["No snapshots"]
        self.snapshot_menu.configure(values=options)
        self.set_action_state(
            self.snapshot_menu, "normal" if self._snapshots else "disabled"
        )
        self.snapshot_menu.set(options[0])
        if self._snapshots:
            self._snapshot_selected(options[0])
        else:
            self._selected_snapshot = None
            self._show_empty_files(
                "No snapshots yet. Run a backup to create one.",
                "Open Dashboard",
                lambda: self.app.show_view("dashboard"),
            )

    def _snapshot_selected(self, label: str) -> None:
        snapshot = self._snapshots.get(label)
        if snapshot is None:
            return
        self._selected_snapshot = snapshot
        self._render_generation += 1
        self._target = None
        self.restore_elsewhere_var.set(False)
        self.set_action_state(self.target_button, "disabled")
        self.target_label.configure(
            text=f"Files will return to {snapshot.source_path}"
        )
        self.set_action_state(
            self.delete_button,
            "normal"
            if snapshot.status == "success" and snapshot.snapshot_path is not None
            else "disabled",
        )
        service = self.app.service
        self.app.run_task(
            "Loading snapshot files",
            lambda _progress, _token: service.get_snapshot_files(snapshot.id),
            self._show_files,
        )

    def _show_files(self, entries: list[FileIndexEntry]) -> None:
        for child in self.file_tree.winfo_children():
            child.destroy()
        for checkbox in self._file_checkboxes:
            self.unregister_action(checkbox)
        self._file_vars.clear()
        self._file_checkboxes.clear()
        self._file_entries = entries
        self._select_all_value = False
        self._render_generation += 1
        if not entries:
            self.empty_files = EmptyState(
                self.file_tree,
                "This snapshot contains no files.",
                "Open Dashboard",
                lambda: self.app.show_view("dashboard"),
                owner=self,
            )
            self.empty_files.pack(anchor="w")
            return
        self.after(0, self._render_file_chunk, self._render_generation, 0)

    def _render_file_chunk(self, generation: int, offset: int) -> None:
        if generation != self._render_generation:
            return
        batch_end = min(offset + 100, len(self._file_entries))
        for entry in self._file_entries[offset:batch_end]:
            variable = tk.BooleanVar(value=self._select_all_value)
            self._file_vars[entry.relative_path] = variable
            depth = entry.relative_path.count("/")
            checkbox = ctk.CTkCheckBox(
                self.file_tree,
                text=f"{entry.relative_path}  |  {format_file_size(entry.size)}",
                variable=variable,
                font=style.FONT_BODY,
                **style.checkbox_style(),
            )
            checkbox.pack(
                anchor="w",
                fill="x",
                padx=(style.SPACE_SM + depth * style.SPACE_SM, style.SPACE_XS),
                pady=style.SPACE_XS,
            )
            self._file_checkboxes.append(checkbox)
            self.register_action(checkbox)
        if batch_end < len(self._file_entries):
            self.after(0, self._render_file_chunk, generation, batch_end)

    def _show_empty_files(
        self,
        text: str,
        action: str = "Open Backup Jobs",
        command: Callable[[], None] | None = None,
    ) -> None:
        for child in self.file_tree.winfo_children():
            child.destroy()
        for checkbox in self._file_checkboxes:
            self.unregister_action(checkbox)
        self._render_generation += 1
        self._file_entries.clear()
        self._select_all_value = False
        self._file_vars.clear()
        self._file_checkboxes.clear()
        self.empty_files = EmptyState(
            self.file_tree,
            text,
            action,
            command or (lambda: self.app.show_view("jobs")),
            owner=self,
        )
        self.empty_files.pack(anchor="w")

    def _select_all(self) -> None:
        self._select_all_value = True
        for variable in self._file_vars.values():
            variable.set(True)

    def _clear_selection(self) -> None:
        self._select_all_value = False
        for variable in self._file_vars.values():
            variable.set(False)

    def _restore_target_toggled(self) -> None:
        enabled = self.restore_elsewhere_var.get()
        self.set_action_state(
            self.target_button, "normal" if enabled else "disabled"
        )
        if not enabled:
            self._target = None
            if self._selected_snapshot is not None:
                self.target_label.configure(
                    text=f"Files will return to {self._selected_snapshot.source_path}"
                )

    def _choose_target(self) -> None:
        path = select_directory(self, "Choose where to restore files")
        if path is not None:
            self._target = path
            self.target_label.configure(text=f"Restore location: {path}")

    def _restore(self) -> None:
        if self._selected_job is None or self._selected_snapshot is None:
            self.status.configure(text="Choose a job and snapshot first.")
            return
        selected = tuple(
            path for path, variable in self._file_vars.items() if variable.get()
        )
        if not selected:
            self.status.configure(text="Select at least one file to restore.")
            return
        if self.restore_elsewhere_var.get() and self._target is None:
            self.status.configure(text="Choose a different restore folder first.")
            return
        policy = {
            "Skip": "skip",
            "Keep both": "keep_both",
            "Overwrite": "overwrite",
        }[self.conflict_menu.get()]
        if policy == "overwrite" and not messagebox.askyesno(
            "Confirm overwrite",
            "Files with matching names in the restore location will be replaced. Continue?",
            parent=self,
        ):
            return
        job_id = self._selected_job.id
        snapshot_id = self._selected_snapshot.id
        target = self._target
        service = self.app.service
        self.status.configure(text="Restoring selected files...")
        self.app.run_task(
            "Restoring files",
            lambda progress, token: service.restore(
                job_id,
                snapshot_id,
                selected_paths=selected,
                target=target,
                conflict_policy=policy,
                progress_callback=progress,
                cancel_token=token,
            ),
            self._restore_finished,
        )

    def _restore_finished(self, result: RestoreResult) -> None:
        if result.cancelled:
            self.status.configure(text="Restore cancelled.")
        elif result.errors:
            self.status.configure(
                text="Restore finished with warnings. See the log for details.",
                text_color=style.COLOR_WARNING_TEXT,
            )
            messagebox.showwarning(
                "Restore needs attention",
                friendly_error_message(result.errors[0]),
                parent=self,
            )
        else:
            self.status.configure(
                text=f"Restored {len(result.restored_files)} file(s).",
                text_color=style.COLOR_SUCCESS_TEXT,
            )

    def _delete_snapshot(self) -> None:
        if self._selected_job is None or self._selected_snapshot is None:
            return
        snapshot = self._selected_snapshot
        if not messagebox.askyesno(
            "Delete snapshot?",
            "This permanently removes the selected backup snapshot and its file index. "
            "This cannot be undone. Continue?",
            parent=self,
        ):
            return
        job_id = self._selected_job.id
        service = self.app.service
        self.app.run_task(
            "Deleting snapshot",
            lambda _progress, _token: service.delete_snapshot(
                job_id, snapshot.id
            ),
            lambda _deleted: self._job_selected(self.job_menu.get()),
        )


def format_file_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    if size < 1024 * 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    return f"{size / (1024 * 1024 * 1024):.1f} GB"
