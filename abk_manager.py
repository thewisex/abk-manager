#!/usr/bin/env python3

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QAction, QColor, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


BACKEND_DIR = Path("/home/test/Projects/auto_backup_daemon")
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from backup_watcher import (  # noqa: E402
    DEFAULT_CONFIG_PATH,
    BackupRestorer,
    BackupStatus,
    build_default_config,
    write_json_atomic,
)


SERVICE_NAME = "auto-backup-daemon.service"
MONO = QFont("monospace")


class ConfigStore:
    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path.expanduser()

    def exists(self) -> bool:
        return self.config_path.exists()

    def load(self) -> dict:
        with self.config_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def save(self, config: dict) -> None:
        write_json_atomic(self.config_path, config)

    def create(self, first_path: str) -> None:
        config = build_default_config([str(Path(first_path).expanduser().resolve())])
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        self.save(config)

    def add_watch_paths(self, raw_paths: list[str]) -> tuple[list[str], list[str]]:
        config = self.load()
        watch_paths = list(config.get("watch_paths", []))
        existing = {str(Path(path).expanduser().resolve()) for path in watch_paths}
        added: list[str] = []
        skipped: list[str] = []

        for raw_path in raw_paths:
            resolved = str(Path(raw_path).expanduser().resolve())
            if resolved in existing:
                skipped.append(resolved)
                continue
            watch_paths.append(resolved)
            existing.add(resolved)
            added.append(resolved)

        config["watch_paths"] = watch_paths
        git_backup = config.get("git_backup", {})
        include_only = list(git_backup.get("include_only_paths", []))
        for path in added:
            if path not in include_only:
                include_only.append(path)
        git_backup["include_only_paths"] = include_only
        config["git_backup"] = git_backup
        self.save(config)
        return added, skipped

    def remove_watch_path(self, raw_path: str) -> bool:
        config = self.load()
        target = str(Path(raw_path).expanduser().resolve())
        current = list(config.get("watch_paths", []))
        updated = [path for path in current if str(Path(path).expanduser().resolve()) != target]
        if len(updated) == len(current):
            return False

        config["watch_paths"] = updated
        git_backup = config.get("git_backup", {})
        git_backup["include_only_paths"] = [
            path
            for path in list(git_backup.get("include_only_paths", []))
            if str(Path(path).expanduser().resolve()) != target
        ]
        config["git_backup"] = git_backup
        self.save(config)
        return True

    def update_settings(self, poll_seconds: str, settle_seconds: str, remote_url: str, branch: str) -> None:
        config = self.load()
        config["poll_interval_seconds"] = max(1, int(poll_seconds))
        config["settle_seconds"] = max(1, int(settle_seconds))

        git_backup = config.get("git_backup", {})
        git_backup["remote_url"] = remote_url.strip()
        git_backup["branch"] = branch.strip() or "main"
        git_backup["enabled"] = bool(git_backup["remote_url"])
        config["git_backup"] = git_backup
        self.save(config)


class StatCard(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("statCard")
        self.title = QLabel(title)
        self.title.setObjectName("statTitle")
        self.value = QLabel("-")
        self.value.setObjectName("statValue")
        self.note = QLabel("")
        self.note.setObjectName("statNote")
        self.note.setWordWrap(True)

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(6)
        layout.addWidget(self.title)
        layout.addWidget(self.value)
        layout.addWidget(self.note)
        self.setLayout(layout)

    def set_data(self, value: str, note: str) -> None:
        self.value.setText(value)
        self.note.setText(note)


class ABKManagerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.config_store = ConfigStore(DEFAULT_CONFIG_PATH)
        self.setWindowTitle("ABK Manager")
        self.resize(1380, 860)
        self.selected_deleted_original: str | None = None

        self._build_ui()
        self._apply_theme()
        self.refresh_all()

    def _build_ui(self) -> None:
        self.header_title = QLabel("ABK Manager")
        self.header_title.setObjectName("headerTitle")
        self.header_subtitle = QLabel("Simple manager for watched paths, backup status, recovery, and Git settings.")
        self.header_subtitle.setObjectName("headerSubtitle")

        self.service_label = QLabel("Service: unknown")
        self.git_label = QLabel("Git: unknown")

        self.card_watch = StatCard("Watched Paths")
        self.card_files = StatCard("Tracked Files")
        self.card_deleted = StatCard("Deleted Copies")
        self.card_sync = StatCard("Last Sync")

        self.watch_list = QListWidget()
        self.watch_list.currentRowChanged.connect(self.refresh_selected_path_views)

        self.path_report = QPlainTextEdit()
        self.path_report.setReadOnly(True)
        self.path_report.setFont(MONO)
        self.path_report.setMaximumHeight(120)

        self.path_meta = QLabel("No path selected")
        self.path_meta.setWordWrap(True)
        self.path_meta.setObjectName("metaLabel")

        self.files_meta = QLabel("No folder selected")
        self.files_meta.setWordWrap(True)
        self.files_meta.setObjectName("metaLabel")

        self.files_summary = QLabel("Select a watched folder to see detailed file status.")
        self.files_summary.setWordWrap(True)
        self.files_summary.setObjectName("subtleLabel")
        self.files_full_path = QPlainTextEdit()
        self.files_full_path.setReadOnly(True)
        self.files_full_path.setFont(MONO)
        self.files_full_path.setMaximumHeight(70)
        self.files_full_path.setPlainText("Full selected path will appear here.")

        self.overview_table = QTableWidget(0, 4)
        self.overview_table.setHorizontalHeaderLabels(["Path", "State", "Backup", "Deleted"])
        self.overview_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.overview_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.overview_table.setWordWrap(False)
        self.overview_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.overview_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.overview_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.overview_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.overview_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.overview_table.itemSelectionChanged.connect(self.on_overview_selection_changed)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(MONO)

        self.activity_view = QPlainTextEdit()
        self.activity_view.setReadOnly(True)
        self.activity_view.setFont(MONO)

        self.folder_table = QTableWidget(0, 4)
        self.folder_table.setHorizontalHeaderLabels(["Path", "State", "Backup", "Deleted"])
        self.folder_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.folder_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.folder_table.setWordWrap(False)
        self.folder_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.folder_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.folder_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.folder_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.folder_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.folder_table.itemSelectionChanged.connect(self.on_files_selection_changed)

        self.deleted_table = QTableWidget(0, 3)
        self.deleted_table.setHorizontalHeaderLabels(["Original Path", "Deleted Copy", "When"])
        self.deleted_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.deleted_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.deleted_table.setWordWrap(False)
        self.deleted_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.deleted_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.deleted_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.deleted_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.deleted_table.itemSelectionChanged.connect(self.on_deleted_selection_changed)
        self.deleted_full_path = QPlainTextEdit()
        self.deleted_full_path.setReadOnly(True)
        self.deleted_full_path.setFont(MONO)
        self.deleted_full_path.setMaximumHeight(70)
        self.deleted_full_path.setPlainText("Full selected deleted path will appear here.")

        self.snapshot_table = QTableWidget(0, 3)
        self.snapshot_table.setHorizontalHeaderLabels(["Snapshot", "Files", "Updated"])
        self.snapshot_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.snapshot_table.setWordWrap(False)
        self.snapshot_table.setHorizontalScrollMode(QTableWidget.ScrollMode.ScrollPerPixel)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.snapshot_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.snapshot_table.itemSelectionChanged.connect(self.on_snapshot_selection_changed)
        self.snapshot_full_path = QPlainTextEdit()
        self.snapshot_full_path.setReadOnly(True)
        self.snapshot_full_path.setFont(MONO)
        self.snapshot_full_path.setMaximumHeight(70)
        self.snapshot_full_path.setPlainText("Full selected snapshot path will appear here.")

        self.poll_input = QLineEdit()
        self.settle_input = QLineEdit()
        self.git_remote_input = QLineEdit()
        self.git_branch_input = QLineEdit()

        create_button = QPushButton("Create Config")
        create_button.clicked.connect(self.create_config)
        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self.refresh_all)
        add_folder_button = QPushButton("Add Folder")
        add_folder_button.clicked.connect(self.add_folder)
        add_file_button = QPushButton("Add File")
        add_file_button.clicked.connect(self.add_file)
        remove_button = QPushButton("Remove Selected")
        remove_button.clicked.connect(self.remove_selected_path)

        start_button = QPushButton("Start Service")
        start_button.clicked.connect(lambda: self.run_service_command("start"))
        stop_button = QPushButton("Stop Service")
        stop_button.clicked.connect(lambda: self.run_service_command("stop"))
        restart_button = QPushButton("Restart Service")
        restart_button.clicked.connect(lambda: self.run_service_command("restart"))
        restore_latest_button = QPushButton("Restore Latest")
        restore_latest_button.clicked.connect(self.restore_selected_current)
        restore_deleted_button = QPushButton("Restore Deleted")
        restore_deleted_button.clicked.connect(self.restore_selected_deleted)
        open_backup_button = QPushButton("Open Backup Store")
        open_backup_button.clicked.connect(self.open_backup_folder)
        open_config_button = QPushButton("Open Config")
        open_config_button.clicked.connect(self.open_config_file)
        save_settings_button = QPushButton("Save Settings")
        save_settings_button.clicked.connect(self.save_settings)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar_layout = QVBoxLayout()
        sidebar_layout.setContentsMargins(16, 16, 16, 16)
        sidebar_layout.setSpacing(12)
        sidebar_layout.addWidget(QLabel("Watched Paths"))
        sidebar_layout.addWidget(self.watch_list, 1)
        sidebar_buttons = QHBoxLayout()
        sidebar_buttons.addWidget(add_folder_button)
        sidebar_buttons.addWidget(add_file_button)
        sidebar_layout.addLayout(sidebar_buttons)
        sidebar_layout.addWidget(remove_button)
        sidebar_bottom = QHBoxLayout()
        sidebar_bottom.addWidget(create_button)
        sidebar_bottom.addWidget(refresh_button)
        sidebar_layout.addLayout(sidebar_bottom)
        sidebar.setLayout(sidebar_layout)

        top_header = QHBoxLayout()
        top_header.addWidget(self.header_title)
        top_header.addStretch(1)
        top_header.addWidget(self.service_label)
        top_header.addWidget(self.git_label)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        cards_row.addWidget(self.card_watch)
        cards_row.addWidget(self.card_files)
        cards_row.addWidget(self.card_deleted)
        cards_row.addWidget(self.card_sync)

        overview_page = QWidget()
        overview_layout = QVBoxLayout()
        overview_layout.setContentsMargins(0, 0, 0, 0)
        overview_layout.setSpacing(12)
        overview_buttons = QHBoxLayout()
        overview_buttons.addWidget(start_button)
        overview_buttons.addWidget(stop_button)
        overview_buttons.addWidget(restart_button)
        overview_buttons.addWidget(open_backup_button)
        overview_buttons.addWidget(open_config_button)
        overview_buttons.addStretch(1)
        overview_summary = QFrame()
        overview_summary.setObjectName("summaryBox")
        overview_summary_layout = QVBoxLayout()
        overview_summary_layout.setContentsMargins(12, 12, 12, 12)
        overview_summary_layout.setSpacing(8)
        overview_summary_layout.addWidget(self.path_meta)
        overview_summary_layout.addWidget(self.path_report)
        overview_summary.setLayout(overview_summary_layout)
        overview_layout.addLayout(overview_buttons)
        overview_split = QSplitter(Qt.Orientation.Vertical)
        overview_split.addWidget(overview_summary)
        overview_split.addWidget(self.overview_table)
        overview_split.setSizes([170, 520])
        overview_layout.addWidget(overview_split, 1)
        overview_page.setLayout(overview_layout)

        files_page = QWidget()
        files_layout = QVBoxLayout()
        files_layout.setContentsMargins(0, 0, 0, 0)
        files_layout.setSpacing(12)
        file_buttons = QHBoxLayout()
        file_buttons.addWidget(restore_latest_button)
        file_buttons.addWidget(restore_deleted_button)
        file_buttons.addStretch(1)
        files_info = QFrame()
        files_info.setObjectName("summaryBox")
        files_info_layout = QVBoxLayout()
        files_info_layout.setContentsMargins(12, 12, 12, 12)
        files_info_layout.setSpacing(8)
        files_info_layout.addWidget(self.files_meta)
        files_info_layout.addWidget(self.files_summary)
        files_info_layout.addWidget(self.files_full_path)
        files_info.setLayout(files_info_layout)
        files_layout.addLayout(file_buttons)
        files_layout.addWidget(files_info)
        files_layout.addWidget(self.folder_table, 1)
        files_page.setLayout(files_layout)

        deleted_page = QWidget()
        deleted_layout = QVBoxLayout()
        deleted_layout.setContentsMargins(0, 0, 0, 0)
        deleted_layout.addWidget(self.deleted_full_path)
        deleted_layout.addWidget(self.deleted_table)
        deleted_page.setLayout(deleted_layout)

        snapshots_page = QWidget()
        snapshots_layout = QVBoxLayout()
        snapshots_layout.setContentsMargins(0, 0, 0, 0)
        snapshots_layout.addWidget(self.snapshot_full_path)
        snapshots_layout.addWidget(self.snapshot_table)
        snapshots_page.setLayout(snapshots_layout)

        logs_page = QWidget()
        logs_split = QSplitter(Qt.Orientation.Vertical)
        logs_split.addWidget(self.log_view)
        logs_split.addWidget(self.activity_view)
        logs_split.setSizes([320, 260])
        logs_layout = QVBoxLayout()
        logs_layout.setContentsMargins(0, 0, 0, 0)
        logs_layout.addWidget(logs_split)
        logs_page.setLayout(logs_layout)

        settings_page = QWidget()
        settings_form = QFormLayout()
        settings_form.addRow("Poll seconds", self.poll_input)
        settings_form.addRow("Settle seconds", self.settle_input)
        settings_form.addRow("Git remote URL", self.git_remote_input)
        settings_form.addRow("Git branch", self.git_branch_input)
        settings_form.addRow("Git sync", QLabel("Push happens on every baseline and sync when remote URL is set."))
        settings_form.addRow("", save_settings_button)
        settings_page.setLayout(settings_form)

        self.tabs = QTabWidget()
        self.tabs.addTab(overview_page, "Overview")
        self.tabs.addTab(files_page, "Files")
        self.tabs.addTab(deleted_page, "Deleted")
        self.tabs.addTab(snapshots_page, "Snapshots")
        self.tabs.addTab(logs_page, "Logs")
        self.tabs.addTab(settings_page, "Settings")

        content = QWidget()
        content_layout = QVBoxLayout()
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)
        content_layout.addLayout(top_header)
        content_layout.addWidget(self.header_subtitle)
        content_layout.addLayout(cards_row)
        content_layout.addWidget(self.tabs, 1)
        content.setLayout(content_layout)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(sidebar)
        split.addWidget(content)
        split.setSizes([320, 980])

        root = QWidget()
        root_layout = QVBoxLayout()
        root_layout.setContentsMargins(14, 14, 14, 14)
        root_layout.addWidget(split)
        root.setLayout(root_layout)
        self.setCentralWidget(root)

        refresh_action = QAction("Refresh", self)
        refresh_action.setShortcut("F5")
        refresh_action.triggered.connect(self.refresh_all)
        self.addAction(refresh_action)

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background: #f3f4f6;
                color: #111827;
                font-size: 13px;
            }
            QLabel#headerTitle {
                font-size: 28px;
                font-weight: 700;
                color: #111827;
            }
            QLabel#headerSubtitle {
                color: #4b5563;
            }
            QFrame#sidebar {
                background: #e5e7eb;
                border: 1px solid #d1d5db;
                border-radius: 14px;
            }
            QFrame#statCard {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 14px;
            }
            QFrame#summaryBox {
                background: #ffffff;
                border: 1px solid #d1d5db;
                border-radius: 10px;
            }
            QLabel#statTitle {
                color: #6b7280;
                font-size: 12px;
                font-weight: 600;
            }
            QLabel#statValue {
                color: #111827;
                font-size: 24px;
                font-weight: 700;
            }
            QLabel#statNote {
                color: #4b5563;
            }
            QLabel#metaLabel {
                color: #374151;
                font-weight: 600;
            }
            QLabel#subtleLabel {
                color: #4b5563;
            }
            QListWidget, QPlainTextEdit, QLineEdit, QTableWidget, QTabWidget::pane {
                background: #ffffff;
                color: #111827;
                border: 1px solid #d1d5db;
                border-radius: 10px;
            }
            QPushButton {
                background: #2563eb;
                color: #ffffff;
                border: none;
                border-radius: 10px;
                padding: 10px 14px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #1d4ed8;
            }
            QListWidget::item {
                padding: 8px 10px;
                border-radius: 8px;
            }
            QListWidget::item:selected {
                background: #dbeafe;
                color: #111827;
            }
            QHeaderView::section {
                background: #f9fafb;
                color: #374151;
                padding: 8px;
                border: none;
                border-bottom: 1px solid #d1d5db;
                font-weight: 600;
            }
            QTabBar::tab {
                background: #e5e7eb;
                color: #374151;
                padding: 10px 14px;
                margin-right: 4px;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #111827;
            }
            """
        )

    def selected_watch_path(self) -> str | None:
        item = self.watch_list.currentItem()
        return item.text() if item else None

    def refresh_all(self) -> None:
        self.refresh_summary()
        self.refresh_watch_list()
        self.refresh_selected_path_views()
        self.refresh_deleted_table()
        self.refresh_snapshot_table()
        self.refresh_logs()
        self.refresh_settings_fields()

    def refresh_summary(self) -> None:
        self.service_label.setText(f"Service: {self.read_service_state()}")

        if not self.config_store.exists():
            self.git_label.setText("Git: not configured")
            self.card_watch.set_data("0", "Create config first")
            self.card_files.set_data("0", "No tracked files")
            self.card_deleted.set_data("0", "No deleted copies")
            self.card_sync.set_data("-", "No sync yet")
            return

        config = self.config_store.load()
        git_backup = config.get("git_backup", {})
        self.git_label.setText("Git: enabled" if git_backup.get("enabled") else "Git: local only")

        summary = BackupStatus(self.config_store.config_path).build_summary_report()
        self.card_watch.set_data(str(len(summary.get("watch_paths", []))), "Watched paths")
        self.card_files.set_data(str(summary.get("tracked_files", 0)), "Tracked files")
        self.card_deleted.set_data(str(summary.get("trash_files", 0)), "Deleted copies")
        self.card_sync.set_data(summary.get("last_sync") or "-", summary.get("last_log_line") or "No log yet")

    def refresh_watch_list(self) -> None:
        current = self.selected_watch_path()
        self.watch_list.clear()
        if not self.config_store.exists():
            return

        for path in self.config_store.load().get("watch_paths", []):
            item = QListWidgetItem(path)
            item.setToolTip(path)
            self.watch_list.addItem(item)

        if self.watch_list.count() == 0:
            return

        for index in range(self.watch_list.count()):
            if self.watch_list.item(index).text() == current:
                self.watch_list.setCurrentRow(index)
                return
        self.watch_list.setCurrentRow(0)

    def refresh_selected_path_views(self) -> None:
        if not self.config_store.exists():
            self.path_meta.setText("No config yet")
            self.path_report.setPlainText("No config yet.")
            self.files_meta.setText("No config yet")
            self.files_summary.setText("Create the ABK config first.")
            self.files_full_path.setPlainText("Full selected path will appear here.")
            self.deleted_full_path.setPlainText("Full selected deleted path will appear here.")
            self.snapshot_full_path.setPlainText("Full selected snapshot path will appear here.")
            self.folder_table.setRowCount(0)
            self.overview_table.setRowCount(0)
            return

        status = BackupStatus(self.config_store.config_path)
        selected = self.selected_watch_path()
        if not selected:
            self.path_meta.setText("Overview of all watched paths")
            self.path_report.setPlainText(status.render_summary_report())
            self.files_meta.setText("No folder selected")
            self.files_summary.setText("Choose a watched folder from the left side to inspect files.")
            self.files_full_path.setPlainText("Full selected path will appear here.")
            self.folder_table.setRowCount(0)
            self.overview_table.setRowCount(0)
            return

        selected_path = Path(selected).expanduser()
        selected_type = "Folder" if selected_path.is_dir() else "File"
        self.path_meta.setText(f"{selected_type}: {selected}")
        if selected_path.is_dir():
            self.path_report.setPlainText(self.build_short_folder_summary(status, selected_path))
            self.files_meta.setText(f"Folder files: {selected}")
            self.files_summary.setText(self.build_files_summary(status, selected_path))
        else:
            self.path_report.setPlainText(status.render_path_report(selected))
            self.files_meta.setText(f"Selected file: {selected}")
            self.files_summary.setText("Detailed file table is shown only for watched folders.")
            self.files_full_path.setPlainText(selected)
        self.populate_folder_table(status, selected, self.folder_table, absolute_paths=True)
        self.populate_folder_table(status, selected, self.overview_table, absolute_paths=False)

    def build_short_folder_summary(self, status: BackupStatus, folder: Path) -> str:
        rows = status._collect_folder_rows(folder.resolve())
        summary = status._summarize_rows(rows)
        return "\n".join(
            [
                f"Folder: {folder}",
                f"Files: {summary['files']}",
                f"Live: {summary['live']}",
                f"Backed up: {summary['backed_up']}",
                f"Deleted in source: {summary['deleted']}",
                f"Missing backup: {summary['missing_backup']}",
            ]
        )

    def build_files_summary(self, status: BackupStatus, folder: Path) -> str:
        rows = status._collect_folder_rows(folder.resolve())
        summary = status._summarize_rows(rows)
        return (
            f"{summary['files']} files total. "
            f"{summary['live']} live. "
            f"{summary['backed_up']} backed up. "
            f"{summary['deleted']} deleted from source. "
            f"{summary['missing_backup']} missing backup."
        )

    def populate_folder_table(
        self,
        status: BackupStatus,
        selected: str,
        table: QTableWidget,
        absolute_paths: bool,
    ) -> None:
        path = Path(selected).expanduser()
        if not path.exists() or not path.is_dir():
            table.setRowCount(0)
            return

        rows = status._collect_folder_rows(path.resolve())
        table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            if absolute_paths:
                full_path = str(path.resolve() / row["display_path"])
                path_value = full_path
            else:
                path_value = row["display_path"]

            values = [path_value, row["state"], row["backup"], row["deleted"]]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                if column == 1:
                    if value == "live+backed-up":
                        item.setForeground(QColor("#15803d"))
                    elif value == "live-not-backed-up":
                        item.setForeground(QColor("#b45309"))
                    elif value == "deleted-from-source":
                        item.setForeground(QColor("#b91c1c"))
                table.setItem(row_index, column, item)

    def refresh_deleted_table(self) -> None:
        self.deleted_table.setRowCount(0)
        self.selected_deleted_original = None
        if not self.config_store.exists():
            return

        restorer = BackupRestorer(self.config_store.config_path)
        matches = restorer.list_deleted()
        self.deleted_table.setRowCount(len(matches))

        for row_index, match in enumerate(matches):
            original = self.deleted_original_path(match)
            values = [original, str(match), match.parent.name]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.deleted_table.setItem(row_index, column, item)

    def deleted_original_path(self, deleted_path: Path) -> str:
        if not self.config_store.exists():
            return str(deleted_path)

        config = self.config_store.load()
        watch_paths = [Path(path).expanduser().resolve() for path in config.get("watch_paths", [])]
        trash_root = Path(config["backup_root"]).expanduser() / "trash"

        try:
            relative = deleted_path.relative_to(trash_root)
        except Exception:
            return str(deleted_path)

        parts = relative.parts[1:]
        if not parts:
            return str(deleted_path)

        alias = parts[0]
        remainder = parts[1:]

        alias_map: dict[str, Path] = {}
        used: dict[str, int] = {}
        for watch_path in sorted(watch_paths, key=lambda item: str(item)):
            base = watch_path.name or watch_path.anchor.strip("/") or "root"
            count = used.get(base, 0)
            resolved_alias = base if count == 0 else f"{base}-{count + 1}"
            used[base] = count + 1
            alias_map[resolved_alias] = watch_path

        root = alias_map.get(alias)
        if not root:
            return str(deleted_path)
        return str(root.joinpath(*remainder))

    def on_deleted_selection_changed(self) -> None:
        rows = self.deleted_table.selectionModel().selectedRows()
        if not rows:
            self.selected_deleted_original = None
            self.deleted_full_path.setPlainText("Full selected deleted path will appear here.")
            return
        self.selected_deleted_original = self.deleted_table.item(rows[0].row(), 0).text()
        deleted_copy = self.deleted_table.item(rows[0].row(), 1).text()
        self.deleted_full_path.setPlainText(
            f"Original:\n{self.selected_deleted_original}\n\nDeleted copy:\n{deleted_copy}"
        )

    def refresh_snapshot_table(self) -> None:
        self.snapshot_table.setRowCount(0)
        if not self.config_store.exists():
            return

        config = self.config_store.load()
        snapshots_root = Path(config.get("backup_root", "")).expanduser() / "snapshots"
        if not snapshots_root.exists():
            return

        snapshot_dirs = sorted(
            [path for path in snapshots_root.rglob("*") if path.is_dir() and any(path.iterdir())],
            reverse=True,
        )
        rows = []
        for snapshot in snapshot_dirs[:100]:
            file_count = sum(1 for item in snapshot.rglob("*") if item.is_file())
            rows.append((str(snapshot.relative_to(snapshots_root)), str(file_count), self.modified_time(snapshot)))

        self.snapshot_table.setRowCount(len(rows))
        for row_index, row in enumerate(rows):
            for column, value in enumerate(row):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.snapshot_table.setItem(row_index, column, item)

    def on_files_selection_changed(self) -> None:
        rows = self.folder_table.selectionModel().selectedRows()
        if not rows:
            self.files_full_path.setPlainText("Full selected path will appear here.")
            return
        full_path = self.folder_table.item(rows[0].row(), 0).text()
        self.files_full_path.setPlainText(full_path)

    def on_overview_selection_changed(self) -> None:
        rows = self.overview_table.selectionModel().selectedRows()
        if not rows:
            return
        relative_path = self.overview_table.item(rows[0].row(), 0).text()
        selected = self.selected_watch_path()
        if not selected:
            return
        full_path = str(Path(selected).expanduser().resolve() / relative_path)
        self.files_full_path.setPlainText(full_path)

    def on_snapshot_selection_changed(self) -> None:
        rows = self.snapshot_table.selectionModel().selectedRows()
        if not rows:
            self.snapshot_full_path.setPlainText("Full selected snapshot path will appear here.")
            return
        full_path = self.snapshot_table.item(rows[0].row(), 0).text()
        self.snapshot_full_path.setPlainText(full_path)

    def refresh_logs(self) -> None:
        self.log_view.setPlainText("")
        self.activity_view.setPlainText("")
        if not self.config_store.exists():
            return

        config = self.config_store.load()
        log_path = Path(config.get("log_file", "")).expanduser()
        activity_path = Path(config.get("backup_root", "")).expanduser() / "history" / "activity.log"

        if log_path.exists():
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            self.log_view.setPlainText("\n".join(lines[-80:]) if lines else "Watcher log is empty.")
        else:
            self.log_view.setPlainText("Watcher log not created yet.")

        if activity_path.exists():
            lines = activity_path.read_text(encoding="utf-8", errors="replace").splitlines()
            self.activity_view.setPlainText("\n".join(lines[-80:]) if lines else "Activity journal is empty.")
        else:
            self.activity_view.setPlainText("Activity journal not created yet.")

    def refresh_settings_fields(self) -> None:
        if not self.config_store.exists():
            self.poll_input.clear()
            self.settle_input.clear()
            self.git_remote_input.clear()
            self.git_branch_input.clear()
            return

        config = self.config_store.load()
        self.poll_input.setText(str(config.get("poll_interval_seconds", 20)))
        self.settle_input.setText(str(config.get("settle_seconds", 5)))
        git_backup = config.get("git_backup", {})
        self.git_remote_input.setText(git_backup.get("remote_url", ""))
        self.git_branch_input.setText(git_backup.get("branch", "main"))

    def create_config(self) -> None:
        if self.config_store.exists():
            QMessageBox.information(self, "Config Exists", "ABK config already exists.")
            return

        folder = QFileDialog.getExistingDirectory(self, "Choose First Folder To Watch")
        if not folder:
            return

        try:
            self.config_store.create(folder)
        except Exception as exc:
            QMessageBox.critical(self, "Create Failed", str(exc))
            return

        self.refresh_all()

    def add_folder(self) -> None:
        if not self.ensure_config():
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose Folder To Add")
        if folder:
            self.add_paths([folder])

    def add_file(self) -> None:
        if not self.ensure_config():
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Choose File To Add")
        if file_path:
            self.add_paths([file_path])

    def add_paths(self, paths: list[str]) -> None:
        try:
            added, skipped = self.config_store.add_watch_paths(paths)
        except Exception as exc:
            QMessageBox.critical(self, "Add Failed", str(exc))
            return

        parts = []
        if added:
            parts.append("Added:\n" + "\n".join(added))
        if skipped:
            parts.append("Already watched:\n" + "\n".join(skipped))
        parts.append("Restart service to apply changes.")
        QMessageBox.information(self, "Updated", "\n\n".join(parts))
        self.refresh_all()

    def remove_selected_path(self) -> None:
        if not self.ensure_config():
            return
        selected = self.selected_watch_path()
        if not selected:
            QMessageBox.information(self, "No Selection", "Select a watched path first.")
            return
        if QMessageBox.question(self, "Remove Path", f"Remove this watched path?\n\n{selected}") != QMessageBox.StandardButton.Yes:
            return

        try:
            removed = self.config_store.remove_watch_path(selected)
        except Exception as exc:
            QMessageBox.critical(self, "Remove Failed", str(exc))
            return

        if removed:
            QMessageBox.information(self, "Removed", "Path removed. Restart service to apply it.")
            self.refresh_all()

    def restore_selected_current(self) -> None:
        if not self.ensure_config():
            return
        selected = self.selected_watch_path()
        if not selected:
            QMessageBox.information(self, "No Selection", "Select a watched path first.")
            return

        try:
            restored = BackupRestorer(self.config_store.config_path).restore_latest(selected)
        except Exception as exc:
            QMessageBox.critical(self, "Restore Failed", str(exc))
            return

        QMessageBox.information(self, "Restored", f"Restored latest backup to:\n{restored}")

    def restore_selected_deleted(self) -> None:
        if not self.ensure_config():
            return
        target = self.selected_deleted_original or self.selected_watch_path()
        if not target:
            QMessageBox.information(self, "No Selection", "Select a deleted item or watched path first.")
            return

        try:
            source, restored = BackupRestorer(self.config_store.config_path).restore_deleted(target)
        except Exception as exc:
            QMessageBox.critical(self, "Restore Deleted Failed", str(exc))
            return

        QMessageBox.information(self, "Restored", f"Restored from:\n{source}\n\nto:\n{restored}")
        self.refresh_all()

    def save_settings(self) -> None:
        if not self.ensure_config():
            return
        try:
            self.config_store.update_settings(
                self.poll_input.text(),
                self.settle_input.text(),
                self.git_remote_input.text(),
                self.git_branch_input.text(),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Save Failed", str(exc))
            return

        QMessageBox.information(self, "Saved", "Settings updated. Restart service to apply them.")
        self.refresh_all()

    def run_service_command(self, command: str) -> None:
        try:
            result = subprocess.run(
                ["systemctl", "--user", command, SERVICE_NAME],
                check=True,
                capture_output=True,
                text=True,
            )
        except subprocess.CalledProcessError as exc:
            QMessageBox.critical(self, "Service Failed", exc.stderr or exc.stdout or str(exc))
            return

        QMessageBox.information(self, "Service", result.stdout.strip() or f"{command} completed.")
        self.refresh_all()

    def read_service_state(self) -> str:
        try:
            result = subprocess.run(
                ["systemctl", "--user", "is-active", SERVICE_NAME],
                check=False,
                capture_output=True,
                text=True,
            )
        except OSError as exc:
            return f"unavailable ({exc})"
        return result.stdout.strip() or result.stderr.strip() or "unknown"

    def open_backup_folder(self) -> None:
        if not self.ensure_config():
            return
        config = self.config_store.load()
        self.open_path(Path(config.get("backup_root", "")).expanduser())

    def open_config_file(self) -> None:
        self.open_path(self.config_store.config_path)

    def open_path(self, path: Path) -> None:
        try:
            subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            QMessageBox.critical(self, "Open Failed", str(exc))

    def ensure_config(self) -> bool:
        if self.config_store.exists():
            return True
        QMessageBox.information(self, "No Config", "Create the ABK config first.")
        return False

    @staticmethod
    def modified_time(path: Path) -> str:
        return datetime.fromtimestamp(path.stat().st_mtime).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("ABK Manager")
    window = ABKManagerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
