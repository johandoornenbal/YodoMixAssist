"""Standalone front end for the existing assistant request protocol."""

import json
from pathlib import Path
import sys
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets

COMPANION = Path(__file__).resolve().parent


CONSOLE_STYLE = """
QWidget#console { background: #19221e; }
QWidget { color: #f4eddb; font-size: 13px; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#section { color: #d7ac61; font-size: 11px; font-weight: 700; }
QLabel#status { color: #b5c6b7; padding: 4px 0; }
QTabWidget::pane { background: #27322c; border: 1px solid #49584e; border-radius: 6px; }
QTabBar::tab { background: #27322c; color: #b5c6b7; padding: 10px 24px; }
QTabBar::tab:selected { background: #404e45; color: #f4eddb; border-bottom: 2px solid #d7ac61; }
QGroupBox { background: #222c26; border: 1px solid #49584e; border-radius: 6px;
            margin-top: 12px; padding: 14px 10px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; color: #d7ac61; }
QPlainTextEdit, QComboBox, QSpinBox, QLineEdit {
    background: #151d19; border: 1px solid #526257; border-radius: 5px;
    padding: 7px; selection-background-color: #72613e; }
QPlainTextEdit { padding: 12px; }
QPlainTextEdit#instructions { font-size: 15px; }
QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QLineEdit:focus { border-color: #d7ac61; }
QComboBox QAbstractItemView { background: #222c26; selection-background-color: #72613e; }
QComboBox QLineEdit, QSpinBox QLineEdit { border: none; padding: 0; }
QPushButton { background: #404e45; border: 1px solid #56665b; border-radius: 5px; padding: 8px 14px; }
QPushButton:hover { background: #4b5c50; }
QPushButton:focus { border-color: #d7ac61; }
QPushButton#primary { background: #d7ac61; color: #19221e; font-weight: 700; }
QPushButton#primary:hover { background: #e5bf7c; }
QPushButton:disabled, QPushButton#primary:disabled { background: #303b33; color: #a7b3a9; }
QSplitter::handle { background: #49584e; }
QSplitter::handle:vertical { height: 4px; }
"""


class AssistantWindow(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YodoMixAssist")
        self.resize(1040, 780)
        self.setMinimumSize(720, 650)
        self.setObjectName("console")
        self.setStyleSheet(CONSOLE_STYLE)
        self.settings = QtCore.QSettings("YodoMixAssist", "Desktop")
        self.process = QtCore.QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.exchange = None
        self.actions = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 16)
        layout.setSpacing(12)
        header = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("YodoMixAssist")
        title.setObjectName("title")
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.label("DOORNENBAL AUDIO"))
        layout.addLayout(header)

        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        layout.addWidget(splitter, 1)
        tabs = QtWidgets.QTabWidget()
        tabs.addTab(self.assistant_panel(), "Assistant")
        tabs.addTab(self.reference_panel(), "Reference EQ")
        splitter.addWidget(tabs)

        results = QtWidgets.QWidget()
        results_layout = QtWidgets.QVBoxLayout(results)
        results_layout.setContentsMargins(0, 6, 0, 0)
        toolbar = QtWidgets.QHBoxLayout()
        toolbar.addWidget(self.label("SESSION REPORT"))
        toolbar.addStretch()
        toolbar.addWidget(self.button("Scan REAPER", lambda: self.run("scan")))
        toolbar.addWidget(self.button("Analyse tracks", lambda: self.run("analyse")))
        toolbar.addWidget(self.button("Roll back last edit", lambda: self.run("rollback")))
        results_layout.addLayout(toolbar)
        self.report = QtWidgets.QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setPlaceholderText("Scan REAPER to see the active project and tracks.")
        self.report.setFont(QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont))
        results_layout.addWidget(self.report, 1)
        splitter.addWidget(results)
        splitter.setSizes([360, 340])
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        self.status = QtWidgets.QLabel("Ready")
        self.status.setObjectName("status")
        layout.addWidget(self.status)
        self.refresh()

    def label(self, text):
        label = QtWidgets.QLabel(text)
        label.setObjectName("section")
        return label

    def assistant_panel(self):
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        settings = QtWidgets.QHBoxLayout()
        settings.addWidget(self.label("CODEX MODEL"))
        self.model = QtWidgets.QComboBox()
        self.model.setEditable(True)
        self.model.addItem("")
        try:
            self.model.addItems(list(json.loads((COMPANION / "models.json").read_text())))
        except (OSError, ValueError):
            pass
        self.model.setCurrentText(self.settings.value("model", ""))
        self.model.lineEdit().setPlaceholderText("CLI default")
        settings.addWidget(self.model, 1)
        settings.addSpacing(12)
        settings.addWidget(self.label("REASONING"))
        self.effort = QtWidgets.QComboBox()
        self.effort.addItem("Default", "")
        for level, label in (("low", "Low"), ("medium", "Medium"), ("high", "High"), ("xhigh", "Extra High")):
            self.effort.addItem(label, level)
        self.effort.setCurrentIndex(max(0, self.effort.findData(self.settings.value("effort", ""))))
        settings.addWidget(self.effort)
        layout.addLayout(settings)

        layout.addWidget(self.label("MIX INSTRUCTIONS"))
        self.prompt = QtWidgets.QPlainTextEdit()
        self.prompt.setObjectName("instructions")
        self.prompt.setAccessibleName("Mix instructions")
        self.prompt.setMinimumHeight(140)
        self.prompt.setTabChangesFocus(True)
        self.prompt.setPlaceholderText(
            "Describe what you want to hear, what to measure, or what to change in REAPER."
        )
        layout.addWidget(self.prompt, 1)

        footer = QtWidgets.QHBoxLayout()
        key = "⌘" if sys.platform == "darwin" else "Ctrl+"
        footer.addWidget(QtWidgets.QLabel(f"{key}Enter to run"))
        footer.addStretch()
        footer.addWidget(self.button("Run assistant", self.ask, primary=True))
        layout.addLayout(footer)
        shortcut = QtGui.QShortcut(QtGui.QKeySequence("Ctrl+Return"), self.prompt)
        shortcut.setContext(QtCore.Qt.ShortcutContext.WidgetShortcut)
        shortcut.activated.connect(self.ask)
        return panel

    def reference_panel(self):
        panel = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(16, 14, 16, 14)
        library = QtWidgets.QHBoxLayout()
        library.addWidget(self.label("REFERENCE NAME"))
        self.reference = QtWidgets.QComboBox()
        self.reference.setEditable(True)
        self.reference.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        self.reference.lineEdit().setPlaceholderText("Choose a saved reference or enter a name")
        library.addWidget(self.reference, 1)
        library.addWidget(self.button("Refresh references", self.refresh))
        layout.addLayout(library)

        cards = QtWidgets.QHBoxLayout()
        layout.addLayout(cards)
        capture = QtWidgets.QGroupBox("Capture")
        capture_fields = QtWidgets.QFormLayout(capture)
        self.source = QtWidgets.QSpinBox()
        self.source.setRange(1, 9999)
        capture_fields.addRow("Source track", self.source)
        capture_fields.addRow(self.button("Capture reference", self.capture))
        cards.addWidget(capture, 1)

        match = QtWidgets.QGroupBox("Match")
        match_fields = QtWidgets.QFormLayout(match)
        self.target = QtWidgets.QSpinBox()
        self.target.setRange(1, 9999)
        self.target.setValue(2)
        match_fields.addRow("Target track", self.target)
        self.processor = QtWidgets.QLineEdit("Michelangelo")
        match_fields.addRow("EQ plugin", self.processor)
        match_fields.addRow(self.button("Match reference", self.match, primary=True))
        cards.addWidget(match, 1)
        layout.addWidget(QtWidgets.QLabel("Select a passage in REAPER before capturing or matching."))
        layout.addStretch()
        return panel

    def button(self, label, callback, *, primary=False):
        button = QtWidgets.QPushButton(label)
        button.clicked.connect(callback)
        if primary:
            button.setObjectName("primary")
        self.actions.append(button)
        return button

    def refresh(self):
        self.run("list_references")

    def capture(self):
        self.run("capture_reference", reference=self.reference.currentText(), track=self.source.value())

    def match(self):
        self.run(
            "match_reference",
            reference=self.reference.currentText(),
            track=self.target.value(),
            processor=self.processor.text(),
        )

    def ask(self):
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            self.status.setText("Enter mix instructions first.")
            self.prompt.setFocus()
            return
        model, effort = self.model.currentText().strip(), self.effort.currentData()
        self.settings.setValue("model", model)
        self.settings.setValue("effort", effort)
        self.run("ask", prompt=prompt, model=model, effort=effort)

    def run(self, action, **fields):
        if self.exchange is not None:
            return
        self.exchange = tempfile.TemporaryDirectory(prefix="yodomix-")
        path = Path(self.exchange.name) / "request.json"
        path.write_text(json.dumps(dict(action=action, **fields)))
        self.status.setText(f"{action.replace('_', ' ').capitalize()}…")
        for button in self.actions:
            button.setEnabled(False)
        self.process.start(sys.executable, [str(COMPANION / "assist.py"), str(path)])

    def finished(self, exit_code, exit_status):
        if self.exchange is None:
            return
        try:
            result = json.loads((Path(self.exchange.name) / "request.json").read_text())
            message = result.get("error") or result.get("text")
        except (OSError, ValueError):
            result, message = {}, None
        self.exchange.cleanup()
        self.exchange = None
        for button in self.actions:
            button.setEnabled(True)
        self.status.setText("Request failed" if result.get("error") or not message else "Ready")
        if "references" not in result:
            if self.report.document().characterCount() > 1:
                self.report.appendPlainText("")
            self.report.appendPlainText(message or "The companion exited without a result.")
        if "references" in result:
            selected = self.reference.currentText()
            self.reference.clear()
            self.reference.addItems(result["references"])
            if selected:
                self.reference.setCurrentText(selected)
            self.status.setText(f"{len(result['references'])} saved references")
        elif result.get("status") == "SAVED":
            self.refresh()

    def process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self.finished(-1, None)

    def closeEvent(self, event):
        if self.exchange is not None:
            self.status.setText("Wait for the current request to finish before closing.")
            event.ignore()
        else:
            super().closeEvent(event)


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = AssistantWindow()
    window.show()
    sys.exit(app.exec())
