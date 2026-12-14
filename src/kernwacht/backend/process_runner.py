"""Allgemeiner, asynchroner Prozess-Runner OHNE Root (für Flatpak-Benutzer).

Streng als Argument-Liste – keine Shell. Der Start blockiert die UI niemals
Fehler kommen per errorOccurred zurück.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QProcess, Signal


class UserRunner(QObject):
    started = Signal(str)
    output = Signal(str)
    finished = Signal(int, str)   # Exit-Code, Label

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: QProcess | None = None
        self._label = ""

    def isRunning(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.NotRunning

    def start(self, program: str, args: list[str], label: str = "") -> bool:
        if self.isRunning():
            return False
        self._label = label or program
        self.started.emit(self._label)
        self._proc = QProcess(self)
        self._proc.setProgram(program)
        self._proc.setArguments(args)
        self._proc.setProcessChannelMode(QProcess.MergedChannels)
        self._proc.readyReadStandardOutput.connect(self._on_output)
        self._proc.errorOccurred.connect(self._on_error)
        self._proc.finished.connect(self._on_finished)
        self._proc.start()  # asynchron – UI bleibt immer flüssig
        return True

    def _on_error(self, _err) -> None:
        if self._proc is not None and self._proc.state() == QProcess.NotRunning \
                and self._proc.error() == QProcess.FailedToStart:
            label = self._label
            self._proc = None
            self.finished.emit(127, label)

    def _on_output(self) -> None:
        if self._proc:
            chunk = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "replace")
            for line in chunk.splitlines():
                if line.strip():
                    self.output.emit(line)

    def _on_finished(self, code: int, _status) -> None:
        label = self._label
        if self._proc:
            self._proc.deleteLater()
        self._proc = None
        self.finished.emit(code, label)
