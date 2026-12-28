"""Standalone front end for the existing assistant request protocol."""

import json
from pathlib import Path
import sys
import tempfile

from PySide6 import QtCore, QtWidgets

COMPANION = Path(__file__).resolve().parent


class AssistantWindow(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("YodoMixAssist")
        self.resize(800, 700)
        self.settings = QtCore.QSettings("YodoMixAssist", "Desktop")
        self.process = QtCore.QProcess(self)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.process_error)
        self.exchange = None

        layout = QtWidgets.QVBoxLayout(self)
        tabs = QtWidgets.QTabWidget()
        layout.addWidget(tabs)
        reference_tab = QtWidgets.QWidget()
        tabs.addTab(reference_tab, "Reference EQ")
        references = QtWidgets.QFormLayout(reference_tab)
        self.reference = QtWidgets.QComboBox()
        self.reference.setEditable(True)
        self.reference.setInsertPolicy(QtWidgets.QComboBox.InsertPolicy.NoInsert)
        references.addRow("Reference name", self.reference)
        self.source = QtWidgets.QSpinBox()
        self.source.setRange(1, 9999)
        references.addRow("Source track number", self.source)
        references.addRow(
            self.button("Capture reference", self.capture), self.button("Refresh references", self.refresh)
        )
        self.target = QtWidgets.QSpinBox()
        self.target.setRange(1, 9999)
        self.target.setValue(2)
        references.addRow("Target track number", self.target)
        self.processor = QtWidgets.QLineEdit("Michelangelo")
        references.addRow("EQ plugin on target track", self.processor)
        references.addRow(self.button("Match reference", self.match))

        chat_tab = QtWidgets.QWidget()
        tabs.addTab(chat_tab, "Assistant")
        chat = QtWidgets.QFormLayout(chat_tab)
        self.prompt = QtWidgets.QLineEdit()
        chat.addRow("Request", self.prompt)
        self.model = QtWidgets.QComboBox()
        self.model.setEditable(True)
        self.model.addItem("")
        try:
            self.model.addItems(list(json.loads((COMPANION / "models.json").read_text())))
        except (OSError, ValueError):
            pass
        self.model.setCurrentText(self.settings.value("model", ""))
        chat.addRow("Codex model", self.model)
        self.effort = QtWidgets.QComboBox()
        self.effort.addItem("Default", "")
        for level in ("low", "medium", "high", "xhigh"):
            self.effort.addItem(level, level)
        self.effort.setCurrentIndex(max(0, self.effort.findData(self.settings.value("effort", ""))))
        chat.addRow("Reasoning effort", self.effort)
        chat.addRow(self.button("Run assistant", self.ask))
        self.prompt.returnPressed.connect(self.ask)

        actions = QtWidgets.QHBoxLayout()
        layout.addLayout(actions)
        actions.addWidget(self.button("Scan REAPER", lambda: self.run("scan")))
        actions.addWidget(self.button("Analyse tracks", lambda: self.run("analyse")))
        actions.addWidget(self.button("Roll back last edit", lambda: self.run("rollback")))
        self.report = QtWidgets.QPlainTextEdit()
        self.report.setReadOnly(True)
        layout.addWidget(self.report, stretch=1)
        self.refresh()

    def button(self, label, callback):
        button = QtWidgets.QPushButton(label)
        button.clicked.connect(callback)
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
        model, effort = self.model.currentText().strip(), self.effort.currentData()
        self.settings.setValue("model", model)
        self.settings.setValue("effort", effort)
        self.run("ask", prompt=self.prompt.text(), model=model, effort=effort)

    def run(self, action, **fields):
        if self.exchange is not None:
            return
        self.exchange = tempfile.TemporaryDirectory(prefix="yodomix-")
        path = Path(self.exchange.name) / "request.json"
        path.write_text(json.dumps(dict(action=action, **fields)))
        self.report.appendPlainText("Working…")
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
        self.report.appendPlainText(message or "The companion exited without a result.")
        if "references" in result:
            selected = self.reference.currentText()
            self.reference.clear()
            self.reference.addItems(result["references"])
            if selected:
                self.reference.setCurrentText(selected)
        elif result.get("status") == "SAVED":
            self.refresh()

    def process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self.finished(-1, None)

    def closeEvent(self, event):
        if self.exchange is not None:
            self.report.appendPlainText("Wait for the current request to finish before closing.")
            event.ignore()
        else:
            super().closeEvent(event)


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = AssistantWindow()
    window.show()
    sys.exit(app.exec())
