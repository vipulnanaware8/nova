"""Main window: chat history, activity log with undo, linked accounts and settings."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QFrame, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from nova.config import Settings
from nova.core.actionlog import ActionLog
from nova.core.tools import ASK, BLOCKED, REGISTRY, SAFE
from nova.ui.widgets import ChatView, HomePage, NavTabs

# Edge neural voices Nova can speak with (personality & voice, CE-7)
VOICE_OPTIONS = {
    "en": [("en-IN-NeerjaNeural", "Neerja — Indian English, female"), ("en-IN-PrabhatNeural", "Prabhat — Indian English, male"),
           ("en-US-AvaNeural", "Ava — US English, female"), ("en-US-AndrewNeural", "Andrew — US English, male"),
           ("en-GB-SoniaNeural", "Sonia — British English, female"), ("en-GB-RyanNeural", "Ryan — British English, male")],
    "hi": [("hi-IN-SwaraNeural", "Swara — Hindi, female"), ("hi-IN-MadhurNeural", "Madhur — Hindi, male")],
    "mr": [("mr-IN-AarohiNeural", "Aarohi — Marathi, female"), ("mr-IN-ManoharNeural", "Manohar — Marathi, male")],
}


class MainWindow(QWidget):
    send_text = Signal(str)
    mic_clicked = Signal()
    stop_clicked = Signal()
    undo_clicked = Signal()
    settings_saved = Signal(dict)
    api_key_saved = Signal(str, str)  # provider, key
    google_import = Signal(str)
    google_connect = Signal()
    google_disconnect = Signal()
    ms_connect = Signal(str)
    ms_disconnect = Signal()
    cloud_sign_in = Signal(str, str, str)  # server url, email, password
    cloud_register = Signal(str, str, str, str)  # server url, email, name, password
    cloud_sign_out = Signal()
    cloud_google = Signal(str, str)  # server url, Google web client ID ("Continue with Google")
    cloud_google_id_changed = Signal(str)  # Google web client ID edited
    telegram_send_code = Signal(str, str, str)  # api id, api hash, phone
    telegram_verify = Signal(str, str)  # code, 2FA password
    telegram_disconnect = Signal()
    plugins_saved = Signal(list)
    automation_toggled = Signal(int, bool)
    automation_deleted = Signal(int)
    automation_run = Signal(int)
    voice_setup = Signal()
    voice_reset = Signal()
    voice_preview = Signal(str)  # Edge voice name
    family_add = Signal(str, str)  # name, adult|kid
    family_remove = Signal(str)  # member id
    dev_key_new = Signal()
    web_code = Signal()  # show a one-time code / QR to sign in to the web page on another device
    skill_install = Signal(str)  # catalog skill name
    skill_import = Signal(str)  # .nova file path
    skill_export = Signal(str)  # .nova file path
    plugin_add = Signal(str)  # catalog plug-in name

    theme_toggled = Signal()

    TAB_HOME, TAB_CHAT, TAB_ACTIVITY, TAB_AUTOMATIONS, TAB_ACCOUNTS, TAB_PLUGINS, TAB_SETTINGS = range(7)

    def __init__(self, settings: Settings, action_log: ActionLog, icon: QIcon):
        super().__init__()
        self.settings = settings
        self.action_log = action_log
        self.setWindowTitle("Nova")
        self.setWindowIcon(icon)
        self.setObjectName("mainWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.resize(1060, 760)

        self.theme_button = QPushButton("🌓  Theme", objectName="nav")
        self.theme_button.setToolTip("Switch light / dark")
        self.theme_button.clicked.connect(self.theme_toggled)
        tabs = NavTabs(footer=self.theme_button)
        self.home = HomePage(lambda: self.settings.user_name)
        self.home.action.connect(self.send_text)
        self.home.orb_clicked.connect(self.mic_clicked)
        tabs.addTab(self.home, "Home", "🏠")
        tabs.addTab(self._build_chat(), "Chat", "💬")
        tabs.addTab(self._pad(self._build_activity()), "Activity", "🕘")
        tabs.addTab(self._pad(self._build_automations()), "Automations", "⚙")
        tabs.addTab(self._scroll(self._build_accounts()), "Accounts", "👤")
        tabs.addTab(self._pad(self._build_plugins()), "Plugins", "🧩")
        tabs.addTab(self._scroll(self._build_settings()), "Settings", "🛠")
        tabs.currentChanged.connect(self._tab_changed)
        self.tabs = tabs
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(tabs)

    @staticmethod
    def _pad(w: QWidget) -> QWidget:
        w.layout().setContentsMargins(20, 20, 20, 20)
        return w

    @staticmethod
    def _scroll(w: QWidget) -> QScrollArea:
        w.layout().setContentsMargins(20, 20, 20, 20)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(w)
        return area

    def _tab_changed(self, index: int) -> None:
        if index == self.TAB_ACTIVITY:
            self.refresh_activity()
        elif index == self.TAB_AUTOMATIONS:
            self.refresh_automations()

    # --------------------------------------------------------- automations tab

    def _build_automations(self) -> QWidget:
        w = QWidget()
        hint = QLabel(
            "Create automations by asking Nova, for example: <i>\"When I connect my headphones, open Spotify\"</i>, "
            "<i>\"Every weekday at 9:30 open Outlook and Teams\"</i>, <i>\"When an email from my boss arrives, read "
            "it to me\"</i>, <i>\"When I get home Wi-Fi, turn on the living room light\"</i>."
        )
        hint.setWordWrap(True)
        hint.setObjectName("muted")
        self.auto_table = QTableWidget(0, 5)
        self.auto_table.setHorizontalHeaderLabels(["On", "Name", "When", "Do", "Last run"])
        self.auto_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.auto_table.verticalHeader().hide()
        self.auto_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.auto_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        run = QPushButton("Run now")
        run.clicked.connect(lambda: self._auto_action(self.automation_run.emit))
        delete = QPushButton("Delete")
        delete.clicked.connect(lambda: self._auto_action(self.automation_deleted.emit))
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_automations)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(refresh)
        row.addWidget(delete)
        row.addWidget(run)
        layout = QVBoxLayout(w)
        layout.addWidget(hint)
        layout.addWidget(self.auto_table, 1)
        layout.addLayout(row)
        return w

    def _auto_action(self, emit) -> None:
        r = self.auto_table.currentRow()
        if r >= 0:
            emit(int(self.auto_table.item(r, 1).data(256)))

    def refresh_automations(self) -> None:
        from nova.agents.automations import all_automations, describe

        rows = all_automations()
        self.auto_table.setRowCount(len(rows))
        for i, a in enumerate(rows):
            on = QCheckBox()
            on.setChecked(bool(a["enabled"]))
            on.toggled.connect(lambda checked, aid=a["id"]: self.automation_toggled.emit(aid, checked))
            self.auto_table.setCellWidget(i, 0, on)
            name = QTableWidgetItem(a["name"])
            name.setData(256, a["id"])
            self.auto_table.setItem(i, 1, name)
            self.auto_table.setItem(i, 2, QTableWidgetItem(describe(a["trigger"])))
            self.auto_table.setItem(i, 3, QTableWidgetItem(a["instruction"]))
            last = time.strftime("%d %b %H:%M", time.localtime(a["last_run"])) if a["last_run"] else "never"
            item = QTableWidgetItem(last)
            item.setToolTip(a["last_result"] or "")
            self.auto_table.setItem(i, 4, item)
        self.auto_table.resizeColumnToContents(1)
        self.auto_table.resizeColumnToContents(2)

    def show_tab(self, index: int) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.tabs.setCurrentIndex(index)

    # ---------------------------------------------------------------- chat tab

    def _build_chat(self) -> QWidget:
        w = QWidget()
        self.history = ChatView()
        self.status = QLabel("", objectName="muted")
        self.input = QLineEdit(objectName="chatInput")
        self.input.setPlaceholderText("Message Nova…  or tap the mic and speak")
        self.input.returnPressed.connect(self._send)
        send = QPushButton("➤", objectName="round")
        send.setToolTip("Send")
        send.setProperty("primary", True)
        send.clicked.connect(self._send)
        mic = QPushButton("🎤", objectName="round")
        mic.setToolTip("Speak a command")
        mic.clicked.connect(self.mic_clicked)
        stop = QPushButton("■", objectName="round")
        stop.setToolTip("Kill switch: stop whatever Nova is doing")
        stop.clicked.connect(self.stop_clicked)
        bar = QFrame(objectName="card")
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 8, 10, 8)
        row.addWidget(self.input, 1)
        row.addWidget(mic)
        row.addWidget(stop)
        row.addWidget(send)
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.addWidget(self.history, 1)
        layout.addWidget(self.status)
        layout.addWidget(bar)
        return w

    def _send(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.send_text.emit(text)

    def add_message(self, who: str, text: str, source: str = "") -> None:
        mine = who == "user"
        label = ("You" + (" 🎤" if source == "voice" else "")) if mine else self.settings.assistant_name
        self.history.add(who, text, f"{label} · {time.strftime('%H:%M')}")

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        self.home.set_status(text)

    # ------------------------------------------------------------ activity tab

    def _build_activity(self) -> QWidget:
        w = QWidget()
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time", "Action", "Details", "Result"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_activity)
        undo = QPushButton("Undo last action")
        undo.clicked.connect(self.undo_clicked)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(refresh)
        row.addWidget(undo)
        layout = QVBoxLayout(w)
        layout.addWidget(self.table, 1)
        layout.addLayout(row)
        return w

    def refresh_activity(self) -> None:
        rows = self.action_log.recent(200)
        self.table.setRowCount(len(rows))
        for i, a in enumerate(rows):
            status = "undone" if a.undone else ("" if a.ok else "failed")
            values = [
                time.strftime("%d %b %H:%M", time.localtime(a.ts)),
                a.tool,
                ", ".join(f"{k}={v}" for k, v in a.input.items()),
                (f"[{status}] " if status else "") + a.result,
            ]
            for j, v in enumerate(values):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.resizeColumnToContents(0)
        self.table.resizeColumnToContents(1)

    # ------------------------------------------------------------ accounts tab

    def _build_accounts(self) -> QWidget:
        s = self.settings
        w = QWidget()
        layout = QVBoxLayout(w)

        # Google
        g = QGroupBox("Google — Gmail, Calendar, Drive, Contacts")
        gl = QVBoxLayout(g)
        self.google_status = QLabel()
        g_import = QPushButton("Import OAuth client file...")
        g_import.setToolTip("The client_secret_....json you download from Google Cloud Console (Desktop app)")
        g_import.clicked.connect(self._pick_google_file)
        self.google_btn = QPushButton("Connect Google")
        self.google_btn.setObjectName("primary")
        self.google_btn.clicked.connect(
            lambda: self.google_disconnect.emit() if self._google_linked else self.google_connect.emit())
        row = QHBoxLayout()
        row.addWidget(self.google_status, 1)
        row.addWidget(g_import)
        row.addWidget(self.google_btn)
        gl.addLayout(row)
        g_help = QLabel("One-time setup: see docs/SETUP.md → 'Link Google'. Nova asks only for the permissions it uses.")
        g_help.setObjectName("muted")
        g_help.setWordWrap(True)
        gl.addWidget(g_help)
        layout.addWidget(g)
        self._google_linked = False

        # Microsoft
        m = QGroupBox("Microsoft — Outlook mail & calendar, Teams meetings, OneDrive, To Do")
        ml = QVBoxLayout(m)
        self.ms_client = QLineEdit(s.ms_client_id)
        self.ms_client.setPlaceholderText("Azure app (client) ID, e.g. 1a2b3c4d-....")
        self.ms_status = QLabel()
        self.ms_btn = QPushButton("Connect Microsoft")
        self.ms_btn.setObjectName("primary")
        self.ms_btn.clicked.connect(
            lambda: self.ms_disconnect.emit() if self._ms_linked else self.ms_connect.emit(self.ms_client.text().strip()))
        row = QHBoxLayout()
        row.addWidget(self.ms_client, 1)
        row.addWidget(self.ms_btn)
        ml.addLayout(row)
        ml.addWidget(self.ms_status)
        m_help = QLabel("One-time setup: see docs/SETUP.md → 'Link Microsoft'.")
        m_help.setObjectName("muted")
        ml.addWidget(m_help)
        layout.addWidget(m)
        self._ms_linked = False

        # Nova Cloud / phone
        c = QGroupBox("Phone link (Nova Sync)")
        cf = QFormLayout(c)
        self.cloud_url = QLineEdit(s.sync_server_url)
        self.cloud_host = QCheckBox("Run the sync server on this PC (phone connects over the same Wi-Fi)")
        self.cloud_host.setChecked(s.host_sync_server)
        self.cloud_phone_url = QLabel()
        self.cloud_phone_url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.cloud_email = QLineEdit()
        self.cloud_email.setPlaceholderText("you@example.com")
        self.cloud_name = QLineEdit(s.user_name)
        self.cloud_name.setPlaceholderText("Your name (only for a new account)")
        self.cloud_pw = QLineEdit()
        self.cloud_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_pw.setPlaceholderText("At least 8 characters")
        self.cloud_status = QLabel()
        self.cloud_google_id = QLineEdit(s.google_signin_client_id)
        self.cloud_google_id.setPlaceholderText("xxxx.apps.googleusercontent.com (Web application client)")
        self.cloud_google_id.editingFinished.connect(
            lambda: self.cloud_google_id_changed.emit(self.cloud_google_id.text().strip()))
        google = QPushButton("Continue with Google")
        google.setObjectName("primary")
        google.clicked.connect(lambda: self.cloud_google.emit(
            self.cloud_url.text().strip(), self.cloud_google_id.text().strip()))
        sign_in = QPushButton("Sign in")
        sign_in.clicked.connect(lambda: (self.cloud_sign_in.emit(
            self.cloud_url.text().strip(), self.cloud_email.text().strip(), self.cloud_pw.text()),
            self.cloud_pw.clear()))
        create = QPushButton("Create account")
        create.clicked.connect(lambda: (self.cloud_register.emit(
            self.cloud_url.text().strip(), self.cloud_email.text().strip(),
            self.cloud_name.text().strip() or "Nova user", self.cloud_pw.text()),
            self.cloud_pw.clear()))
        out = QPushButton("Sign out")
        out.clicked.connect(self.cloud_sign_out)
        web_code = QPushButton("Web sign-in code")
        web_code.setToolTip("Sign in to Nova's web page on your phone or another device without a password")
        web_code.clicked.connect(self.web_code)
        btns = QHBoxLayout()
        btns.addWidget(self.cloud_status, 1)
        btns.addWidget(web_code)
        btns.addWidget(out)
        btns.addWidget(create)
        btns.addWidget(sign_in)
        cf.addRow("Server", self.cloud_url)
        cf.addRow("", self.cloud_host)
        cf.addRow("Phone app address", self.cloud_phone_url)
        cf.addRow("Google client ID", self.cloud_google_id)
        cf.addRow("", google)
        or_label = QLabel("…or with email and password:")
        or_label.setObjectName("muted")
        cf.addRow("", or_label)
        cf.addRow("Email", self.cloud_email)
        cf.addRow("Name", self.cloud_name)
        cf.addRow("Password", self.cloud_pw)
        cf.addRow(btns)
        layout.addWidget(c)

        # Telegram
        t = QGroupBox("Telegram — send and read messages as you")
        tf = QFormLayout(t)
        self.tg_api_id = QLineEdit()
        self.tg_api_id.setPlaceholderText("API ID from my.telegram.org")
        self.tg_api_hash = QLineEdit()
        self.tg_api_hash.setPlaceholderText("API hash from my.telegram.org")
        self.tg_api_hash.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_phone = QLineEdit()
        self.tg_phone.setPlaceholderText("+91 98765 43210")
        send_code = QPushButton("Send code")
        send_code.clicked.connect(lambda: self.telegram_send_code.emit(
            self.tg_api_id.text().strip(), self.tg_api_hash.text().strip(), self.tg_phone.text().strip()))
        self.tg_code = QLineEdit()
        self.tg_code.setPlaceholderText("Code Telegram sent you")
        self.tg_password = QLineEdit()
        self.tg_password.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_password.setPlaceholderText("Only if you use 2-step verification")
        verify = QPushButton("Connect")
        verify.setObjectName("primary")
        verify.clicked.connect(lambda: (self.telegram_verify.emit(self.tg_code.text().strip(),
                                                                  self.tg_password.text()),
                                        self.tg_password.clear()))
        self.tg_status = QLabel()
        tg_out = QPushButton("Disconnect")
        tg_out.clicked.connect(self.telegram_disconnect)
        row = QHBoxLayout()
        row.addWidget(self.tg_phone, 1)
        row.addWidget(send_code)
        row2 = QHBoxLayout()
        row2.addWidget(self.tg_status, 1)
        row2.addWidget(tg_out)
        row2.addWidget(verify)
        tf.addRow("API ID", self.tg_api_id)
        tf.addRow("API hash", self.tg_api_hash)
        tf.addRow("Phone", row)
        tf.addRow("Code", self.tg_code)
        tf.addRow("Password", self.tg_password)
        tf.addRow(row2)
        layout.addWidget(t)
        layout.addStretch()
        return w

    def set_telegram_status(self, text: str) -> None:
        self.tg_status.setText(text)
        self.tg_code.clear()

    # ------------------------------------------------------------- plugins tab

    def _build_plugins(self) -> QWidget:
        w = QWidget()
        intro = QLabel(
            "Connect Nova to more apps with MCP plug-ins. Add a local server as a command line "
            "(e.g. <i>npx -y @modelcontextprotocol/server-filesystem C:\\Users\\you\\Documents</i>) "
            "or a remote one as an https:// URL. Plug-in actions ask before running; change that "
            "per action in Settings → Permissions."
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        self.plugin_table = QTableWidget(0, 5)
        self.plugin_table.setHorizontalHeaderLabels(["On", "Name", "Command or URL", "Env (KEY=value; ...)", "Status"])
        self.plugin_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.plugin_table.verticalHeader().hide()
        add = QPushButton("Add plug-in")
        add.clicked.connect(lambda: self._add_plugin_row({"enabled": True}))
        remove = QPushButton("Remove selected")
        remove.clicked.connect(lambda: self.plugin_table.removeRow(self.plugin_table.currentRow()))
        save = QPushButton("Save && restart plug-ins")
        save.setObjectName("primary")
        save.clicked.connect(self._save_plugins)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        row.addWidget(save)
        from nova.agents.skills import CATALOG

        skills = QGroupBox("Skills — ready-made automations to install or share (.nova files)")
        sl = QHBoxLayout(skills)
        self.skill_pick = QComboBox()
        for sk in CATALOG:
            self.skill_pick.addItem(f"{sk['name']} — {sk['description']}", sk["name"])
        install = QPushButton("Install")
        install.setObjectName("primary")
        install.clicked.connect(lambda: self.skill_install.emit(self.skill_pick.currentData()))
        imp = QPushButton("Import .nova file…")
        imp.clicked.connect(self._import_skill)
        exp = QPushButton("Export my skills…")
        exp.clicked.connect(self._export_skill)
        sl.addWidget(self.skill_pick, 1)
        sl.addWidget(install)
        sl.addWidget(imp)
        sl.addWidget(exp)

        from nova.core.plugin_catalog import CATALOG as PLUGINS

        cat = QGroupBox("Plug-in catalog — the MCP plug-ins Claude uses, one click to add")
        cl = QHBoxLayout(cat)
        self.plugin_pick = QComboBox()
        for entry in PLUGINS:
            key = "  🔑 needs a key" if entry.get("secret_env") else ""
            self.plugin_pick.addItem(f"{entry['title']} — {entry['description']}{key}", entry["name"])
        add_cat = QPushButton("Add")
        add_cat.setObjectName("primary")
        add_cat.clicked.connect(lambda: self.plugin_add.emit(self.plugin_pick.currentData()))
        cl.addWidget(self.plugin_pick, 1)
        cl.addWidget(add_cat)

        layout = QVBoxLayout(w)
        layout.addWidget(cat)
        layout.addWidget(skills)
        layout.addWidget(intro)
        layout.addWidget(self.plugin_table, 1)
        layout.addLayout(row)
        for cfg in self.settings.mcp_servers:
            self._add_plugin_row(cfg)
        return w

    def reload_plugins(self) -> None:
        self.plugin_table.setRowCount(0)
        for cfg in self.settings.mcp_servers:
            self._add_plugin_row(cfg)

    def _import_skill(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import a Nova skill", "", "Nova skill (*.nova);;JSON (*.json)")
        if path:
            self.skill_import.emit(path)

    def _export_skill(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export my skills", "my-skills.nova", "Nova skill (*.nova)")
        if path:
            self.skill_export.emit(path)

    def _add_plugin_row(self, cfg: dict) -> None:
        r = self.plugin_table.rowCount()
        self.plugin_table.insertRow(r)
        on = QCheckBox()
        on.setChecked(cfg.get("enabled", True))
        self.plugin_table.setCellWidget(r, 0, on)
        self.plugin_table.setItem(r, 1, QTableWidgetItem(cfg.get("name", "")))
        self.plugin_table.setItem(r, 2, QTableWidgetItem(cfg.get("url") or cfg.get("command", "")))
        env = "; ".join(f"{k}={v}" for k, v in (cfg.get("env") or {}).items())
        self.plugin_table.setItem(r, 3, QTableWidgetItem(env))
        status = QTableWidgetItem("")
        self.plugin_table.setItem(r, 4, status)

    def _save_plugins(self) -> None:
        configs = []
        for r in range(self.plugin_table.rowCount()):
            name = (self.plugin_table.item(r, 1) or QTableWidgetItem("")).text().strip()
            target = (self.plugin_table.item(r, 2) or QTableWidgetItem("")).text().strip()
            if not name or not target:
                continue
            env = {}
            for part in (self.plugin_table.item(r, 3) or QTableWidgetItem("")).text().split(";"):
                if "=" in part:
                    k, v = part.split("=", 1)
                    env[k.strip()] = v.strip()
            cfg = {"name": name, "enabled": self.plugin_table.cellWidget(r, 0).isChecked(), "env": env}
            if target.startswith(("http://", "https://")):
                cfg["url"] = target
            else:
                cfg["command"] = target
            configs.append(cfg)
        self.plugins_saved.emit(configs)

    def set_plugin_status(self, statuses: dict) -> None:
        for r in range(self.plugin_table.rowCount()):
            name = (self.plugin_table.item(r, 1) or QTableWidgetItem("")).text().strip()
            item = self.plugin_table.item(r, 4)
            if item is not None:
                item.setText(statuses.get(name, "off"))

    def _pick_google_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Google OAuth client file", "", "JSON (*.json)")
        if path:
            self.google_import.emit(path)

    def set_google_status(self, text: str, linked: bool) -> None:
        self._google_linked = linked
        self.google_status.setText(text)
        self.google_btn.setText("Disconnect" if linked else "Connect Google")
        self.google_btn.setObjectName("" if linked else "primary")
        self.google_btn.setStyleSheet("")

    def set_ms_status(self, text: str, linked: bool) -> None:
        self._ms_linked = linked
        self.ms_status.setText(text)
        self.ms_btn.setText("Disconnect" if linked else "Connect Microsoft")
        self.ms_client.setEnabled(not linked)

    def set_voice_id_status(self, text: str) -> None:
        self.voice_id_status.setText(text)

    def set_family(self, members: list[dict]) -> None:
        self._family = members
        self.family_label.setText(", ".join(f"{m['name']} ({'kid' if m['kind'] == 'kid' else 'adult'})" for m in members)
                                  or "Only you. Add family members so Nova knows their voices (kids get kids mode).")

    def _add_family(self) -> None:
        name, ok = QInputDialog.getText(self, "Add family member", "Their name:")
        if not ok or not name.strip():
            return
        kind, ok = QInputDialog.getItem(self, "Add family member", f"Is {name.strip()} an adult or a child?",
                                        ["Adult", "Child (kids mode)"], 0, False)
        if ok:
            self.family_add.emit(name.strip(), "kid" if kind.startswith("Child") else "adult")

    def _remove_family(self) -> None:
        if not self._family:
            return
        labels = [f"{m['name']} ({m['kind']})" for m in self._family]
        choice, ok = QInputDialog.getItem(self, "Remove family member", "Who?", labels, 0, False)
        if ok:
            self.family_remove.emit(self._family[labels.index(choice)]["id"])

    def set_usage_text(self, text: str) -> None:
        self.usage_label.setText(text)

    def set_dev_key(self, key: str) -> None:
        self.dev_key.setText(key or "")

    def set_cloud_status(self, text: str, phone_url: str = "") -> None:
        self.cloud_status.setText(text)
        if phone_url:
            self.cloud_phone_url.setText(f"<b>{phone_url}</b> — enter this in the Nova phone app<br>"
                                         f"Web dashboard: <b>{phone_url}/dashboard</b>")

    # ------------------------------------------------------------ settings tab

    def _build_settings(self) -> QWidget:
        s = self.settings
        w = QWidget()
        form = QFormLayout()
        self.f_name = QLineEdit(s.user_name)
        self.f_assistant = QLineEdit(s.assistant_name)
        self.f_assistant.setToolTip("The wake word follows the name: \"Hey <name>\". Short, common names work best.")
        self.f_persona = QComboBox()
        for key, label in (("friendly", "Friendly — warm and casual"), ("formal", "Formal — polite and professional"),
                           ("funny", "Funny — playful and witty"), ("crisp", "Crisp — as short as possible")):
            self.f_persona.addItem(label, key)
        self.f_persona.setCurrentIndex(max(0, self.f_persona.findData(s.persona)))
        self.voice_boxes: dict[str, QComboBox] = {}
        voice_rows = {}
        for lang, options in VOICE_OPTIONS.items():
            box = QComboBox()
            for voice, label in options:
                box.addItem(label, voice)
            box.setCurrentIndex(max(0, box.findData(s.tts_voices.get(lang, options[0][0]))))
            self.voice_boxes[lang] = box
            preview = QPushButton("▶ Preview")
            preview.clicked.connect(lambda _=False, b=box: self.voice_preview.emit(b.currentData()))
            r = QHBoxLayout()
            r.addWidget(box, 1)
            r.addWidget(preview)
            voice_rows[lang] = r
        self.f_routing = QCheckBox("Smart routing: easy requests on the fast model, hard ones on the strong model")
        self.f_routing.setChecked(s.smart_routing)
        self.f_budget = QSpinBox()
        self.f_budget.setRange(0, 100000)
        self.f_budget.setPrefix("₹ ")
        self.f_budget.setSpecialValueText("No cap")
        self.f_budget.setValue(int(s.monthly_budget_inr))
        self.f_budget.setToolTip("Over the cap, Nova only uses the cheapest model until next month")
        self.usage_label = QLabel("")
        self.usage_label.setObjectName("muted")
        budget_row = QHBoxLayout()
        budget_row.addWidget(self.f_budget)
        budget_row.addWidget(self.usage_label, 1)
        self.family_label = QLabel("")
        self.family_label.setObjectName("muted")
        self.family_label.setWordWrap(True)
        fam_add = QPushButton("Add family member")
        fam_add.clicked.connect(self._add_family)
        fam_remove = QPushButton("Remove…")
        fam_remove.clicked.connect(self._remove_family)
        family_row = QHBoxLayout()
        family_row.addWidget(self.family_label, 1)
        family_row.addWidget(fam_remove)
        family_row.addWidget(fam_add)
        self._family: list[dict] = []
        self.f_devapi = QCheckBox("Developer API: let my own scripts and apps command Nova (needs the key)")
        self.f_devapi.setChecked(s.dev_api_enabled)
        self.dev_key = QLineEdit()
        self.dev_key.setReadOnly(True)
        self.dev_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.dev_key.setPlaceholderText("No key yet")
        dev_new = QPushButton("New key")
        dev_new.clicked.connect(self.dev_key_new)
        dev_copy = QPushButton("Copy")
        dev_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.dev_key.text()))
        dev_row = QHBoxLayout()
        dev_row.addWidget(self.dev_key, 1)
        dev_row.addWidget(dev_new)
        dev_row.addWidget(dev_copy)

        self.f_provider = QComboBox()
        self.f_provider.addItem("Claude (Anthropic) — recommended", "claude")
        self.f_provider.addItem("Gemini (Google)", "gemini")
        self.f_provider.addItem("Local only (offline, private — fewer abilities)", "offline")
        self.f_provider.setCurrentIndex(max(0, self.f_provider.findData(s.provider)))
        self.f_offline = QCheckBox(f"Use the local model ({s.offline_model}) when the internet is down")
        self.f_offline.setChecked(s.offline_enabled)
        self.f_key = QLineEdit()
        self.f_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.f_key.setPlaceholderText("sk-ant-...  (stored in Windows Credential Manager)")
        save_key = QPushButton("Save key")
        save_key.clicked.connect(lambda: self._save_key("claude", self.f_key))
        key_row = QHBoxLayout()
        key_row.addWidget(self.f_key, 1)
        key_row.addWidget(save_key)
        self.f_gkey = QLineEdit()
        self.f_gkey.setEchoMode(QLineEdit.EchoMode.Password)
        self.f_gkey.setPlaceholderText("Gemini API key from aistudio.google.com")
        save_gkey = QPushButton("Save key")
        save_gkey.clicked.connect(lambda: self._save_key("gemini", self.f_gkey))
        gkey_row = QHBoxLayout()
        gkey_row.addWidget(self.f_gkey, 1)
        gkey_row.addWidget(save_gkey)

        self.f_effort = QComboBox()
        self.f_effort.addItems(["low", "medium", "high", "xhigh"])
        self.f_effort.setCurrentText(s.effort)
        self.f_effort.setToolTip("Claude only. Higher = smarter on hard tasks, but slower and more expensive")
        self.f_stt_engine = QComboBox()
        self.f_stt_engine.addItem("Cloud (Gemini) - faster, best for Hindi/Marathi/Hinglish", "cloud")
        self.f_stt_engine.addItem("Local (on this PC) - private, slower", "local")
        self.f_stt_engine.setCurrentIndex(max(0, self.f_stt_engine.findData(s.stt_engine)))
        self.f_stt_engine.setToolTip("Cloud needs a Gemini key and internet; Nova falls back to Local automatically")
        self.f_stt = QComboBox()
        self.f_stt.addItems(["tiny", "base", "small", "medium"])
        self.f_stt.setCurrentText(s.stt_model)
        self.f_stt.setToolTip("Bigger = more accurate (especially Hindi/Marathi) but slower")
        self.f_wake = QCheckBox("Listen for \"Hey Nova\"")
        self.f_wake.setChecked(s.wake_word_enabled)
        self.f_tts = QCheckBox("Nova speaks her replies")
        self.f_tts.setChecked(s.tts_enabled)
        self.f_tts_typed = QCheckBox("Also speak replies to typed commands")
        self.f_tts_typed.setChecked(s.speak_typed_replies)
        self.f_orb = QCheckBox("Show the orb")
        self.f_orb.setChecked(s.show_orb)
        self.f_clip = QCheckBox("Keep clipboard history (passwords and keys are never saved)")
        self.f_clip.setChecked(s.clipboard_history)
        self.f_autostart = QCheckBox("Start Nova when Windows starts")
        self.f_theme = QComboBox()
        self.f_theme.addItem("Follow Windows (light / dark)", "system")
        self.f_theme.addItem("Dark", "dark")
        self.f_theme.addItem("Light", "light")
        self.f_theme.setCurrentIndex(max(0, self.f_theme.findData(s.theme)))
        self.f_barge = QComboBox()
        self.f_barge.addItem("Automatic (any speech with headphones, \"Nova\" with speakers)", "auto")
        self.f_barge.addItem("Any speech interrupts Nova", "any")
        self.f_barge.addItem("Only saying \"Nova\" interrupts", "name")
        self.f_barge.setCurrentIndex(max(0, self.f_barge.findData(s.barge_in)))
        self.f_voice_id = QCheckBox("Voice ID: other voices only get harmless commands (guest mode)")
        self.f_voice_id.setChecked(s.voice_id_enabled)
        self.voice_id_status = QLabel("")
        self.voice_id_status.setObjectName("muted")
        voice_setup = QPushButton("Set up my voice")
        voice_setup.clicked.connect(self.voice_setup)
        voice_reset = QPushButton("Forget my voice")
        voice_reset.clicked.connect(self.voice_reset)
        self.voice_row = QHBoxLayout()
        self.voice_row.addWidget(self.voice_id_status, 1)
        self.voice_row.addWidget(voice_reset)
        self.voice_row.addWidget(voice_setup)
        self.f_activity = QCheckBox("Track app time for my daily journal (stays on this PC, kept 30 days)")
        self.f_activity.setChecked(s.activity_tracking)
        self.f_journal = QLineEdit(s.journal_time)
        self.f_journal.setPlaceholderText("HH:MM, empty = only when I ask")
        self.f_learning = QCheckBox("Suggest automations for routines Nova notices (max 1 a day)")
        self.f_learning.setChecked(s.learning_suggestions)
        self.f_taskboard = QCheckBox("Show a live task board for multi-step requests")
        self.f_taskboard.setChecked(s.task_board)
        self.f_computer = QCheckBox("Let Nova use the mouse and keyboard when asked (Claude only)")
        self.f_computer.setChecked(s.computer_use_enabled)
        self.f_speaker = QComboBox()
        self.f_speaker.addItem("Off", "")
        self.f_speaker.addItem("Alexa", "alexa")
        self.f_speaker.addItem("Google Home / Nest", "google")
        self.f_speaker.setCurrentIndex(max(0, self.f_speaker.findData(s.smart_home_speaker)))
        self.f_speaker.setToolTip("Nova speaks smart-home commands to this speaker, so keep it within earshot of the PC")
        self.f_meeting_mic = QCheckBox("Include my microphone in meeting transcripts")
        self.f_meeting_mic.setChecked(s.meeting_capture_mic)
        self.f_phone_toasts = QCheckBox("Show my phone's notifications on the PC")
        self.f_phone_toasts.setChecked(s.phone_notification_toasts)
        self.f_cc = QLineEdit(s.default_country_code)
        self.f_cc.setMaximumWidth(80)

        self.f_proactive = QCheckBox("Proactive alerts (meetings, important email, low battery)")
        self.f_proactive.setChecked(s.proactive_enabled)
        self.f_proactive_voice = QCheckBox("Speak alerts out loud")
        self.f_proactive_voice.setChecked(s.proactive_voice)
        self.f_mail_alerts = QCheckBox("Alert me about new important email")
        self.f_mail_alerts.setChecked(s.important_mail_alerts)
        self.f_briefing = QLineEdit(s.briefing_time)
        self.f_briefing.setPlaceholderText("HH:MM, empty = off")
        self.f_quiet = QLineEdit(s.quiet_hours)
        self.f_quiet.setPlaceholderText("e.g. 23:00-07:00")
        self.f_meeting_min = QSpinBox()
        self.f_meeting_min.setRange(1, 60)
        self.f_meeting_min.setValue(s.meeting_alert_minutes)
        self.f_meeting_min.setSuffix(" min before")

        form.addRow("Your name", self.f_name)
        form.addRow("Assistant name", self.f_assistant)
        form.addRow("Personality", self.f_persona)
        form.addRow("English voice", voice_rows["en"])
        form.addRow("Hindi voice", voice_rows["hi"])
        form.addRow("Marathi voice", voice_rows["mr"])
        form.addRow("Theme", self.f_theme)
        form.addRow("AI model", self.f_provider)
        form.addRow("", self.f_offline)
        form.addRow("Anthropic API key", key_row)
        form.addRow("Gemini API key", gkey_row)
        form.addRow("Effort", self.f_effort)
        form.addRow("", self.f_routing)
        form.addRow("Monthly AI budget", budget_row)
        form.addRow("Speech recognition", self.f_stt_engine)
        form.addRow("Local speech model", self.f_stt)
        form.addRow("", self.f_wake)
        form.addRow("", self.f_tts)
        form.addRow("", self.f_tts_typed)
        form.addRow("", self.f_orb)
        form.addRow("", self.f_clip)
        form.addRow("", self.f_autostart)
        form.addRow("Interrupting Nova", self.f_barge)
        form.addRow("", self.f_voice_id)
        form.addRow("", self.voice_row)
        form.addRow("Family", family_row)
        form.addRow("", self.f_activity)
        form.addRow("Evening journal at", self.f_journal)
        form.addRow("", self.f_learning)
        form.addRow("", self.f_taskboard)
        form.addRow("", self.f_computer)
        form.addRow("", self.f_meeting_mic)
        form.addRow("", self.f_phone_toasts)
        form.addRow("Smart home speaker", self.f_speaker)
        form.addRow("Phone country code", self.f_cc)
        form.addRow("", self.f_proactive)
        form.addRow("", self.f_proactive_voice)
        form.addRow("", self.f_mail_alerts)
        form.addRow("Meeting alerts", self.f_meeting_min)
        form.addRow("Morning briefing at", self.f_briefing)
        form.addRow("Quiet hours", self.f_quiet)
        form.addRow("", self.f_devapi)
        form.addRow("Developer API key", dev_row)
        hotkeys = QLabel(
            f"Hotkeys: type <b>{s.hotkey_text}</b> · talk <b>{s.hotkey_talk}</b> · stop <b>{s.hotkey_stop}</b>"
        )
        hotkeys.setObjectName("muted")
        form.addRow("", hotkeys)

        self.perm_table = QTableWidget(0, 3)
        self.perm_table.setHorizontalHeaderLabels(["Action", "Agent", "Permission"])
        self.perm_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.perm_table.verticalHeader().hide()
        self.perm_table.setMinimumHeight(320)

        save = QPushButton("Save settings")
        save.setObjectName("primary")
        save.clicked.connect(self._save_settings)
        note = QLabel("AI model, speech model and wake word changes apply after restarting Nova.")
        note.setObjectName("muted")
        row = QHBoxLayout()
        row.addWidget(note)
        row.addStretch()
        row.addWidget(save)

        layout = QVBoxLayout(w)
        layout.addLayout(form)
        layout.addWidget(QLabel("Permissions — safe: runs right away · ask: confirm first · blocked: never"))
        layout.addWidget(self.perm_table, 1)
        layout.addLayout(row)
        return w

    def populate_permissions(self) -> None:
        tools = sorted(REGISTRY.values(), key=lambda t: (t.agent, t.name))
        self.perm_table.setRowCount(len(tools))
        for i, t in enumerate(tools):
            self.perm_table.setItem(i, 0, QTableWidgetItem(t.name))
            self.perm_table.setItem(i, 1, QTableWidgetItem(t.agent))
            combo = QComboBox()
            combo.addItems([SAFE, ASK, BLOCKED])
            combo.setCurrentText(self.settings.permissions.get(t.name, t.level))
            self.perm_table.setCellWidget(i, 2, combo)

    def set_autostart_checked(self, on: bool) -> None:
        self.f_autostart.setChecked(on)

    def _save_key(self, provider: str, field: QLineEdit) -> None:
        key = field.text().strip()
        if provider == "claude" and not key.startswith("sk-ant-"):
            QMessageBox.warning(self, "Nova", "That doesn't look like an Anthropic API key (sk-ant-...).")
            return
        if provider == "gemini" and len(key) < 20:
            QMessageBox.warning(self, "Nova", "That doesn't look like a Gemini API key.")
            return
        field.clear()
        self.api_key_saved.emit(provider, key)

    def _save_settings(self) -> None:
        perms = {}
        for i in range(self.perm_table.rowCount()):
            name = self.perm_table.item(i, 0).text()
            level = self.perm_table.cellWidget(i, 2).currentText()
            if level != REGISTRY[name].level:
                perms[name] = level
        self.settings_saved.emit({
            "user_name": self.f_name.text().strip(),
            "provider": self.f_provider.currentData(),
            "offline_enabled": self.f_offline.isChecked(),
            "effort": self.f_effort.currentText(),
            "stt_model": self.f_stt.currentText(),
            "stt_engine": self.f_stt_engine.currentData(),
            "wake_word_enabled": self.f_wake.isChecked(),
            "tts_enabled": self.f_tts.isChecked(),
            "speak_typed_replies": self.f_tts_typed.isChecked(),
            "show_orb": self.f_orb.isChecked(),
            "clipboard_history": self.f_clip.isChecked(),
            "proactive_enabled": self.f_proactive.isChecked(),
            "proactive_voice": self.f_proactive_voice.isChecked(),
            "important_mail_alerts": self.f_mail_alerts.isChecked(),
            "meeting_alert_minutes": self.f_meeting_min.value(),
            "briefing_time": self.f_briefing.text().strip(),
            "quiet_hours": self.f_quiet.text().strip(),
            "sync_server_url": self.cloud_url.text().strip() or self.settings.sync_server_url,
            "host_sync_server": self.cloud_host.isChecked(),
            "permissions": perms,
            "computer_use_enabled": self.f_computer.isChecked(),
            "smart_home_speaker": self.f_speaker.currentData(),
            "meeting_capture_mic": self.f_meeting_mic.isChecked(),
            "phone_notification_toasts": self.f_phone_toasts.isChecked(),
            "default_country_code": self.f_cc.text().strip().lstrip("+") or "91",
            "barge_in": self.f_barge.currentData(),
            "voice_id_enabled": self.f_voice_id.isChecked(),
            "activity_tracking": self.f_activity.isChecked(),
            "journal_time": self.f_journal.text().strip(),
            "learning_suggestions": self.f_learning.isChecked(),
            "task_board": self.f_taskboard.isChecked(),
            "theme": self.f_theme.currentData(),
            "assistant_name": self.f_assistant.text().strip() or "Nova",
            "persona": self.f_persona.currentData(),
            "tts_voices": {lang: box.currentData() for lang, box in self.voice_boxes.items()},
            "smart_routing": self.f_routing.isChecked(),
            "monthly_budget_inr": float(self.f_budget.value()),
            "dev_api_enabled": self.f_devapi.isChecked(),
            "_autostart": self.f_autostart.isChecked(),
        })

    def closeEvent(self, e) -> None:
        # Closing the window keeps Nova running in the tray (SRS 1.3)
        e.ignore()
        self.hide()
