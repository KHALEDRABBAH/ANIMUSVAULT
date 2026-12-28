"""Webpage discovery and authentication prompt dialogs."""

import html
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)
from pyside6_fluent_ui.style import set_fluent_property
from ui._shared import _tr
from engine.utils import fmt_size


class DiscoveryDialog(QDialog):
    """Section 8: page-content selection UI. The user explicitly chooses
    what gets downloaded — nothing is silently fetched."""

    def __init__(self, discovery_result, parent=None):
        super().__init__(parent)
        from discovery.models import ResourceKind
        self._RK = ResourceKind
        self.result = discovery_result
        self.selected = []          # list[DiscoveredResource] chosen by the user
        self.setWindowTitle("Target Intel · Extractable Content")
        self.setMinimumSize(760, 540)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(10)

        downloadable = discovery_result.downloadable
        header = QLabel(f"<b>{discovery_result.page_title or discovery_result.page_url}</b>")
        header.setWordWrap(True)
        lay.addWidget(header)
        extra = len(discovery_result.resources) - len(downloadable)
        sub = QLabel(f"{len(downloadable)} extractable resources found"
                     + (f" · {extra} page links/embeds" if extra > 0 else ""))
        sub.setStyleSheet(f"color:{"#A5A2A3"};font-size:12px;")
        lay.addWidget(sub)

        # ---- filter bar ----
        filters = QHBoxLayout()
        b_all = QPushButton(_tr("Select All")); b_all.clicked.connect(lambda: self._set_all(True))
        b_none = QPushButton(_tr("Select None")); b_none.clicked.connect(lambda: self._set_all(False))
        filters.addWidget(b_all)
        filters.addWidget(b_none)
        for kind, label in ((ResourceKind.VIDEO, _tr("Videos")), (ResourceKind.AUDIO, _tr("Audio")),
                            (ResourceKind.DOCUMENT, _tr("Documents")), (ResourceKind.IMAGE, _tr("Images")),
                            (ResourceKind.ARCHIVE, _tr("Archives"))):
            if any(r.kind is kind for r in downloadable):
                b = QPushButton(label)
                b.clicked.connect(lambda _, k=kind: self._select_kind(k))
                filters.addWidget(b)
        filters.addStretch()
        lay.addLayout(filters)

        # ---- search filter (section 7) ----
        from PySide6.QtWidgets import QLineEdit as _QLE
        self._search = _QLE()
        self._search.setPlaceholderText("Filter targets by name, type, or domain…")
        self._search.textChanged.connect(self._apply_filter)
        lay.addWidget(self._search)

        # ---- resource list ----
        from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem
        self._tree = QTreeWidget()
        self._tree.setHeaderLabels(["Name", "Type", "Size", "Source", "Found via"])
        self._tree.setRootIsDecorated(False)
        self._tree.setAlternatingRowColors(True)
        self._tree.setColumnWidth(0, 320)
        self._tree.itemSelectionChanged.connect(self._show_details)
        lay.addWidget(self._tree, 1)

        self._items = []
        for res in discovery_result.resources:
            if not res.kind.selectable and res.kind is not ResourceKind.WEBPAGE:
                continue
            size_str = fmt_size(res.size) if res.size else "—"
            type_str = res.kind.value.replace("_", " ").title()
            info = res.discovery_method
            if res.auth_required:
                info += " · login required"
            item = QTreeWidgetItem([res.name, type_str, size_str, res.source_domain, info])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            # webpages/embeds are visible but never pre-selected
            item.setCheckState(0, Qt.Checked if res.kind.selectable else Qt.Unchecked)
            item.setData(0, Qt.UserRole, res)
            self._tree.addTopLevelItem(item)
            self._items.append(item)
        if not self._items:
            note = QLabel("No extractable resources were detected on this target.")
            note.setStyleSheet(f"color:{"#A5A2A3"};")
            lay.insertWidget(3, note)

        # ---- details pane (why it was classified) ----
        self._details = QLabel("")
        self._details.setWordWrap(True)
        self._details.setStyleSheet(
            f"color:{"#A5A2A3"};font-size:11px;background-color:{"#121316"};"
            "border-radius:6px;padding:8px;")
        self._details.setMinimumHeight(52)
        lay.addWidget(self._details)

        # ---- buttons ----
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton(_tr("Cancel")); cancel.clicked.connect(self.reject)
        download = QPushButton(" Extract Selected")
        set_fluent_property(download, "fluentAppearance", "primary")
        download.clicked.connect(self._accept_selection)
        btns.addWidget(cancel)
        btns.addWidget(download)
        lay.addLayout(btns)

    def _set_all(self, checked: bool):
        state = Qt.Checked if checked else Qt.Unchecked
        for item in self._items:
            res = item.data(0, Qt.UserRole)
            if res.kind.selectable:
                item.setCheckState(0, state)

    def _apply_filter(self, text: str):
        """Hide rows that don't match the search text (name/type/domain)."""
        t = (text or "").strip().lower()
        for item in self._items:
            if not t:
                item.setHidden(False)
                continue
            res = item.data(0, Qt.UserRole)
            haystack = " ".join([res.name, res.kind.value,
                                  res.source_domain]).lower()
            item.setHidden(t not in haystack)

    def _select_kind(self, kind):
        for item in self._items:
            res = item.data(0, Qt.UserRole)
            if res.kind.selectable:
                item.setCheckState(0, Qt.Checked if res.kind is kind else Qt.Unchecked)

    def _show_details(self):
        items = self._tree.selectedItems()
        if not items:
            self._details.setText("")
            return
        res = items[0].data(0, Qt.UserRole)
        conf = res.confidence.value if hasattr(res.confidence, "value") else str(res.confidence)
        lines = [
            f"<b>{res.name}</b> — {res.url}",
            f"Classified as <b>{res.kind.value}</b> (confidence: {conf}; {res.detail or 'no details'}).",
            f"Discovered via: {res.discovery_method or 'unknown'} · Domain: {res.source_domain}",
        ]
        if res.auth_required:
            lines.append("Authentication appears to be required for this resource.")
        if not res.directly_downloadable:
            lines.append("This may not be directly downloadable in its current form.")
        if res.formats:
            lines.append("Alternate formats/URLs: " + ", ".join(l for l, _ in res.formats))
        self._details.setText("<br>".join(lines))

    def _accept_selection(self):
        self.selected = []
        for item in self._items:
            if item.checkState(0) == Qt.Checked:
                res = item.data(0, Qt.UserRole)
                if res.kind.selectable:
                    self.selected.append(res)
        if self.selected:
            self.accept()
        else:
            self.reject()


class AuthPromptDialog(QDialog):
    """Section 9: authentication choice for a protected resource.

    Three legitimate workflows — no bypassing, no plaintext storage."""

    OPEN_SIGN_IN = "open_sign_in"        # legacy: isolated browser, user logs in
    USE_DEFAULT_BROWSER = "use_default_browser"
    USE_ISOLATED_BROWSER = "use_isolated_browser"
    USE_SESSION = "use_session"          # reuse a previously captured session
    ENTER_CREDENTIALS = "enter_credentials"  # secure dialog -> DPAPI store
    CANCELLED = "cancelled"

    def __init__(self, domain: str, has_saved_session: bool, parent=None, browser_only=False):
        super().__init__(parent)
        self.choice = AuthPromptDialog.CANCELLED
        self.username = ""
        self.password = ""
        self.remember = False

        self.setWindowTitle(
            _tr("SharePoint Sign-In") if browser_only else _tr("Sign-In Required")
        )
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        title = QLabel(
            f"{_tr('Sign in to your organization account for')} <b>{html.escape(domain)}</b>"
            if browser_only else f"Authentication required for <b>{html.escape(domain)}</b>"
        )
        title.setWordWrap(True)
        lay.addWidget(title)
        note = QLabel(
            _tr("Default browser: after signing in, open the ANIMUSVAULT extension and click 'Send current SharePoint session'. The isolated window returns the session automatically. Your organization's SSO and MFA are supported.")
            if browser_only else
            "Choose how you want to sign in. Your credentials are never "
            "stored in plain text and never appear in logs."
        )
        note.setStyleSheet(f"color:{"#A5A2A3"};font-size:11px;")
        note.setWordWrap(True)
        lay.addWidget(note)

        btns = QVBoxLayout()
        btns.setSpacing(8)

        if browser_only:
            b_default = QPushButton("  " + _tr("Open in Default Browser"))
            b_default.setToolTip(
                "Sign in in your usual browser, then open the ANIMUSVAULT extension "
                "and choose 'Send current SharePoint session'."
            )
            b_default.clicked.connect(
                lambda: self._choose(AuthPromptDialog.USE_DEFAULT_BROWSER)
            )
            btns.addWidget(b_default)

            b_isolated = QPushButton("  " + _tr("Open Isolated Sign-In Window"))
            b_isolated.setToolTip(
                "Opens a separate sign-in window. ANIMUSVAULT captures the session "
                "after you sign in; the browser closes when finished."
            )
            b_isolated.clicked.connect(
                lambda: self._choose(AuthPromptDialog.USE_ISOLATED_BROWSER)
            )
            btns.addWidget(b_isolated)
        else:
            b_browser = QPushButton("  " + _tr("Open Sign-In Page"))
            b_browser.setToolTip("A browser window opens; you sign in yourself and the "
                                 "session is captured. Most secure option.")
            b_browser.clicked.connect(lambda: self._choose(AuthPromptDialog.OPEN_SIGN_IN))
            btns.addWidget(b_browser)

        if has_saved_session:
            b_session = QPushButton(" " + _tr("Use Existing Browser Session"))
            b_session.setToolTip("Reuse the session you previously signed in with.")
            b_session.clicked.connect(lambda: self._choose(AuthPromptDialog.USE_SESSION))
            btns.addWidget(b_session)

        if not browser_only:
            b_creds = QPushButton("  " + _tr("Enter Credentials"))
            b_creds.setToolTip("Provide username/password; they are encrypted with "
                               "Windows DPAPI if you choose to remember them.")
            b_creds.clicked.connect(self._show_credential_form)
            btns.addWidget(b_creds)

        lay.addLayout(btns)

        # credential form (hidden until requested)
        self._form = QFrame()
        self._form.setVisible(False)
        flay = QGridLayout(self._form)
        flay.addWidget(QLabel("Username:"), 0, 0)
        self._user_edit = QLineEdit()
        flay.addWidget(self._user_edit, 0, 1)
        flay.addWidget(QLabel("Password:"), 1, 0)
        self._pass_edit = QLineEdit()
        self._pass_edit.setEchoMode(QLineEdit.Password)
        flay.addWidget(self._pass_edit, 1, 1)
        self._remember_cb = QCheckBox("Remember (encrypted with Windows DPAPI)")
        flay.addWidget(self._remember_cb, 2, 0, 1, 2)
        b_ok = QPushButton("  Continue")
        set_fluent_property(b_ok, "fluentAppearance", "primary")
        b_ok.clicked.connect(self._submit_credentials)
        flay.addWidget(b_ok, 3, 0, 1, 2)
        if not browser_only:
            lay.addWidget(self._form)

        cancel = QPushButton(_tr("Cancel"))
        cancel.clicked.connect(self.reject)
        lay.addWidget(cancel)

    def _choose(self, choice: str):
        self.choice = choice
        self.accept()

    def _show_credential_form(self):
        self._form.setVisible(True)
        self._user_edit.setFocus()

    def _submit_credentials(self):
        if not self._user_edit.text().strip() or not self._pass_edit.text():
            return
        self.username = self._user_edit.text().strip()
        self.password = self._pass_edit.text()
        self.remember = self._remember_cb.isChecked()
        # wipe the widgets immediately — the strings above are the only copy
        self._pass_edit.clear()
        self.choice = AuthPromptDialog.ENTER_CREDENTIALS
        self.accept()


__all__ = ['DiscoveryDialog', 'AuthPromptDialog']
