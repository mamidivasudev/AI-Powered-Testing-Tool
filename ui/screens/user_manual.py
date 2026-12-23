"""Manual workspace. Keep browser objects on their owning worker thread."""
from __future__ import annotations

import threading
from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLineEdit,
    QComboBox, QCheckBox, QSpinBox, QLabel, QPlainTextEdit, QListWidget, QMessageBox,
    QFileDialog, QSplitter, QScrollArea, QDialog)
from urllib.parse import urlsplit

from core.safety.policy import SafetyPolicyEngine
from services.user_manual import Manual, recording_section


class Scan(QThread):
    message = Signal(str)

    def __init__(self, config, args, parent):
        super().__init__(parent)
        self.cfg, self.args = config, args
        self.cancel = threading.Event()
        self.sections, self.notes, self.blocked, self.app_name = [], [], [], ''

    def run(self):
        try:
            url, channel, limit, images, user, password, ai, mask, signin = self.args
            scan = Manual(url,channel,limit,images,self.message.emit,self.cancel,mask,signin)
            self.sections = scan.scan(self.cfg,user,password,ai)
            self.notes = scan.notes
            self.blocked = scan.blocked_assets
            self.app_name = scan.app_name
        except Exception as exc:
            self.notes = [f'Scan failed ({type(exc).__name__}). Check the URL, dependencies and test login.']
        finally:
            self.args = ()


class ManualScreen(QWidget):
    def __init__(self, settings, db=None):
        super().__init__()
        self.settings = settings
        self.db = db
        self.job = None
        self.sections = []
        self.current = -1
        root = QVBoxLayout(self)
        root.setContentsMargins(24,18,24,18)
        heading = QLabel('User Manual')
        heading.setStyleSheet('font-size: 23px; font-weight: 700')
        root.addWidget(heading)
        hint = QLabel('Use a read-only test account and dummy data. Review every image and label before export.')
        hint.setWordWrap(True)
        root.addWidget(hint)

        def row(*items):
            layout = QHBoxLayout()
            for item in items:
                layout.addWidget(item)
            root.addLayout(layout)

        self.title = QLineEdit('Application user manual')
        self.url = QLineEdit()
        self.url.setPlaceholderText('Application or login URL')
        self.browser = QComboBox()
        self.browser.addItems(['Chrome','Edge','Playwright Chromium'])
        self.limit = QSpinBox()
        self.limit.setRange(2,500)
        self.limit.setValue(40)
        self.limit.setPrefix('Pages  ')
        row(self.title,self.browser,self.limit)
        self.user,self.password = QLineEdit(),QLineEdit()
        self.user.setPlaceholderText('Test username')
        self.password.setPlaceholderText('Test password')
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        row(self.url,self.user,self.password)
        self.images = QCheckBox('Include screenshots')
        self.images.setChecked(True)
        self.ai = QCheckBox('Send labels to Ollama')
        self.signin = QCheckBox('Include the Sign in page')
        self.signin.setToolTip('Off: the manual starts after sign-in.')
        self.mask = QCheckBox('Hide data in pictures')
        self.mask.setToolTip('Greys out inputs, tables and images, and hides e-mails and long numbers in the text. Off: use test data only.')
        self.ai.setToolTip('Uses the configured Ollama endpoint. Screenshots are not sent.')
        self.start_btn = QPushButton('Scan menus')
        self.stop_btn = QPushButton('Stop')
        self.stop_btn.setEnabled(False)
        self.load_btn = QPushButton('Add recording JSON')
        self.saved_btn = QPushButton('Add saved recording')
        self.saved_btn.setToolTip('Pick a recording already saved in this application.')
        row(self.images,self.signin,self.mask,self.ai,self.start_btn,self.stop_btn,self.load_btn,self.saved_btn)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.listing = QListWidget()
        split.addWidget(self.listing)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.name = QLineEdit()
        self.name.setPlaceholderText('Section title')
        self.preview = QPushButton('View screenshot')
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText('Select a captured page to review or edit its instructions.')
        for widget in (self.name,self.preview,self.text):
            layout.addWidget(widget)
        split.addWidget(panel)
        split.setSizes([230,540])
        root.addWidget(split,1)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(78)
        self.log.setPlaceholderText('Scan activity and coverage warnings')
        root.addWidget(self.log)
        self.remove = QPushButton('Remove section')
        self.strip = QPushButton('Remove image')
        self.fmt = QComboBox()
        self.fmt.addItems(['Both','Word','PDF'])
        self.save = QPushButton('Export manual')
        row(self.remove,self.strip,self.fmt,self.save)
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.load_btn.clicked.connect(self.load)
        self.saved_btn.clicked.connect(self.load_saved)
        self.listing.currentRowChanged.connect(self.select)
        self.preview.clicked.connect(self.show_image)
        self.remove.clicked.connect(self.delete)
        self.strip.clicked.connect(self.remove_image)
        self.save.clicked.connect(self.write)
        self.select(-1)

    def busy(self):
        return self.job is not None

    def stop(self):
        if self.job:
            self.job.cancel.set()
            self.log.appendPlainText('Stopping after the current operation. Please wait before closing.')

    def start(self):
        if self.busy():
            return
        if not self.url.text().strip() or bool(self.user.text()) != bool(self.password.text()):
            QMessageBox.warning(self,'Setup','Enter the URL and either both login fields or neither.')
            return
        if self.sections and QMessageBox.question(self,'New scan','Replace the current draft?') != QMessageBox.StandardButton.Yes:
            return
        if not self.allow_host(self.url.text().strip()):
            return
        args = (self.url.text().strip(),['chrome','msedge',None][self.browser.currentIndex()],
                self.limit.value(),self.images.isChecked(),self.user.text(),self.password.text(),self.ai.isChecked(),
                self.mask.isChecked(), self.signin.isChecked())
        self.password.clear()
        self.reset([])
        self.log.setPlainText('Starting browser…')
        self.job = Scan(self.settings.model_copy(deep=True),args,self)
        self.job.message.connect(self.log.appendPlainText)
        self.job.finished.connect(self.complete)
        self.start_btn.setEnabled(False)
        self.load_btn.setEnabled(False)
        self.saved_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.job.start()

    def allow_host(self, url):
        """Ask before scanning a site that is not in Allowed Hosts; the choice lasts until the app is closed."""
        try:
            parts = urlsplit(url)
            host, port = (parts.hostname or '').lower(), parts.port or (443 if parts.scheme == 'https' else 80)
        except ValueError:
            QMessageBox.warning(self,'Setup','The URL is not valid.')
            return False
        if not host or SafetyPolicyEngine()._host_matches(host, self.settings.execution.allowed_hosts, port):
            return True
        ask = QMessageBox.question(self,'Allow this site?',
            f"'{host}' is not in Allowed Hosts.\n\nOnly scan a site you are authorised to test. "
            f"Allow '{host}' until the app is closed?")
        if ask != QMessageBox.StandardButton.Yes:
            return False
        self.settings.execution.allowed_hosts = list(dict.fromkeys([*self.settings.execution.allowed_hosts, host]))
        return True

    def complete(self):
        job = self.job
        self.job = None
        self.reset(job.sections)
        self.start_btn.setEnabled(True)
        self.load_btn.setEnabled(True)
        self.saved_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.log.appendPlainText(f'{len(self.sections)} sections. Review coverage before exporting.')
        for note in job.notes:
            self.log.appendPlainText(note)
        if job.sections and job.app_name and self.title.text().strip() in ('', 'Application user manual'):
            self.title.setText(f'{job.app_name} user manual')  # named after what was tested, unless the user typed a title
        if job.blocked and not job.sections:
            self.allow_assets(job.blocked)
        job.deleteLater()

    def allow_assets(self, hosts):
        """The sign-in may need outside addresses (fonts, speed check): ask, never allow silently."""
        names = ', '.join(hosts[:6])
        ask = QMessageBox.question(self,'Allow outside addresses?',
            f"The scan could not sign in. The page asked for these outside addresses, which are blocked:\n\n{names}\n\n"
            "They are only read (fonts, scripts, speed check); nothing is sent to them from your data. "
            "Allow them until the app is closed? Then enter the password again and click Scan menus.")
        if ask == QMessageBox.StandardButton.Yes:
            self.settings.execution.allowed_asset_hosts = list(dict.fromkeys(
                [*self.settings.execution.allowed_asset_hosts, *hosts]))
            self.log.appendPlainText('Allowed: ' + names + '. Enter the password again and click Scan menus.')

    def commit(self):
        if self.current >= 0:
            part = self.sections[self.current]
            part.text = self.text.toPlainText()
            part.title = self.name.text().strip() or part.title
            self.listing.item(self.current).setText(part.title)

    def reset(self, parts):
        self.current = -1
        self.listing.clear()
        self.sections = parts
        self.listing.addItems([p.title for p in parts])
        if parts:
            self.listing.setCurrentRow(0)
        else:
            self.select(-1)

    def select(self, idx):
        self.commit()
        self.current = idx
        part = self.sections[idx] if idx >= 0 else None
        self.name.setText(part.title if part else '')
        self.text.setPlainText(part.text if part else '')
        for w in (self.name,self.text,self.remove,self.save):
            w.setEnabled(bool(part))
        for w in (self.strip,self.preview):
            w.setEnabled(bool(part and part.image))

    def delete(self):
        i = self.current
        self.reset(self.sections[:i]+self.sections[i+1:])

    def remove_image(self):
        self.sections[self.current].image = b''
        self.select(self.current)

    def show_image(self):
        dlg = QDialog(self)
        dlg.setWindowTitle('Review image • scroll to inspect')
        area = QScrollArea()
        label = QLabel()
        pix = QPixmap()
        pix.loadFromData(self.sections[self.current].image)
        label.setPixmap(pix)
        label.resize(pix.size())
        area.setWidget(label)
        QVBoxLayout(dlg).addWidget(area)
        dlg.resize(960,640)
        dlg.exec()

    def load(self):
        path,_ = QFileDialog.getOpenFileName(self,'Open recording','','Recording (*.json)')
        if path:
            try:
                part = recording_section(path)
            except Exception:
                QMessageBox.warning(self,'Recording','Select an exported RecordOnce recording JSON with enabled steps.')
                return
            self.commit()
            self.reset(self.sections+[part])
            self.listing.setCurrentRow(len(self.sections)-1)

    def load_saved(self):
        from PySide6.QtWidgets import QInputDialog
        from services.user_manual import saved_recordings, recording_to_section
        try:
            found = saved_recordings(self.db) if self.db else []
        except Exception:
            found = []
        if not found:
            QMessageBox.information(self,'Recording','No saved recordings found. Use "Add recording JSON" instead.')
            return
        names = [f'{n} (v{r.version})' for n,r in found]
        pick,ok = QInputDialog.getItem(self,'Saved recording','Choose a recording:',names,0,False)
        if not ok:
            return
        name,rec = found[names.index(pick)]
        try:
            part = recording_to_section(rec,name)
        except Exception:
            QMessageBox.warning(self,'Recording','This recording has no enabled steps.')
            return
        self.commit()
        self.reset(self.sections+[part])
        self.listing.setCurrentRow(len(self.sections)-1)

    def write(self):
        self.commit()
        folder = QFileDialog.getExistingDirectory(self,'Choose manual destination')
        if folder:
            try:
                from reporting.manual_export import export
                path = export(folder,self.title.text().strip() or 'User manual',self.sections,self.fmt.currentText())
                QMessageBox.information(self,'Manual exported',str(path))
            except Exception as exc:
                QMessageBox.warning(self,'Export failed',str(exc))
