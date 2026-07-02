"""
PDF Studio Pro
==============
A single-file, self-installing desktop app to Merge, Split and Extract
pages from PDF files, built with PyQt5.

HOW TO RUN
----------
Just run this file (e.g. press F5 in IDLE, or `python pdf_studio_pro.py`).
The first time it runs, it will automatically install any missing
libraries (PyQt5, pypdf) for you - no manual "pip install" needed.

No other files are required. Everything lives in this one script.
"""

# ---------------------------------------------------------------------------
# STEP 1: Auto-install required third-party libraries BEFORE importing them.
# This must run before anything else in the file, so nothing below ever
# raises "ModuleNotFoundError".
# ---------------------------------------------------------------------------
import sys
import os
import subprocess
import importlib

REQUIRED_PACKAGES = {
    # import_name : pip_install_name
    "PyQt5": "PyQt5",
    "pypdf": "pypdf",
}


def _ensure_pip_available():
    try:
        import pip  # noqa: F401
    except ImportError:
        import ensurepip
        ensurepip.bootstrap()


def install_missing_packages():
    missing = []
    for import_name, pip_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pip_name)

    if not missing:
        return

    print("PDF Studio Pro: installing required packages:", ", ".join(missing))
    _ensure_pip_available()

    for pip_name in missing:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet",
               "--disable-pip-version-check", pip_name]
        try:
            subprocess.check_call(cmd)
        except subprocess.CalledProcessError:
            # Retry with --user in case of a permissions issue on the machine.
            subprocess.check_call(cmd + ["--user"])

    importlib.invalidate_caches()


install_missing_packages()

# ---------------------------------------------------------------------------
# STEP 2: Now that everything is installed, safe to import them.
# ---------------------------------------------------------------------------
from PyQt5 import QtCore, QtGui, QtWidgets
from pypdf import PdfReader, PdfWriter


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def parse_page_ranges(text, max_pages):
    """Turn '1-3,5,7-8' into a 0-based page index list, in the order typed."""
    text = text.strip()
    if not text:
        raise ValueError("Please enter at least one page number, e.g. 1-3,5,7")

    indices = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            parts = chunk.split("-")
            if len(parts) != 2:
                raise ValueError(f"Invalid range: '{chunk}'")
            start, end = parts[0].strip(), parts[1].strip()
            if not start.isdigit() or not end.isdigit():
                raise ValueError(f"Invalid range: '{chunk}'")
            start, end = int(start), int(end)
            if start < 1 or end < 1:
                raise ValueError("Page numbers must start at 1")
            step = 1 if end >= start else -1
            for p in range(start, end + step, step):
                if p > max_pages:
                    raise ValueError(f"Page {p} does not exist (PDF has {max_pages} pages)")
                indices.append(p - 1)
        else:
            if not chunk.isdigit():
                raise ValueError(f"Invalid page number: '{chunk}'")
            p = int(chunk)
            if p < 1 or p > max_pages:
                raise ValueError(f"Page {p} does not exist (PDF has {max_pages} pages)")
            indices.append(p - 1)

    if not indices:
        raise ValueError("No valid pages were found in your input")
    return indices


def load_pdf_page_count(path):
    reader = PdfReader(path)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise ValueError("This PDF is password-protected and cannot be read")
    return len(reader.pages)


def make_app_icon():
    """Draws a simple colourful 'PDF' badge icon at runtime (no external file needed)."""
    size = 128
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)

    gradient = QtGui.QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QtGui.QColor("#B8A6E0"))
    gradient.setColorAt(1.0, QtGui.QColor("#F4A6C6"))
    painter.setBrush(QtGui.QBrush(gradient))
    painter.setPen(QtCore.Qt.NoPen)
    painter.drawRoundedRect(4, 4, size - 8, size - 8, 28, 28)

    painter.setPen(QtGui.QColor("#4A4A4A"))
    font = QtGui.QFont("Segoe UI", 30, QtGui.QFont.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), QtCore.Qt.AlignCenter, "PDF")
    painter.end()
    return QtGui.QIcon(pixmap)


# ---------------------------------------------------------------------------
# Reusable styled widgets
# ---------------------------------------------------------------------------
class ColorButton(QtWidgets.QPushButton):
    """A push button styled with a solid accent colour + hover/pressed shades."""

    def __init__(self, text, base_color, hover_color, pressed_color, parent=None):
        super().__init__(text, parent)
        self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setMinimumHeight(40)
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: {base_color};
                color: #3A3A3A;
                border: 1px solid rgba(0, 0, 0, 25);
                border-radius: 10px;
                padding: 8px 18px;
                font-weight: 600;
                font-size: 13px;
            }}
            QPushButton:hover {{
                background-color: {hover_color};
            }}
            QPushButton:pressed {{
                background-color: {pressed_color};
            }}
            QPushButton:disabled {{
                background-color: #ECECEC;
                color: #B0B0B0;
            }}
        """)


class SectionHeader(QtWidgets.QLabel):
    """Coloured banner used as a header inside each tab."""

    def __init__(self, title, subtitle, color_from, color_to, parent=None):
        super().__init__(parent)
        self.setTextFormat(QtCore.Qt.RichText)
        self.setText(
            f"<div style='color:#3A3A3A;'>"
            f"<span style='font-size:20px; font-weight:700;'>{title}</span><br>"
            f"<span style='font-size:12px; color:#5A5A5A;'>{subtitle}</span>"
            f"</div>"
        )
        self.setMinimumHeight(70)
        self.setStyleSheet(f"""
            QLabel {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 {color_from}, stop:1 {color_to});
                border-radius: 14px;
                padding: 14px 20px;
            }}
        """)


class StatusBar(QtWidgets.QLabel):
    """A small inline status label used inside each tab for success/error feedback."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self.clear_status()

    def show_success(self, msg):
        self.setText("✅ " + msg)
        self.setStyleSheet("color: #4C9A79; font-weight: 600; padding: 4px;")

    def show_error(self, msg):
        self.setText("⚠️ " + msg)
        self.setStyleSheet("color: #D98CA3; font-weight: 600; padding: 4px;")

    def clear_status(self):
        self.setText("")
        self.setStyleSheet("padding: 4px;")


# ---------------------------------------------------------------------------
# Tab 1: Merge PDFs
# ---------------------------------------------------------------------------
class MergeTab(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        header = SectionHeader(
            "🔗 Merge PDFs",
            "Combine multiple PDF files into a single document, in the order you choose.",
            "#AEE1E1", "#C9E4DE",
        )
        layout.addWidget(header)

        self.list_widget = QtWidgets.QListWidget()
        self.list_widget.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.list_widget.setDragDropMode(QtWidgets.QAbstractItemView.InternalMove)
        self.list_widget.setStyleSheet("""
            QListWidget {
                background: white;
                border: 2px solid #D6EEEE;
                border-radius: 10px;
                padding: 6px;
                font-size: 13px;
            }
            QListWidget::item {
                padding: 8px;
                border-radius: 6px;
            }
            QListWidget::item:selected {
                background: #AEE1E1;
                color: #2E5C5C;
            }
        """)
        layout.addWidget(self.list_widget, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_add = ColorButton("➕ Add PDFs", "#AEE1E1", "#9CD6D6", "#8AC9C9")
        self.btn_remove = ColorButton("🗑 Remove Selected", "#FFC9C9", "#FFB3B3", "#FF9E9E")
        self.btn_up = ColorButton("⬆ Move Up", "#D6CCF2", "#C7B9EA", "#B8A6E0")
        self.btn_down = ColorButton("⬇ Move Down", "#D6CCF2", "#C7B9EA", "#B8A6E0")
        self.btn_clear = ColorButton("♻ Clear All", "#E4E4E4", "#D8D8D8", "#CACACA")
        for b in (self.btn_add, self.btn_remove, self.btn_up, self.btn_down, self.btn_clear):
            btn_row.addWidget(b)
        layout.addLayout(btn_row)

        merge_row = QtWidgets.QHBoxLayout()
        self.btn_merge = ColorButton("🔀 Merge && Save As…", "#B5EAD7", "#A0DFC4", "#8CD3B2")
        self.btn_merge.setMinimumHeight(46)
        merge_row.addStretch(1)
        merge_row.addWidget(self.btn_merge)
        layout.addLayout(merge_row)

        self.status = StatusBar()
        layout.addWidget(self.status)

        self.btn_add.clicked.connect(self.add_files)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_up.clicked.connect(lambda: self.move_selected(-1))
        self.btn_down.clicked.connect(lambda: self.move_selected(1))
        self.btn_clear.clicked.connect(self.list_widget.clear)
        self.btn_merge.clicked.connect(self.merge_files)

    def add_files(self):
        files, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Select PDF files to merge", "", "PDF Files (*.pdf)"
        )
        for f in files:
            item = QtWidgets.QListWidgetItem(os.path.basename(f))
            item.setData(QtCore.Qt.UserRole, f)
            item.setToolTip(f)
            self.list_widget.addItem(item)
        self.status.clear_status()

    def remove_selected(self):
        for item in self.list_widget.selectedItems():
            self.list_widget.takeItem(self.list_widget.row(item))

    def move_selected(self, direction):
        row = self.list_widget.currentRow()
        if row < 0:
            return
        new_row = row + direction
        if 0 <= new_row < self.list_widget.count():
            item = self.list_widget.takeItem(row)
            self.list_widget.insertItem(new_row, item)
            self.list_widget.setCurrentRow(new_row)

    def merge_files(self):
        count = self.list_widget.count()
        if count < 2:
            self.status.show_error("Add at least two PDF files to merge.")
            return

        save_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save merged PDF as", "merged.pdf", "PDF Files (*.pdf)"
        )
        if not save_path:
            return

        writer = PdfWriter()
        try:
            for i in range(count):
                path = self.list_widget.item(i).data(QtCore.Qt.UserRole)
                writer.append(path)
            with open(save_path, "wb") as f:
                writer.write(f)
        except Exception as exc:
            self.status.show_error(f"Merge failed: {exc}")
            return
        finally:
            writer.close()

        self.status.show_success(f"Merged {count} files into: {save_path}")


# ---------------------------------------------------------------------------
# Tab 2: Split PDF
# ---------------------------------------------------------------------------
class SplitTab(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.page_count = 0

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        header = SectionHeader(
            "✂️ Split PDF",
            "Break one PDF into several separate PDF files.",
            "#FFDAC1", "#FFF3C4",
        )
        layout.addWidget(header)

        # Source file row
        src_row = QtWidgets.QHBoxLayout()
        self.input_path = QtWidgets.QLineEdit()
        self.input_path.setReadOnly(True)
        self.input_path.setPlaceholderText("No PDF selected…")
        self.input_path.setStyleSheet(self._line_edit_style())
        self.btn_browse = ColorButton("📂 Choose PDF", "#FFDAC1", "#FFCBA4", "#FFBC8C")
        src_row.addWidget(self.input_path, 1)
        src_row.addWidget(self.btn_browse)
        layout.addLayout(src_row)

        self.lbl_info = QtWidgets.QLabel("")
        self.lbl_info.setStyleSheet("color:#555; font-size:12px;")
        layout.addWidget(self.lbl_info)

        # Mode selection
        mode_box = QtWidgets.QGroupBox("Split mode")
        mode_box.setStyleSheet(self._group_box_style())
        mode_layout = QtWidgets.QVBoxLayout(mode_box)

        self.radio_each_page = QtWidgets.QRadioButton("Split into one PDF per page")
        self.radio_each_page.setChecked(True)
        self.radio_custom = QtWidgets.QRadioButton("Split by custom page ranges (e.g. 1-3,4-5,6)")
        mode_layout.addWidget(self.radio_each_page)
        mode_layout.addWidget(self.radio_custom)

        self.ranges_input = QtWidgets.QLineEdit()
        self.ranges_input.setPlaceholderText("e.g. 1-3, 4-5, 6")
        self.ranges_input.setEnabled(False)
        self.ranges_input.setStyleSheet(self._line_edit_style())
        mode_layout.addWidget(self.ranges_input)
        layout.addWidget(mode_box)

        # Output folder
        out_row = QtWidgets.QHBoxLayout()
        self.output_dir = QtWidgets.QLineEdit()
        self.output_dir.setReadOnly(True)
        self.output_dir.setPlaceholderText("Choose an output folder…")
        self.output_dir.setStyleSheet(self._line_edit_style())
        self.btn_out = ColorButton("📁 Output Folder", "#FFDAC1", "#FFCBA4", "#FFBC8C")
        out_row.addWidget(self.output_dir, 1)
        out_row.addWidget(self.btn_out)
        layout.addLayout(out_row)

        split_row = QtWidgets.QHBoxLayout()
        self.btn_split = ColorButton("✂ Split PDF", "#B5EAD7", "#A0DFC4", "#8CD3B2")
        self.btn_split.setMinimumHeight(46)
        split_row.addStretch(1)
        split_row.addWidget(self.btn_split)
        layout.addLayout(split_row)

        self.status = StatusBar()
        layout.addWidget(self.status)
        layout.addStretch(1)

        self.btn_browse.clicked.connect(self.choose_file)
        self.btn_out.clicked.connect(self.choose_output_dir)
        self.radio_custom.toggled.connect(self.ranges_input.setEnabled)
        self.btn_split.clicked.connect(self.split_pdf)

    @staticmethod
    def _line_edit_style():
        return """
            QLineEdit {
                background: white;
                border: 2px solid #FFE8D6;
                border-radius: 8px;
                padding: 8px;
                font-size: 13px;
            }
        """

    @staticmethod
    def _group_box_style():
        return """
            QGroupBox {
                background: #FFF6EA;
                border: 2px solid #FFE8D6;
                border-radius: 10px;
                margin-top: 8px;
                padding: 10px;
                font-weight: 600;
                color: #B08561;
            }
        """

    def choose_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select a PDF to split", "", "PDF Files (*.pdf)"
        )
        if not path:
            return
        try:
            self.page_count = load_pdf_page_count(path)
        except Exception as exc:
            self.status.show_error(str(exc))
            return
        self.input_path.setText(path)
        self.lbl_info.setText(f"Loaded: {os.path.basename(path)}  |  {self.page_count} page(s)")
        self.status.clear_status()

    def choose_output_dir(self):
        directory = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose output folder")
        if directory:
            self.output_dir.setText(directory)

    def split_pdf(self):
        input_path = self.input_path.text().strip()
        out_dir = self.output_dir.text().strip()

        if not input_path:
            self.status.show_error("Please choose a source PDF first.")
            return
        if not out_dir:
            self.status.show_error("Please choose an output folder.")
            return

        try:
            reader = PdfReader(input_path)
            base_name = os.path.splitext(os.path.basename(input_path))[0]

            if self.radio_each_page.isChecked():
                groups = [[i] for i in range(len(reader.pages))]
            else:
                groups_flat = parse_page_ranges(self.ranges_input.text(), len(reader.pages))
                # Custom mode: split ranges text by comma, one output file per comma-separated group
                groups = []
                for chunk in self.ranges_input.text().split(","):
                    chunk = chunk.strip()
                    if chunk:
                        groups.append(parse_page_ranges(chunk, len(reader.pages)))

            written = 0
            for idx, group in enumerate(groups, start=1):
                writer = PdfWriter()
                for page_index in group:
                    writer.add_page(reader.pages[page_index])
                out_path = os.path.join(out_dir, f"{base_name}_part{idx}.pdf")
                with open(out_path, "wb") as f:
                    writer.write(f)
                writer.close()
                written += 1

        except Exception as exc:
            self.status.show_error(f"Split failed: {exc}")
            return

        self.status.show_success(f"Created {written} PDF file(s) in: {out_dir}")


# ---------------------------------------------------------------------------
# Tab 3: Extract Pages into a Single PDF
# ---------------------------------------------------------------------------
class ExtractTab(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.page_count = 0

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        header = SectionHeader(
            "📎 Extract Pages",
            "Pick specific pages from a PDF and combine them into one new PDF.",
            "#D8C7EB", "#E8D5F0",
        )
        layout.addWidget(header)

        src_row = QtWidgets.QHBoxLayout()
        self.input_path = QtWidgets.QLineEdit()
        self.input_path.setReadOnly(True)
        self.input_path.setPlaceholderText("No PDF selected…")
        self.input_path.setStyleSheet(self._line_edit_style())
        self.btn_browse = ColorButton("📂 Choose PDF", "#D8C7EB", "#C9B3E0", "#BA9FD6")
        src_row.addWidget(self.input_path, 1)
        src_row.addWidget(self.btn_browse)
        layout.addLayout(src_row)

        self.lbl_info = QtWidgets.QLabel("")
        self.lbl_info.setStyleSheet("color:#555; font-size:12px;")
        layout.addWidget(self.lbl_info)

        pages_box = QtWidgets.QGroupBox("Pages to extract")
        pages_box.setStyleSheet("""
            QGroupBox {
                background: #F8F2FC;
                border: 2px solid #E8D5F0;
                border-radius: 10px;
                margin-top: 8px;
                padding: 10px;
                font-weight: 600;
                color: #8A6BAA;
            }
        """)
        pages_layout = QtWidgets.QVBoxLayout(pages_box)
        self.ranges_input = QtWidgets.QLineEdit()
        self.ranges_input.setPlaceholderText("e.g. 1,3,5-7  (order is preserved in the output PDF)")
        self.ranges_input.setStyleSheet(self._line_edit_style())
        pages_layout.addWidget(self.ranges_input)
        layout.addWidget(pages_box)

        extract_row = QtWidgets.QHBoxLayout()
        self.btn_extract = ColorButton("📎 Extract to New PDF", "#B5EAD7", "#A0DFC4", "#8CD3B2")
        self.btn_extract.setMinimumHeight(46)
        extract_row.addStretch(1)
        extract_row.addWidget(self.btn_extract)
        layout.addLayout(extract_row)

        self.status = StatusBar()
        layout.addWidget(self.status)
        layout.addStretch(1)

        self.btn_browse.clicked.connect(self.choose_file)
        self.btn_extract.clicked.connect(self.extract_pages)

    @staticmethod
    def _line_edit_style():
        return """
            QLineEdit {
                background: white;
                border: 2px solid #E8D5F0;
                border-radius: 8px;
                padding: 8px;
                font-size: 13px;
            }
        """

    def choose_file(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select a PDF to extract pages from", "", "PDF Files (*.pdf)"
        )
        if not path:
            return
        try:
            self.page_count = load_pdf_page_count(path)
        except Exception as exc:
            self.status.show_error(str(exc))
            return
        self.input_path.setText(path)
        self.lbl_info.setText(f"Loaded: {os.path.basename(path)}  |  {self.page_count} page(s)")
        self.status.clear_status()

    def extract_pages(self):
        input_path = self.input_path.text().strip()
        if not input_path:
            self.status.show_error("Please choose a source PDF first.")
            return

        try:
            reader = PdfReader(input_path)
            indices = parse_page_ranges(self.ranges_input.text(), len(reader.pages))
        except Exception as exc:
            self.status.show_error(str(exc))
            return

        save_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save extracted PDF as", "extracted.pdf", "PDF Files (*.pdf)"
        )
        if not save_path:
            return

        writer = PdfWriter()
        try:
            for idx in indices:
                writer.add_page(reader.pages[idx])
            with open(save_path, "wb") as f:
                writer.write(f)
        except Exception as exc:
            self.status.show_error(f"Extraction failed: {exc}")
            return
        finally:
            writer.close()

        self.status.show_success(f"Extracted {len(indices)} page(s) into: {save_path}")


# ---------------------------------------------------------------------------
# Main Window
# ---------------------------------------------------------------------------
class PDFStudioPro(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PDF Studio Pro")
        self.setWindowIcon(make_app_icon())
        self.resize(920, 640)
        self.setMinimumSize(760, 560)

        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        outer_layout = QtWidgets.QVBoxLayout(central)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Top banner
        banner = QtWidgets.QLabel()
        banner.setTextFormat(QtCore.Qt.RichText)
        banner.setText(
            "<div style='color:#4A4A4A;'>"
            "<span style='font-size:26px; font-weight:800;'>📄 PDF Studio Pro</span><br>"
            "<span style='font-size:13px; color:#6A6A6A;'>"
            "Merge &nbsp;•&nbsp; Split &nbsp;•&nbsp; Extract &mdash; all in one place</span>"
            "</div>"
        )
        banner.setMinimumHeight(90)
        banner.setStyleSheet("""
            QLabel {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #D9C6EA, stop:0.5 #F6D6E0, stop:1 #FFE8D6);
                padding: 18px 26px;
            }
        """)
        outer_layout.addWidget(banner)

        # Tabs
        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: none;
                background: #FBFAFD;
            }
            QTabBar::tab {
                background: #EDE7F6;
                color: #666;
                padding: 12px 26px;
                font-weight: 600;
                font-size: 13px;
                border-top-left-radius: 10px;
                border-top-right-radius: 10px;
                margin-right: 4px;
            }
            QTabBar::tab:selected {
                background: #FBFAFD;
                color: #9B7EDE;
            }
            QTabBar::tab:hover {
                background: #E0D6F2;
            }
        """)
        self.tabs.addTab(MergeTab(), "🔗 Merge")
        self.tabs.addTab(SplitTab(), "✂️ Split")
        self.tabs.addTab(ExtractTab(), "📎 Extract")
        outer_layout.addWidget(self.tabs, 1)

        self.statusBar().showMessage("Ready.")
        self.statusBar().setStyleSheet("background:#F4F6FB; color:#666;")


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet("QWidget { font-family: 'Segoe UI', Arial, sans-serif; }")

    window = PDFStudioPro()
    window.show()

    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
