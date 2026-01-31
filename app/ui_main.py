"""PySide6-based desktop UI for SJ LAW FIRM IPTakedown."""

from __future__ import annotations

import json
import uuid

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from PySide6.QtWidgets import QApplication, QMainWindow
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import engine_api
from .engine_api import EngineAPIError


class ErrorDialog(QDialog):
    def __init__(self, summary: str, details: Optional[str] = None, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Oops")
        self.setLayout(QVBoxLayout())
        self.layout().addWidget(QLabel(summary))
        self._details = QPlainTextEdit(details or "")
        self._details.setReadOnly(True)
        self._details.hide()
        if details:
            toggle = QPushButton("Show Details")
            toggle.clicked.connect(self._toggle_details)
            self.layout().addWidget(toggle)
            self.layout().addWidget(self._details)
        else:
            self._details = QPlainTextEdit()
        self.setFixedWidth(420)
        self.setModal(True)

    def _toggle_details(self) -> None:
        visible = self._details.isVisible()
        self._details.setVisible(not visible)


class AuthorityDialog(QDialog):
    def __init__(self, parent: QWidget, client_id: str, work_id: str):
        super().__init__(parent)
        self.setWindowTitle("Create / Update Authority")
        self.payload: Optional[Dict[str, Any]] = None
        self.setLayout(QVBoxLayout())
        form = QFormLayout()
        self.authority_id = QLineEdit(f"authority-{uuid.uuid4().hex[:6]}")
        self.client_id = QLineEdit(client_id)
        self.work_id = QLineEdit(work_id)
        self.signed_at = QLineEdit(datetime.utcnow().isoformat() + "Z")
        self.expires_at = QLineEdit((datetime.utcnow().replace(year=datetime.utcnow().year + 5)).isoformat() + "Z")
        self.document_ref = QLineEdit("authority-doc")
        self.scope_editor = QPlainTextEdit(
            json.dumps(
                {
                    "action_types": ["takedown"],
                    "work_ids": [work_id] if work_id else [],
                },
                indent=2,
            )
        )
        form.addRow("Authority ID", self.authority_id)
        form.addRow("Client ID", self.client_id)
        form.addRow("Work ID", self.work_id)
        form.addRow("Signed At (ISO8601)", self.signed_at)
        form.addRow("Expires At (ISO8601)", self.expires_at)
        form.addRow("Document Ref", self.document_ref)
        form.addRow("Scope (JSON)", self.scope_editor)
        self.layout().addLayout(form)
        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #b71c1c;")
        self.layout().addWidget(self.error_label)
        buttons = QHBoxLayout()
        ok_btn = QPushButton("Create / Update")
        ok_btn.clicked.connect(self._on_ok)
        buttons.addWidget(ok_btn)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        self.layout().addLayout(buttons)

    def _on_ok(self) -> None:
        try:
            scope = json.loads(self.scope_editor.toPlainText())
            if not isinstance(scope, dict):
                raise ValueError("Scope must be a JSON object.")
        except Exception as exc:
            self.error_label.setText(f"Invalid scope: {exc}")
            return
        self.payload = {
            "authority_id": self.authority_id.text().strip(),
            "client_id": self.client_id.text().strip(),
            "scope": scope,
            "signed_at": self.signed_at.text().strip(),
            "expires_at": self.expires_at.text().strip(),
            "document_ref": self.document_ref.text().strip(),
        }
        missing = [k for k, v in self.payload.items() if not v and k != "scope"]
        if missing:
            self.error_label.setText(f"Missing fields: {', '.join(missing)}")
            return
        self.accept()


class NoticeDraftDialog(QDialog):
    def __init__(
        self,
        parent: QWidget,
        clients: List[Dict[str, Any]],
        works: List[Dict[str, Any]],
        authorities: List[Dict[str, Any]],
        evidence_records: List[Dict[str, Any]],
    ):
        super().__init__(parent)
        self.setWindowTitle("Build Draft Notice")
        self.payload: Optional[Dict[str, Any]] = None
        self._works = works
        self._authorities = authorities
        self._evidence = evidence_records
        self.setLayout(QVBoxLayout())
        form = QFormLayout()
        self.notice_id = QLineEdit(str(uuid.uuid4()))
        self.client_combo = QComboBox()
        for client in clients:
            label = f"{client.get('name')} ({client.get('client_id')})"
            self.client_combo.addItem(label, client.get("client_id"))
        self.work_combo = QComboBox()
        self.authority_combo = QComboBox()
        self.evidence_combo = QComboBox()
        for record in evidence_records:
            label = f"{record['evidence_id']} ({'locked' if record.get('locked') else 'open'})"
            self.evidence_combo.addItem(label, record["evidence_id"])
        self.infringing_input = QLineEdit("https://example.com/infringement")
        self.provider_combo = QComboBox()
        self.provider_combo.addItem("google", "google")
        self.method_combo = QComboBox()
        self.method_combo.addItems(["email", "web_form"])
        self.provider_identifier = QLineEdit("notice-desktop")
        form.addRow("Notice ID", self.notice_id)
        form.addRow("Client", self.client_combo)
        form.addRow("Work", self.work_combo)
        form.addRow("Authority", self.authority_combo)
        form.addRow("Evidence", self.evidence_combo)
        form.addRow("Infringing URL", self.infringing_input)
        form.addRow("Provider", self.provider_combo)
        form.addRow("Method", self.method_combo)
        form.addRow("Provider Identifier", self.provider_identifier)
        self.layout().addLayout(form)
        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #b71c1c;")
        self.layout().addWidget(self.error_label)
        button_row = QHBoxLayout()
        create_btn = QPushButton("Build Draft")
        create_btn.clicked.connect(self._on_create)
        button_row.addWidget(create_btn)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(cancel_btn)
        self.layout().addLayout(button_row)
        self.client_combo.currentIndexChanged.connect(self._refresh_work_authority)
        self._refresh_work_authority()

    def _refresh_work_authority(self) -> None:
        client_id = self.client_combo.currentData()
        self.work_combo.clear()
        for work in self._works:
            if work.get("client_id") != client_id:
                continue
            label = f"{work.get('title', 'work')} ({work.get('work_id')})"
            self.work_combo.addItem(label, work.get("work_id"))
        self.authority_combo.clear()
        for authority in self._authorities:
            if authority.get("client_id") != client_id:
                continue
            label = f"{authority.get('authority_id')}"
            self.authority_combo.addItem(label, authority.get("authority_id"))

    def _on_create(self) -> None:
        if not self.client_combo.count():
            self.error_label.setText("Add a client first.")
            return
        if not self.work_combo.count() or not self.authority_combo.count():
            self.error_label.setText("Add works and authorities first.")
            return
        evidence_id = self.evidence_combo.currentData()
        record = next((rec for rec in self._evidence if rec["evidence_id"] == evidence_id), None)
        if not record or not record.get("locked"):
            self.error_label.setText("Select locked evidence.")
            return
        work_id = self.work_combo.currentData()
        authority_id = self.authority_combo.currentData()
        payload = {
            "notice_id": self.notice_id.text().strip(),
            "claim_type": "copyright_infringement",
            "copyrighted_works": [next((work.get("title") for work in self._works if work.get("work_id") == work_id), work_id)],
            "infringing_locations": [self.infringing_input.text().strip()],
            "evidence_package": {
                "state": "locked",
                "lock_hash": record.get("record_hash") or "",
                "evidence_ids": [record["evidence_id"]],
            },
            "provider_routing": {
                "provider_id": self.provider_combo.currentData(),
                "adapter_id": "generic_email_v1"
                if self.method_combo.currentText() == "email"
                else "generic_web_form_v1",
                "resolution_status": "provider_confirmed",
                "method": self.method_combo.currentText(),
                "provider_identifier": self.provider_identifier.text().strip(),
            },
            "statements": {
                "good_faith_belief": True,
                "accuracy_and_authority_under_penalty_of_perjury": True,
            },
            "client_id": self.client_combo.currentData(),
            "work_id": work_id,
            "authority_id": authority_id,
        }
        self.payload = payload
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, base_dir: str):
        super().__init__()
        self.setWindowTitle("IPTakedown - Lawyer Desktop")
        self.setMinimumSize(1000, 700)
        self._base_dir = base_dir
        self._clients_cache: List[Dict[str, Any]] = []
        self._matters_cache: List[Dict[str, Any]] = []
        self._works_cache: List[Dict[str, Any]] = []
        self._authorities_cache: List[Dict[str, Any]] = []
        self._last_send: Optional[Dict[str, Any]] = None
        self._ops_cache: Dict[str, Any] = {}
        self._evidence_records: List[Dict[str, Any]] = []
        engine_api.configure_engine(base_dir)
        self._setup_ui()
        self.refresh_all()

    def _setup_ui(self) -> None:
        container = QWidget()
        layout = QVBoxLayout()
        header = QHBoxLayout()
        header.addWidget(QLabel("Staff Initials:"))
        self.actor_id_input = QLineEdit("lawyer-desktop")
        header.addWidget(self.actor_id_input)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.refresh_all)
        header.addWidget(refresh_btn)
        header.addStretch()
        layout.addLayout(header)
        body = QHBoxLayout()
        self.nav_list = QListWidget()
        self.nav_list.addItems(
            [
                "Next Actions",
                "Select Matter",
                "Evidence Vault",
                "Notices (Manual)",
                "Send Queue (Manual)",
            ]
        )
        self.nav_list.setFixedWidth(160)
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        body.addWidget(self.nav_list)
        self.stack = QStackedWidget()
        self._home_page = self._build_home_page()
        self._matter_page = self._build_matter_page()
        self._evidence_page = self._build_evidence_page()
        self._notices_page = self._build_notices_page()
        self._send_page = self._build_send_page()
        for page in (
            self._home_page,
            self._matter_page,
            self._evidence_page,
            self._notices_page,
            self._send_page,
        ):
            self.stack.addWidget(page)
        body.addWidget(self.stack, stretch=1)
        layout.addLayout(body)
        container.setLayout(layout)
        self.setCentralWidget(container)
        self.nav_list.setCurrentRow(0)

    def refresh_all(self) -> None:
        try:
            dashboard = engine_api.ops_dashboard()
        except EngineAPIError as exc:
            self._show_error("Dashboard failed", str(exc))
            return
        self._ops_cache = dashboard.get("meta", {})
        self._update_dashboard(dashboard.get("counts", {}))
        self._refresh_registry()
        self._refresh_evidence()
        self._refresh_notices()
        self._refresh_send_center()

    def _update_dashboard(self, counts: Dict[str, int]) -> None:
        self.discovery_count.setText(str(counts.get("discovery_pending", 0)))
        self.matches_count.setText(str(counts.get("matches_pending", 0)))
        self.review_count.setText(str(counts.get("notices_in_review", 0)))
        self.approved_count.setText(str(counts.get("notices_approved", 0)))
        self.queue_count.setText(str(counts.get("send_queue", 0)))

    def _setup_big_button(self, label: str, target_index: int) -> QPushButton:
        btn = QPushButton(label)
        btn.setMinimumHeight(70)
        btn.setFont(QFont(btn.font().family(), 12, QFont.Bold))
        btn.clicked.connect(lambda: self.nav_list.setCurrentRow(target_index))
        return btn

    def _build_home_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout()
        self.matter_status_title = QLabel("")
        self.matter_status_title.setStyleSheet("font-weight: 600;")
        self.matter_status_hint = QLabel("")
        self.matter_status_hint.setWordWrap(True)
        self.matter_status_path = QLabel("")
        self.matter_status_path.setWordWrap(True)
        layout.addWidget(self.matter_status_title)
        layout.addWidget(self.matter_status_hint)
        layout.addWidget(self.matter_status_path)
        counts = QHBoxLayout()
        self.discovery_count = QLabel("0")
        self.matches_count = QLabel("0")
        self.review_count = QLabel("0")
        self.approved_count = QLabel("0")
        self.queue_count = QLabel("0")
        for title, label in (
            ("Discovery", self.discovery_count),
            ("Matches", self.matches_count),
            ("In Review", self.review_count),
            ("Approved", self.approved_count),
            ("Send Queue", self.queue_count),
        ):
            stack = QVBoxLayout()
            stack.addWidget(QLabel(title))
            stack.addWidget(label)
            counts.addLayout(stack)
        layout.addLayout(counts)
        actions = QHBoxLayout()
        actions.addWidget(self._setup_big_button("Review Discovery", 1))
        actions.addWidget(self._setup_big_button("Review Matches", 3))
        actions.addWidget(self._setup_big_button("Send Approved Notice", 4))
        layout.addLayout(actions)
        page.setLayout(layout)
        return page

    def _build_matter_page(self) -> QWidget:
        page = QWidget()
        layout = QFormLayout()
        summary = QLabel(
            "Web vs Desktop responsibilities:\n"
            "- Web UI: create/select Clients, Matters, and Works.\n"
            "- Desktop: Evidence Vault + manual notices/send queue.\n"
            "- Refresh Desktop after Web UI updates."
        )
        summary.setWordWrap(True)
        layout.addRow(summary)
        self.client_combo = QComboBox()
        self.matter_combo = QComboBox()
        self.work_combo = QComboBox()
        self.authority_combo = QComboBox()
        layout.addRow("Client", self.client_combo)
        layout.addRow("Matter", self.matter_combo)
        layout.addRow("Work", self.work_combo)
        layout.addRow("Authority", self.authority_combo)
        btn = QPushButton("Create / Update Authority")
        btn.clicked.connect(self._create_authority)
        layout.addWidget(btn)
        page.setLayout(layout)
        self.client_combo.currentIndexChanged.connect(self._update_matter_dependents)
        self.matter_combo.currentIndexChanged.connect(self._update_active_matter_status)
        return page

    def _build_evidence_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout()
        btn_row = QHBoxLayout()
        add_btn = QPushButton("Add Evidence File…")
        add_btn.clicked.connect(self._add_evidence)
        lock_btn = QPushButton("Lock Selected Evidence")
        lock_btn.clicked.connect(self._lock_evidence)
        btn_row.addWidget(add_btn)
        btn_row.addWidget(lock_btn)
        layout.addLayout(btn_row)
        self.evidence_list = QListWidget()
        layout.addWidget(self.evidence_list)
        page.setLayout(layout)
        return page

    def _build_notices_page(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout()
        self.notices_list = QListWidget()
        self.notices_list.currentItemChanged.connect(self._on_notice_selected)
        layout.addWidget(self.notices_list, 1)
        side = QVBoxLayout()
        self.notice_status = QLabel("Select a notice")
        side.addWidget(self.notice_status)
        build_btn = QPushButton("Build Draft")
        build_btn.clicked.connect(self._build_notice)
        submit_btn = QPushButton("Submit for Review")
        submit_btn.clicked.connect(self._submit_notice)
        approve_btn = QPushButton("Approve")
        approve_btn.clicked.connect(self._approve_notice)
        side.addWidget(build_btn)
        side.addWidget(submit_btn)
        side.addWidget(approve_btn)
        layout.addLayout(side, 1)
        page.setLayout(layout)
        return page

    def _build_send_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout()
        layout.addWidget(QLabel("Approved notices"))
        self.approved_notices = QListWidget()
        layout.addWidget(self.approved_notices)
        send_btn = QPushButton("Prepare Takedown Notice")
        send_btn.clicked.connect(self._press_send)
        layout.addWidget(send_btn)
        self.routing_label = QLabel("Routing: –")
        layout.addWidget(self.routing_label)
        self.outbox_label = QLabel("Outbox Folder: –")
        layout.addWidget(self.outbox_label)
        self.payload_label = QLabel("Payload Hash: –")
        layout.addWidget(self.payload_label)
        layout.addWidget(QLabel("Human must submit manually (CAPTCHA may appear)."))
        layout.addWidget(QLabel("Open Send Intents"))
        self.send_intents_list = QListWidget()
        layout.addWidget(self.send_intents_list)
        layout.addWidget(QLabel("Confirm Send"))
        self.receipt_input = QPlainTextEdit()
        layout.addWidget(self.receipt_input)
        confirm_btn = QPushButton("Confirm Send")
        confirm_btn.clicked.connect(self._confirm_send)
        layout.addWidget(confirm_btn)
        self.confirmation_summary = QLabel("Waiting for confirmation")
        layout.addWidget(self.confirmation_summary)
        page.setLayout(layout)
        return page

    def _on_nav_changed(self, index: int) -> None:
        self.stack.setCurrentIndex(index)

    def _update_matter_dependents(self) -> None:
        client_id = self.client_combo.currentData()
        self.work_combo.clear()
        self.matter_combo.clear()
        self.authority_combo.clear()
        if not client_id:
            self._update_active_matter_status()
            return
        for work in self._works_cache:
            if work.get("client_id") != client_id:
                continue
            self.work_combo.addItem(work.get("work_id"), work.get("work_id"))
        for matter in self._matters_cache:
            if matter.get("client_id") != client_id:
                continue
            self.matter_combo.addItem(matter.get("matter_id"), matter.get("matter_id"))
        matching_authorities = [
            auth for auth in self._authorities_cache if auth.get("client_id") == client_id
        ]
        for authority in matching_authorities:
            self.authority_combo.addItem(authority.get("authority_id"), authority.get("authority_id"))
        self._update_active_matter_status()

    def _refresh_registry(self) -> None:
        try:
            self._clients_cache = engine_api.list_clients()
            self._matters_cache = engine_api.list_matters()
            self._works_cache = engine_api.list_works()
            self._authorities_cache = engine_api.list_authorities()
        except EngineAPIError as exc:
            self._show_error("Registry refresh failed", str(exc))
            return
        self.client_combo.clear()
        for client in self._clients_cache:
            label = f"{client.get('name')} ({client.get('client_id')})"
            self.client_combo.addItem(label, client.get("client_id"))
        if self.client_combo.count():
            self.client_combo.setCurrentIndex(0)
        self._update_matter_dependents()
        self._update_active_matter_status()

    def _rights_data_hint(self) -> str:
        base_rights = Path(self._base_dir) / "rights"
        repo_rights = Path(__file__).resolve().parents[1] / "data" / "rights"
        base_text = (
            f"Rights data: {base_rights / '*.json'}"
            if base_rights.exists()
            else f"Rights data: {base_rights} (missing)"
        )
        if repo_rights.exists():
            return f"{base_text}\nSeed source: {repo_rights / '*.json'}"
        return f"{base_text}\nSeed source: {repo_rights} (missing)"

    def _update_active_matter_status(self) -> None:
        matter_id = self.matter_combo.currentData() if hasattr(self, "matter_combo") else None
        if matter_id:
            self.matter_status_title.setText(f"Active Matter: {matter_id}")
            self.matter_status_hint.setText("")
        else:
            self.matter_status_title.setText("No active Matter selected.")
            self.matter_status_hint.setText(
                "Create/select a Matter in the Web UI (/matters) and then refresh here."
            )
        self.matter_status_path.setText(self._rights_data_hint())

    def _add_evidence(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select evidence file")
        if not path:
            return
        if not self._confirm("Add evidence for review?"):
            return
        try:
            engine_api.evidence_add_record(
                kind="text",
                source_type="manual_upload",
                source_ref=path,
                actor_id=self._actor_id(),
            )
        except EngineAPIError as exc:
            self._show_error("Evidence add failed", str(exc))
            return
        self._refresh_evidence()

    def _lock_evidence(self) -> None:
        item = self.evidence_list.currentItem()
        if not item:
            return
        if not self._confirm("Lock the selected evidence?"):
            return
        record = item.data(Qt.UserRole)
        try:
            engine_api.evidence_lock(record["evidence_id"], self._actor_id())
        except EngineAPIError as exc:
            self._show_error("Lock failed", str(exc))
            return
        self._refresh_evidence()

    def _refresh_evidence(self) -> None:
        try:
            raw = engine_api.evidence_list()
        except EngineAPIError as exc:
            self._show_error("Evidence refresh failed", str(exc))
            return
        self._evidence_records = raw
        self.evidence_list.clear()
        for entry in raw:
            text = f"{entry['evidence_id']} — {'locked' if entry.get('locked') else 'unlocked'}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, entry)
            self.evidence_list.addItem(item)

    def _build_notice(self) -> None:
        locked_evidence = [entry for entry in self._evidence_records if entry.get("locked")]
        if not locked_evidence:
            self._show_error("No locked evidence", "Lock discovery records before building a notice.")
            return
        dialog = NoticeDraftDialog(
            self,
            clients=self._clients_cache,
            works=self._works_cache,
            authorities=self._authorities_cache,
            evidence_records=locked_evidence,
        )
        if dialog.exec() != QDialog.Accepted or not dialog.payload:
            return
        try:
            engine_api.notice_build_draft(dialog.payload, self._actor_id())
        except EngineAPIError as exc:
            self._show_error("Build failed", str(exc))
            return
        self._refresh_notices()

    def _submit_notice(self) -> None:
        item = self.notices_list.currentItem()
        if not item or not self._confirm("Submit this notice for review?"):
            return
        notice_id = item.data(Qt.UserRole)
        try:
            engine_api.notice_submit_review(notice_id, self._actor_id())
        except EngineAPIError as exc:
            self._show_error("Submit failed", str(exc))
            return
        self._refresh_notices()

    def _approve_notice(self) -> None:
        item = self.notices_list.currentItem()
        if not item or not self._confirm("Approve this notice?"):
            return
        notice_id = item.data(Qt.UserRole)
        try:
            engine_api.notice_approve(notice_id, self._actor_id())
        except EngineAPIError as exc:
            self._show_error("Approve failed", str(exc))
            return
        self._refresh_notices()

    def _refresh_notices(self) -> None:
        notices = self._ops_cache.get("notices") or {}
        self.notices_list.clear()
        for notice_id, payload in notices.items():
            text = f"{notice_id} — {payload.get('state')}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, notice_id)
            self.notices_list.addItem(item)

    def _on_notice_selected(self, item: Optional[QListWidgetItem]) -> None:
        if not item:
            self.notice_status.setText("Select a notice")
            return
        notice_id = item.data(Qt.UserRole)
        notice = (self._ops_cache.get("notices") or {}).get(notice_id, {})
        self.notice_status.setText(f"Notice {notice_id} is {notice.get('state')}")

    def _press_send(self) -> None:
        selection = self.approved_notices.currentItem()
        if not selection or not self._confirm("Create a send intent for this notice?"):
            return
        notice_id = selection.data(Qt.UserRole)
        try:
            payload = engine_api.press_send(notice_id, self._actor_id())
        except EngineAPIError as exc:
            self._show_error("Press send failed", str(exc))
            return
        self._last_send = payload
        routing = payload.get("routing", {})
        self.routing_label.setText(f"Destination: {routing.get('routed_destination')}")
        self.outbox_label.setText(f"Outbox Folder: {payload.get('outbox_path')}")
        self.payload_label.setText(f"Payload Hash: {payload.get('payload_hash_sha256')}")
        self._refresh_send_center()
        self.refresh_all()

    def _confirm_send(self) -> None:
        if not self._last_send:
            self._show_error("No pending send", "Prepare Takedown Notice before confirming.")
            return
        if not self._confirm("Confirm the send with receipt data?"):
            return
        raw = self.receipt_input.toPlainText()
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            self._show_error("Invalid JSON", str(exc))
            return
        try:
            result = engine_api.confirm_send(self._last_send["send_id"], self._actor_id(), payload)
        except EngineAPIError as exc:
            self._show_error("Confirm failed", str(exc))
            return
        self.confirmation_summary.setText(f"Confirmed at {result.get('confirmed_at')}")
        self.receipt_input.clear()
        self._last_send = None
        self._refresh_send_center()
        self.refresh_all()

    def _refresh_send_center(self) -> None:
        notices = self._ops_cache.get("notices") or {}
        self.approved_notices.clear()
        for notice_id, payload in notices.items():
            if payload.get("state") == "approved":
                item = QListWidgetItem(notice_id)
                item.setData(Qt.UserRole, notice_id)
                self.approved_notices.addItem(item)
        intents = self._ops_cache.get("send_intents") or {}
        self.send_intents_list.clear()
        for send_id, intent in intents.items():
            item = QListWidgetItem(f"{send_id} — {intent.get('status')}")
            self.send_intents_list.addItem(item)

    def _create_authority(self) -> None:
        client_id = self.client_combo.currentData()
        work_id = self.work_combo.currentData()
        if not client_id or not work_id:
            self._show_error("Select context", "Choose a client and a work before creating an authority.")
            return
        dialog = AuthorityDialog(self, client_id or "", work_id or "")
        if dialog.exec() != QDialog.Accepted or not dialog.payload:
            return
        try:
            engine_api.register_authority(dialog.payload)
        except EngineAPIError as exc:
            self._show_error("Authority registration failed", str(exc))
            return
        self._refresh_registry()

    def _actor_id(self) -> str:
        text = self.actor_id_input.text().strip()
        return text if text else "lawyer-desktop"

    def _confirm(self, message: str) -> bool:
        result = QMessageBox.question(self, "Confirm", message, QMessageBox.Yes | QMessageBox.No)
        return result == QMessageBox.Yes

    def _show_error(self, title: str, details: str) -> None:
        dialog = ErrorDialog(title, details, self)
        dialog.exec()


def run_app(base_dir: str) -> None:
    app = QApplication([])
    window = MainWindow(base_dir)
    window.show()
    app.exec()
