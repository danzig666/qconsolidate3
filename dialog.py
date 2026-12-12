"""A native, palette-aware package planner with a cancellable export."""

from pathlib import Path
from time import monotonic

from qgis.core import (
    QgsProject,
    QgsSettings,
    QgsIconUtils,
    QgsWkbTypes,
    QgsVectorLayer,
    QgsRasterLayer,
)
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QIcon
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import layout_fonts
from .bundle import (
    GPKG,
    ORIGINAL,
    SAVED,
    SHP,
    LINK,
    INVALID,
    Cancelled,
    PackageError,
    export_project,
    plan,
    project_file,
    safe_name,
)


def heading(text, extra=0):
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    if font.pointSize() > 0:
        font.setPointSize(font.pointSize() + extra)
    label.setFont(font)
    return label


class PackageDialog(QDialog):
    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self.project = QgsProject.instance()
        self.busy = False
        self.cancelled = False
        self.result_path = None
        self.setWindowTitle("QConsolidate")
        self.setObjectName("qc")
        self.resize(720, 620)
        icon = QIcon(str(Path(__file__).parent / "icons" / "qconsolidate.svg"))
        self.setWindowIcon(icon)
        dark = self.palette().window().color().lightness() < 128
        surface, ink, muted, border, stripe, accent, tint = (
            ("#20272e", "#eef4f7", "#bdccd7", "#465665", "#28313b", "#80e3cb", "#173e3f")
            if dark
            else ("#ffffff", "#143149", "#476178", "#cddce4", "#f4f8fa", "#006e61", "#e7f6f1")
        )
        self.setStyleSheet(
            """
            QDialog#qc { background: SURFACE; }
            QDialog#qc QLabel, QDialog#qc QCheckBox { color: INK; }
            QDialog#qc QLabel#sub { color: MUTED; }
            QDialog#qc QLabel#status { background: TINT; color: ACCENT; padding: 7px 10px; border-radius: 5px; }
            QDialog#qc QLineEdit, QDialog#qc QComboBox, QDialog#qc QPushButton {
                color: INK; background: SURFACE; border: 1px solid BORDER;
                border-radius: 5px; padding: 7px 10px; min-height: 17px; }
            QDialog#qc QLineEdit:focus, QDialog#qc QComboBox:focus { border-color: ACCENT; }
            QDialog#qc QPushButton { padding: 7px 16px; }
            QDialog#qc QPushButton:hover { background: STRIPE; }
            QDialog#qc QPushButton:disabled { color: MUTED; background: STRIPE; }
            QDialog#qc QPushButton#primary:enabled {
                background: #00796e; color: white; border: 1px solid #00685f;
                border-radius: 5px; font-weight: bold; }
            QDialog#qc QPushButton#primary:hover:enabled { background: #006359; }
            QDialog#qc QTableWidget { background: SURFACE; alternate-background-color: STRIPE;
                border: 1px solid BORDER; border-radius: 5px; color: INK; }
            QDialog#qc QHeaderView::section { padding: 7px 8px; border: none;
                border-bottom: 1px solid BORDER; background-color: STRIPE; color: MUTED; }
            QDialog#qc QTableWidget::item { padding-left: 6px; }
        """.replace("SURFACE", surface)
            .replace("BORDER", border)
            .replace("INK", ink)
            .replace("MUTED", muted)
            .replace("STRIPE", stripe)
            .replace("ACCENT", accent)
            .replace("TINT", tint)
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        top = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icon.pixmap(52, 52))
        top.addWidget(logo)
        title = QVBoxLayout()
        title.addWidget(heading("Package project", 5))
        subtitle = QLabel("Create a QGZ project with local data and a layer manifest.")
        subtitle.setObjectName("sub")
        title.addWidget(subtitle)
        top.addLayout(title, 1)
        top.setSpacing(12)
        root.addLayout(top)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background: {border}")
        root.addWidget(line)
        self.controls = QWidget()
        body = QVBoxLayout(self.controls)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        root.addWidget(self.controls, 1)
        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        label = self.project.baseName() or "Project"
        self.name = QLineEdit(safe_name(label + " package"))
        self.name.setMaxLength(80)
        self.kind = QComboBox()
        self.kind.addItems(["Folder", "ZIP archive"])
        self.format = QComboBox()
        self.format.addItems([GPKG, SHP, ORIGINAL])
        default = (
            str(Path(self.project.fileName()).parent)
            if self.project.fileName()
            else str(Path.home())
        )
        self.location = QLineEdit(QgsSettings().value("qconsolidate3/folder", default, type=str))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        for col, (text, control) in enumerate(
            [("Package name", self.name), ("Output", self.kind), ("Data format", self.format)]
        ):
            form.addWidget(heading(text), 0, col)
            form.addWidget(control, 1, col)
        form.setColumnStretch(0, 2)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(2, 1)
        form.addWidget(heading("Destination folder"), 2, 0, 1, 3)
        form.addWidget(self.location, 3, 0, 1, 2)
        form.addWidget(browse, 3, 2)
        body.addLayout(form)

        header = QHBoxLayout()
        self.summary = heading("")
        header.addWidget(self.summary, 1)
        self.save = QPushButton("Save project…")
        self.save.clicked.connect(self.save_project)
        header.addWidget(self.save)
        body.addLayout(header)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Layer", "Action", "Details"])
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(max(34, self.fontMetrics().height() + 14))
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setMinimumSectionSize(125)
        self.table.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        body.addWidget(self.table, 1)
        self.links = QCheckBox(
            "Keep external layers linked. Recipients will need the original sources."
        )
        body.addWidget(self.links)
        self.fonts = QCheckBox("Include local layout fonts")
        self.fonts.setChecked(True)
        self.web = QCheckBox("Download public HTTPS layout assets")
        self.web.setToolTip(
            "Only enable for trusted projects. Web requests reveal your IP and requested URLs."
        )
        options = QHBoxLayout()
        options.addWidget(self.fonts)
        options.addWidget(self.web)
        body.addLayout(options)
        self.load_fonts = QPushButton("Load bundled fonts for this session")
        self.load_fonts.setVisible(bool(layout_fonts.packaged_fonts(self.project)))
        self.load_fonts.setToolTip(
            "Use only with trusted packages. Reopen the project after loading fonts."
        )
        self.load_fonts.clicked.connect(self.restore_fonts)
        body.addWidget(self.load_fonts)
        self.details = QLabel()
        self.details.setObjectName("sub")
        self.details.setWordWrap(True)
        body.addWidget(self.details)
        self.progress = QProgressBar()
        self.progress.hide()
        root.addWidget(self.progress)
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(34)
        root.addWidget(self.status)
        footer = QHBoxLayout()
        self.open = QPushButton("Show in folder")
        self.open.clicked.connect(self.show_output)
        self.open.hide()
        footer.addWidget(self.open)
        footer.addStretch()
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.reject)
        self.create = QPushButton("Create package")
        self.create.setObjectName("primary")
        self.create.setDefault(True)
        self.create.clicked.connect(self.start)
        footer.addWidget(self.close_btn)
        footer.addWidget(self.create)
        root.addLayout(footer)
        self.format.currentIndexChanged.connect(self.refresh)
        self.kind.currentIndexChanged.connect(self.validate)
        self.name.textChanged.connect(self.validate)
        self.location.textChanged.connect(self.validate)
        self.links.toggled.connect(self.validate)
        self.refresh()

    def browse(self):
        chosen = QFileDialog.getExistingDirectory(self, "Choose destination", self.location.text())
        if chosen:
            self.location.setText(chosen)

    def restore_fonts(self):
        failed = layout_fonts.load(layout_fonts.packaged_fonts(self.project))
        self.load_fonts.setEnabled(False)
        self.status.setText(
            "Some fonts failed to load."
            if failed
            else "Fonts loaded. Reopen this project to refresh layout text."
        )

    def save_project(self):
        self.iface.actionSaveProject().trigger()
        self.refresh()

    def refresh(self):
        self.items = plan(self.project, self.format.currentText())
        linked = sum(item.action == LINK for item in self.items)
        self.summary.setText(f"Layer plan   ·   {len(self.items)} total   ·   {linked} linked")
        self.links.setVisible(bool(linked))
        self.table.setRowCount(len(self.items))
        for row, item in enumerate(self.items):
            layer = self.project.mapLayer(item.id) or self.project.mainAnnotationLayer()
            details = item.reason
            if not details and isinstance(layer, QgsVectorLayer):
                details = QgsWkbTypes.displayString(layer.wkbType())
            elif not details and isinstance(layer, QgsRasterLayer):
                details = f"{layer.width()} × {layer.height()}"
            if not item.reason and layer.crs().authid():
                details += "  ·  " + layer.crs().authid()
            for col, text in enumerate((item.name, item.action, details)):
                cell = QTableWidgetItem(text)
                if col == 0:
                    cell.setIcon(QgsIconUtils.iconForLayer(layer))
                cell.setToolTip(text)
                self.table.setItem(row, col, cell)
        self.details.setText(
            (
                "Shapefile has field and type limits. Use GeoPackage for best fidelity. "
                if self.format.currentText() == SHP
                else ""
            )
            + "Pending edits are copied. Check font licenses, forms and connection details before sharing."
        )
        if self.format.currentText() == ORIGINAL:
            note = "Whole files include filtered rows and unused tables. Save file edits first. Scratch layers use GeoPackage."
            if any(i.action == SAVED for i in self.items):
                note += " Saved memory layers require Memory Layer Saver."
            self.details.setText(note)
        self.validate()

    def validate(self):
        if self.busy:
            return
        self.open.hide()
        self.progress.hide()
        error = ""
        try:
            project_file(self.project)
        except PackageError as exc:
            error = str(exc)
        self.save.setVisible(bool(error))
        name = self.name.text()
        parent = Path(self.location.text())
        dest = parent / (name + ".zip" if self.kind.currentIndex() else name)
        if not error:
            if not self.items:
                error = "Add at least one layer to the project."
            elif any(i.action == INVALID for i in self.items):
                error = next(i.reason for i in self.items if i.action == INVALID)
            elif any(i.action == LINK for i in self.items) and not self.links.isChecked():
                error = "Confirm the linked layers above to continue."
            elif not name or safe_name(name) != name:
                error = "Enter a valid package name without path separators or reserved characters."
            elif not self.location.text() or not parent.is_absolute() or not parent.is_dir():
                error = "Choose an existing destination folder."
            elif dest.exists():
                error = "That name is already in use. Choose another name or destination."
        self.status.setText(error or f"Output   ·   {dest}")
        self.create.setEnabled(not error)

    def reject(self):
        if self.busy:
            self.cancelled = True
            self.close_btn.setEnabled(False)
            self.status.setText("Cancelling…")
        else:
            super().reject()

    def tick(self, value, message):
        if monotonic() - self.last_update > 0.06 or value != self.progress.value():
            self.progress.setValue(value)
            self.status.setText(message)
            self.last_update = monotonic()
            QApplication.processEvents()
        if self.cancelled:
            raise Cancelled("Cancelled. No package was published.")

    def start(self):
        if self.busy:
            return
        self.refresh()
        if not self.create.isEnabled():
            return
        self.busy = True
        self.cancelled = False
        self.controls.setEnabled(False)
        self.create.setEnabled(False)
        self.close_btn.setText("Cancel")
        self.progress.show()
        self.last_update = 0
        self.result_path = None
        try:
            warnings = []
            self.result_path = export_project(
                self.project,
                self.location.text(),
                self.name.text(),
                self.format.currentText(),
                bool(self.kind.currentIndex()),
                self.links.isChecked(),
                self.tick,
                layout_warnings=warnings,
                include_fonts=self.fonts.isChecked(),
                download_web=self.web.isChecked(),
            )
            message = f"Package created  ·  {self.result_path}"
            if warnings:
                message = "Package created. Review layout warnings in manifest.json before sharing."
        except Exception as exc:
            message = str(exc) if isinstance(exc, Cancelled) else f"Package failed  ·  {exc}"
        finally:
            self.busy = False
            self.controls.setEnabled(True)
            self.close_btn.setEnabled(True)
            self.close_btn.setText("Close")
            self.validate()
        self.status.setText(message)
        if self.result_path:
            self.progress.setValue(100)
            self.progress.show()
            self.open.show()
            QgsSettings().setValue("qconsolidate3/folder", self.location.text())

    def show_output(self):
        folder = self.result_path if self.result_path.is_dir() else self.result_path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
