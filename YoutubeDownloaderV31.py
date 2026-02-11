import sys
import os
import re
import pyperclip
import subprocess
import urllib.request
import shutil

from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QComboBox, QFileDialog,
    QPlainTextEdit, QSizePolicy
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QPixmap, QTextCursor, QColor, QPainter, QBrush, QPen, QFont, QIcon


# --- Elérési utak kezelése ---
def resource_path(rel_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath('.')
    return os.path.join(base_path, rel_path)


def app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.abspath('.')


# --- Konstansok ---
LOGO_PATH = resource_path('bdlrV31-2.png')
ICON_PATH = resource_path('bdlrV31.ico')
BIN_DIR = os.path.join(app_dir(), 'bin')
YTDLP_EXE = os.path.join(BIN_DIR, 'yt-dlp.exe')
HEADER_TEXT = 'Balázs YouTube Downloader V3.1'


def _no_console_flags():
    return subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0


# --- Thumbnail letöltő szál ---
class ThumbnailThread(QThread):
    loaded = Signal(QPixmap)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        if not os.path.exists(YTDLP_EXE):
            return
        try:
            video_id_match = re.search(r'(?:v=|\/)([0-9A-Za-z_-]{11})', self.url)
            if video_id_match:
                vid = video_id_match.group(1)
                thumb_url = f"https://img.youtube.com/vi/{vid}/maxresdefault.jpg"

                req = urllib.request.Request(thumb_url, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=5) as r:
                    data = r.read()
                    pix = QPixmap()
                    if pix.loadFromData(data):
                        self.loaded.emit(pix)
        except:
            pass


# --- Státuszlámpa ---
class StatusLamp(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(30)
        self._state = 'idle'
        self._blink = True
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._toggle_blink)
        self._timer.setInterval(500)
        self.colors = {'idle': QColor('#bdc3c7'), 'checking': QColor('#f1c40f'), 'downloading': QColor('#2ecc71'),
                       'success': QColor('#2ecc71'), 'error': QColor('#e74c3c')}
        self.labels = {'idle': "Készenlét", 'checking': "Ellenőrzés...", 'downloading': "Letöltés...",
                       'success': "Sikeres!", 'error': "Hiba történt!"}

    def set_state(self, state):
        self._state = state
        if state in ('checking', 'downloading'):
            if not self._timer.isActive(): self._timer.start()
        else:
            self._timer.stop()
            self._blink = True
        self.update()

    def _toggle_blink(self):
        self._blink = not self._blink
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base_color = self.colors.get(self._state, self.colors['idle'])
        fill_color = base_color if self._blink else base_color.lighter(160)
        rect = self.rect().adjusted(2, 2, -2, -2)
        painter.setBrush(fill_color)
        painter.setPen(QPen(base_color.darker(150), 2))
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(Qt.GlobalColor.white if self._state != 'idle' else Qt.GlobalColor.black)
        painter.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.labels.get(self._state, ""))


# --- Letöltő Szál ---
class DownloadThread(QThread):
    finished_signal = Signal(str)
    error_signal = Signal(str)
    log_signal = Signal(str)
    state_signal = Signal(str)

    def __init__(self, url, path, mode):
        super().__init__()
        self.url, self.path, self.mode = url, path, mode

    def run(self):
        try:
            self.state_signal.emit('checking')

            cmd = [
                YTDLP_EXE, '--no-playlist', '--no-check-certificate',
                '--extractor-args', 'youtube:player-client=ios,web,android',
                '-o', os.path.join(self.path, '%(title)s.%(ext)s'),
                '--print', 'after_move:filepath', self.url
            ]
            if self.mode == 'audio':
                cmd += ['-x', '--audio-format', 'mp3']
            else:
                cmd += ['-f', 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best']

            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                    creationflags=_no_console_flags())
            stdout, stderr = proc.communicate()

            out_str = stdout if stdout else ""
            err_str = stderr if stderr else ""

            if proc.returncode != 0:
                raise Exception(err_str.strip() or "Hiba a letöltés során.")

            res = out_str.strip().splitlines()
            final_path = res[-1] if res else "Kész"
            self.state_signal.emit('success')
            self.finished_signal.emit(final_path)
        except Exception as e:
            self.state_signal.emit('error')
            self.error_signal.emit(str(e))


# --- Főablak ---
class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(HEADER_TEXT)
        self.setMinimumWidth(550)

        # Ikon beállítása
        if os.path.exists(ICON_PATH):
            self.setWindowIcon(QIcon(ICON_PATH))
            QApplication.setWindowIcon(QIcon(ICON_PATH))

        # Fő layout mentése példány változóként (self.main_layout)
        self.main_layout = QVBoxLayout(self)

        # Kép mező
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.main_layout.addWidget(self.image_label)

        # Logó betöltése
        self.default_pixmap = QPixmap(LOGO_PATH) if os.path.exists(LOGO_PATH) else QPixmap()
        self.current_pixmap = self.default_pixmap

        # URL sor
        url_lay = QHBoxLayout()
        self.url_in = QLineEdit()
        self.url_in.setPlaceholderText("YouTube link...")
        self.url_in.textChanged.connect(self.on_url_changed)
        self.btn_paste = QPushButton("Beillesztés")
        self.btn_paste.clicked.connect(self.paste_action)
        url_lay.addWidget(QLabel("URL:"))
        url_lay.addWidget(self.url_in)
        url_lay.addWidget(self.btn_paste)
        self.main_layout.addLayout(url_lay)

        # Mappa sor
        path_lay = QHBoxLayout()
        self.path_lbl = QLabel(os.path.join(os.path.expanduser("~"), "Downloads"))
        self.path_lbl.setStyleSheet("background: white; border: 1px solid #ccc; padding: 4px;")
        self.btn_brw = QPushButton("Tallózás")
        self.btn_brw.clicked.connect(self.browse)
        path_lay.addWidget(QLabel("Mappa:"))
        path_lay.addWidget(self.path_lbl, 1)
        path_lay.addWidget(self.btn_brw)
        self.main_layout.addLayout(path_lay)

        # Indítás sor
        act_lay = QHBoxLayout()
        self.type_cb = QComboBox()
        self.type_cb.addItems(['video', 'audio'])
        self.btn_go = QPushButton("Letöltés indítása")
        self.btn_go.setFixedHeight(35)
        self.btn_go.clicked.connect(self.start)
        act_lay.addWidget(QLabel("Típus:"))
        act_lay.addWidget(self.type_cb)
        act_lay.addWidget(self.btn_go, 1)
        self.main_layout.addLayout(act_lay)

        self.lamp = StatusLamp()
        self.main_layout.addWidget(self.lamp)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setFixedHeight(100)
        self.main_layout.addWidget(self.log)

        QTimer.singleShot(100, self.update_display)

    def update_display(self):
        if not self.current_pixmap or self.current_pixmap.isNull(): return
        w = self.width() - 40
        scaled = self.current_pixmap.scaledToWidth(w, Qt.TransformationMode.SmoothTransformation)
        self.image_label.setPixmap(scaled)
        self.image_label.setFixedHeight(scaled.height())
        QTimer.singleShot(10, self.adjustSize)

    def on_url_changed(self):
        u = self.url_in.text().strip()
        if "youtube.com/" in u or "youtu.be/" in u:
            self.thumb_worker = ThumbnailThread(u)
            self.thumb_worker.loaded.connect(self.set_thumb)
            self.thumb_worker.start()
        elif not u:
            self.current_pixmap = self.default_pixmap
            self.update_display()

    def set_thumb(self, pix):
        self.current_pixmap = pix
        self.update_display()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_display()

    def paste_action(self):
        self.url_in.setText(pyperclip.paste())

    def browse(self):
        p = QFileDialog.getExistingDirectory(self, "Mappa", self.path_lbl.text())
        if p: self.path_lbl.setText(p)

    def start(self):
        u = self.url_in.text().strip()
        if not u.startswith("http"): return
        self.log.clear()
        self.worker = DownloadThread(u, self.path_lbl.text(), self.type_cb.currentText())
        self.worker.log_signal.connect(self.add_log)
        self.worker.error_signal.connect(lambda e: self.add_log(f"HIBA: {e}", True))
        self.worker.state_signal.connect(self.lamp.set_state)
        self.worker.finished_signal.connect(lambda f: self.add_log(f"SIKER: {f}"))
        self.worker.start()

    def add_log(self, txt, err=False):
        if txt is None: return
        c = self.log.textCursor()
        c.movePosition(QTextCursor.MoveOperation.End)
        f = c.charFormat()
        f.setForeground(QColor('#e74c3c' if err else '#2c3e50'))
        c.insertText(txt + "\n", f)
        self.log.ensureCursorVisible()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())