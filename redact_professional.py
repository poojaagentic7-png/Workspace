"""
Redact Professional
====================
A single-file, self-installing desktop PDF viewer and redaction tool.

Features
--------
- Open and view PDF files (page navigation, zoom, page thumbnails).
- Find & Redact: search for any text, review matches, redact all or
  selected occurrences.
- Auto PII Detection: scan the document for common categories of
  sensitive information (emails, phone numbers, SSNs, credit cards,
  names, addresses, etc.) and redact selected findings.
- Redactions are staged as real PDF redaction annotations while you
  work (so they can be undone / cleared), and are only permanently
  burned into the document -- removing the underlying text and image
  data -- when you click "Save Redacted PDF". The saved file cannot
  have the redacted content recovered from its text layer.

HOW TO RUN
----------
Just run this file (e.g. press F5 in IDLE, or `python redact_professional.py`).
The first time it runs, it will automatically install the required
libraries (PyQt6, PyMuPDF) for you. It will also make a best-effort,
non-blocking attempt to install spaCy + its small English model for
higher quality person-name detection; if that isn't available on your
machine the app still runs fully, using a built-in heuristic fallback
for name detection (see the notice in the "Auto PII Detection" tab).

No other files are required to run the app -- everything lives here.
"""

# ---------------------------------------------------------------------------
# STEP 1: Auto-install required third-party libraries BEFORE importing them.
# This must happen before any other import in this file so the script
# never raises "ModuleNotFoundError" for the user.
# ---------------------------------------------------------------------------
import sys
import os
import re
import subprocess
import importlib

APP_NAME = "Redact Professional"

# Required (hard dependency): the app cannot run without these.
REQUIRED_PACKAGES = {
    # import_name : pip_install_name
    "PyQt6": "PyQt6",
    "fitz": "PyMuPDF",
}


def _ensure_pip_available():
    try:
        import pip  # noqa: F401
    except ImportError:
        import ensurepip
        ensurepip.bootstrap()


def install_required_packages():
    """Install PyQt6 and PyMuPDF if missing. Raises SystemExit on failure."""
    missing = []
    for import_name, pip_name in REQUIRED_PACKAGES.items():
        try:
            importlib.import_module(import_name)
        except ImportError:
            missing.append(pip_name)

    if not missing:
        return

    print(f"{APP_NAME}: installing required packages: {', '.join(missing)} ...")
    _ensure_pip_available()

    for pip_name in missing:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet",
               "--disable-pip-version-check", pip_name]
        try:
            subprocess.check_call(cmd)
        except subprocess.CalledProcessError:
            try:
                subprocess.check_call(cmd + ["--user"])
            except subprocess.CalledProcessError as exc:
                print(f"\n{APP_NAME}: FAILED to install required package "
                      f"'{pip_name}'.\nPlease install it manually with:\n"
                      f"    {sys.executable} -m pip install {pip_name}\n")
                raise SystemExit(1) from exc

    importlib.invalidate_caches()


def install_optional_nlp():
    """
    Best-effort, non-blocking attempt to install spaCy and its small
    English model for higher-accuracy person-name detection.

    This is entirely optional: if it fails for any reason (no internet,
    unsupported Python version, disk space, etc.) the app still works,
    falling back to a regex/heuristic name detector. Any failure here is
    swallowed so it can never crash or block application startup.
    """
    try:
        try:
            import spacy  # noqa: F401
        except Exception:
            print(f"{APP_NAME}: attempting optional install of spaCy "
                  "(for improved name detection) ...")
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet",
                 "--disable-pip-version-check", "spacy"],
                timeout=180, check=False,
            )
        try:
            import spacy
            try:
                spacy.load("en_core_web_sm")
            except Exception:
                print(f"{APP_NAME}: attempting optional download of the "
                      "spaCy English model ...")
                subprocess.run(
                    [sys.executable, "-m", "spacy", "download", "en_core_web_sm"],
                    timeout=300, check=False,
                )
        except Exception:
            pass
    except Exception:
        # Never let optional tooling break the app.
        pass


install_required_packages()
install_optional_nlp()

# ---------------------------------------------------------------------------
# STEP 2: Now that everything required is installed, safe to import them.
# ---------------------------------------------------------------------------
from dataclasses import dataclass
from PyQt6 import QtCore, QtGui, QtWidgets
import fitz  # PyMuPDF


# ---------------------------------------------------------------------------
# PII detection: regex patterns and category metadata
# ---------------------------------------------------------------------------
EMAIL_PATTERN = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"

PHONE_PATTERN = (
    r"(?<!\d)(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)"
)

SSN_PATTERN = r"\b\d{3}-\d{2}-\d{4}\b"

IP_PATTERN = (
    r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"
)

DATE_PATTERN = (
    r"\b(?:(?:0?[1-9]|1[0-2])[/-](?:0?[1-9]|[12]\d|3[01])[/-](?:\d{4}|\d{2})"
    r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+"
    r"\d{1,2},?\s+\d{4})\b"
)

ADDRESS_PATTERN = (
    r"\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s){1,4}"
    r"(?:Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Lane|Ln|Drive|Dr|"
    r"Court|Ct|Circle|Cir|Way|Place|Pl|Square|Sq|Terrace|Ter|Highway|Hwy)\.?\b"
)

# Generic alphanumeric patterns -- these are intentionally broad and are
# only reported when a supporting keyword is found nearby (see
# PIIDetector.detect_with_context), which keeps false positives manageable.
DRIVER_LICENSE_PATTERN = r"\b[A-Z]{1,2}\d{5,8}\b"
PASSPORT_PATTERN = r"\b[A-Z]{1,2}\d{6,9}\b"
BANK_ACCOUNT_PATTERN = r"\b\d{8,17}\b"

# Order matters for display; "SEARCH" is used internally for Find & Redact
# results and is not shown as a selectable PII checkbox.
CATEGORY_LABELS = {
    "PERSON": "Person Names",
    "EMAIL": "Email Addresses",
    "PHONE": "Phone Numbers",
    "DOB": "Dates of Birth",
    "ADDRESS": "Home Addresses",
    "SSN": "Social Security Numbers",
    "DRIVER_LICENSE": "Driver's License Numbers",
    "PASSPORT": "Passport Numbers",
    "CREDIT_CARD": "Credit Card Numbers",
    "BANK_ACCOUNT": "Bank Account Numbers",
    "IP_ADDRESS": "IP Addresses",
    "SEARCH": "Search Match",
}

CATEGORY_COLORS = {
    "PERSON": "#FF6B9D",
    "EMAIL": "#4FD1C5",
    "PHONE": "#63B3ED",
    "DOB": "#F6AD55",
    "ADDRESS": "#B794F4",
    "SSN": "#FC8181",
    "DRIVER_LICENSE": "#F6E05E",
    "PASSPORT": "#68D391",
    "CREDIT_CARD": "#FF8C69",
    "BANK_ACCOUNT": "#4FBDBA",
    "IP_ADDRESS": "#90CDF4",
    "SEARCH": "#7C5CFC",
}


def luhn_valid(number_str):
    """Validate a digit string against the Luhn checksum (credit cards)."""
    digits = [int(d) for d in re.sub(r"\D", "", number_str)]
    if len(digits) < 13:
        return False
    checksum = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


@dataclass
class Match:
    """A single redaction candidate: a piece of text found on a page."""
    page: int
    rect: tuple  # (x0, y0, x1, y1) in PDF page coordinates
    text: str
    category: str
    match_id: int = 0


class PIIDetector:
    """
    Detects categories of sensitive information in raw page text.

    Person-name detection prefers spaCy's statistical NER model when
    available (much higher accuracy, understands context). If spaCy or
    its English model is not installed, a lightweight heuristic based on
    capitalized word sequences is used instead. The heuristic is clearly
    marked as lower-confidence in the UI.
    """

    def __init__(self):
        self.nlp = None
        # one of: "ready", "no_model", "not_installed"
        self.nlp_status = "not_installed"
        self._load_spacy()

    def _load_spacy(self):
        try:
            import spacy
        except Exception:
            self.nlp_status = "not_installed"
            return
        try:
            self.nlp = spacy.load("en_core_web_sm")
            self.nlp_status = "ready"
        except Exception:
            self.nlp_status = "no_model"

    def status_message(self):
        if self.nlp_status == "ready":
            return ("Using the spaCy statistical model for accurate "
                    "person-name detection.")
        if self.nlp_status == "no_model":
            return ("spaCy is installed but its English model is missing, "
                    "so person names use a basic heuristic. For better "
                    "accuracy, run:\n"
                    "  python -m spacy download en_core_web_sm")
        return ("spaCy is not installed, so person names use a basic "
                "capitalization heuristic (may miss names or flag false "
                "positives). For better accuracy, run:\n"
                "  pip install spacy\n"
                "  python -m spacy download en_core_web_sm")

    # -- individual detectors -------------------------------------------------
    def detect_persons(self, text):
        if self.nlp is not None:
            doc = self.nlp(text)
            found = {ent.text.strip() for ent in doc.ents
                     if ent.label_ == "PERSON" and len(ent.text.strip()) > 1}
            return sorted(found)

        # Heuristic fallback: 2-3 consecutive capitalized words.
        pattern = re.compile(r"\b([A-Z][a-zA-Z'\-]+(?:\s+[A-Z][a-zA-Z'\-]+){1,2})\b")
        stop_starts = {"The", "This", "That", "These", "Those", "There",
                       "However", "Please", "Note", "Page", "Table", "Figure",
                       "Section", "Chapter", "Appendix"}
        found = {m.group(1) for m in pattern.finditer(text)
                 if m.group(1).split()[0] not in stop_starts}
        return sorted(found)

    @staticmethod
    def detect_by_regex(text, pattern, flags=0):
        return sorted({m.group(0).strip() for m in re.finditer(pattern, text, flags)})

    @staticmethod
    def detect_credit_cards(text):
        found = set()
        for m in re.finditer(r"\b(?:\d[ -]?){13,19}\b", text):
            if luhn_valid(m.group(0)):
                found.add(m.group(0).strip())
        return sorted(found)

    @staticmethod
    def detect_with_context(text, number_pattern, keywords, window=40):
        """Only report a generic numeric match if a supporting keyword
        (e.g. 'license', 'passport', 'account') appears just before it."""
        found = set()
        for m in re.finditer(number_pattern, text):
            start = max(0, m.start() - window)
            context = text[start:m.start()].lower()
            if any(k in context for k in keywords):
                found.add(m.group(0).strip())
        return sorted(found)

    def detect(self, text, categories):
        """Return a list of (matched_text, category_key) tuples for the
        requested categories found in `text`."""
        results = []
        if "EMAIL" in categories:
            results += [(t, "EMAIL") for t in self.detect_by_regex(text, EMAIL_PATTERN)]
        if "PHONE" in categories:
            results += [(t, "PHONE") for t in self.detect_by_regex(text, PHONE_PATTERN)]
        if "SSN" in categories:
            results += [(t, "SSN") for t in self.detect_by_regex(text, SSN_PATTERN)]
        if "IP_ADDRESS" in categories:
            results += [(t, "IP_ADDRESS") for t in self.detect_by_regex(text, IP_PATTERN)]
        if "DOB" in categories:
            results += [(t, "DOB") for t in self.detect_by_regex(text, DATE_PATTERN, re.IGNORECASE)]
        if "ADDRESS" in categories:
            results += [(t, "ADDRESS") for t in self.detect_by_regex(text, ADDRESS_PATTERN, re.IGNORECASE)]
        if "CREDIT_CARD" in categories:
            results += [(t, "CREDIT_CARD") for t in self.detect_credit_cards(text)]
        if "DRIVER_LICENSE" in categories:
            results += [(t, "DRIVER_LICENSE") for t in self.detect_with_context(
                text, DRIVER_LICENSE_PATTERN, ["license", "dl#", "driver", "lic."])]
        if "PASSPORT" in categories:
            results += [(t, "PASSPORT") for t in self.detect_with_context(
                text, PASSPORT_PATTERN, ["passport", "pspt"])]
        if "BANK_ACCOUNT" in categories:
            results += [(t, "BANK_ACCOUNT") for t in self.detect_with_context(
                text, BANK_ACCOUNT_PATTERN, ["account", "acct", "iban", "routing"])]
        if "PERSON" in categories:
            results += [(t, "PERSON") for t in self.detect_persons(text)]
        return results


# ---------------------------------------------------------------------------
# PDF engine: wraps a fitz.Document and owns all redaction state
# ---------------------------------------------------------------------------
class PDFEngine:
    """
    Owns the open PyMuPDF document and the current set of *pending*
    (staged, not-yet-permanent) redaction annotations.

    Redactions are only permanently applied -- removing the underlying
    text/image content -- inside save_redacted(). Everything before that
    is fully reversible via undo_last() / clear_pending().
    """

    def __init__(self):
        self.doc = None
        self.path = None
        self.pending = []  # list of (page_number, fitz.Annot)

    def open(self, path, password=None):
        doc = fitz.open(path)
        if doc.page_count == 0:
            doc.close()
            raise ValueError("This PDF has no pages.")
        if doc.needs_pass:
            if not doc.authenticate(password or ""):
                doc.close()
                raise PermissionError("password_required")
        self.close()
        self.doc = doc
        self.path = path
        self.pending = []
        return doc.page_count

    def close(self):
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass
        self.doc = None
        self.path = None
        self.pending = []

    @property
    def is_open(self):
        return self.doc is not None

    @property
    def page_count(self):
        return self.doc.page_count if self.doc else 0

    @property
    def pending_count(self):
        return len(self.pending)

    def render_page(self, page_num, scale):
        """Render a page to a QPixmap at the given zoom scale."""
        page = self.doc[page_num]
        matrix = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=matrix, alpha=False)
        image = QtGui.QImage(
            pix.samples, pix.width, pix.height, pix.stride,
            QtGui.QImage.Format.Format_RGB888,
        ).copy()
        return QtGui.QPixmap.fromImage(image)

    def get_page_text(self, page_num):
        return self.doc[page_num].get_text("text")

    def search_text(self, query):
        """Find every occurrence of `query` on every page."""
        results = []
        query = query.strip()
        if not query:
            return results
        for pno in range(self.page_count):
            page = self.doc[pno]
            for rect in page.search_for(query):
                results.append(Match(pno, (rect.x0, rect.y0, rect.x1, rect.y1),
                                      query, "SEARCH"))
        return results

    def detect_pii(self, detector, categories):
        """Run PII detection over every page and locate each finding's
        exact bounding box on that page."""
        results = []
        for pno in range(self.page_count):
            text = self.get_page_text(pno)
            found = detector.detect(text, categories)
            if not found:
                continue
            page = self.doc[pno]
            for matched_text, category in found:
                for rect in page.search_for(matched_text):
                    results.append(Match(pno, (rect.x0, rect.y0, rect.x1, rect.y1),
                                          matched_text, category))
        return results

    def mark_redaction(self, page_num, rect_tuple):
        """Stage a redaction: draws a real (but not-yet-applied) redact
        annotation so the marked area is clearly visible in the preview."""
        page = self.doc[page_num]
        rect = fitz.Rect(*rect_tuple)
        annot = page.add_redact_annot(rect, fill=(0, 0, 0), cross_out=False)
        try:
            annot.set_colors(stroke=(1, 0.25, 0.3), fill=(0, 0, 0))
            annot.update()
        except Exception:
            pass
        self.pending.append((page_num, annot))
        return annot

    def undo_last(self):
        if not self.pending:
            return False
        page_num, annot = self.pending.pop()
        try:
            self.doc[page_num].delete_annot(annot)
        except Exception:
            pass
        return True

    def clear_pending(self):
        for page_num, annot in self.pending:
            try:
                self.doc[page_num].delete_annot(annot)
            except Exception:
                pass
        self.pending.clear()

    def save_redacted(self, out_path):
        """Permanently burn in every staged redaction and save a new file.

        Uses PyMuPDF's apply_redactions(), which removes the underlying
        text and image pixels beneath each marked rectangle -- the
        content is not recoverable from the saved file's text layer.
        """
        if not self.pending:
            raise ValueError("There are no marked redactions to apply.")
        if self.path and os.path.abspath(out_path) == os.path.abspath(self.path):
            raise ValueError("Please save to a different filename than the "
                              "original PDF (the original file is still open).")

        touched_pages = sorted({pno for pno, _ in self.pending})
        for pno in touched_pages:
            self.doc[pno].apply_redactions()

        self.doc.save(out_path, garbage=4, deflate=True)
        applied = len(self.pending)
        self.pending.clear()
        return applied


# ---------------------------------------------------------------------------
# Reusable, colourful UI building blocks (dark theme)
# ---------------------------------------------------------------------------
class ActionButton(QtWidgets.QPushButton):
    """A push button with a solid, vibrant accent colour + hover/press states."""

    def __init__(self, text, base, hover, pressed, text_color="#FFFFFF", parent=None):
        super().__init__(text, parent)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setStyleSheet(f"""
            QPushButton {{
                background-color: {base};
                color: {text_color};
                border: none;
                border-radius: 8px;
                padding: 7px 14px;
                font-weight: 600;
                font-size: 12px;
            }}
            QPushButton:hover {{ background-color: {hover}; }}
            QPushButton:pressed {{ background-color: {pressed}; }}
            QPushButton:disabled {{ background-color: #33333F; color: #6E6E7C; }}
        """)


def make_checkable_item(label, match, color_hex=None):
    item = QtWidgets.QListWidgetItem(label)
    item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
    item.setCheckState(QtCore.Qt.CheckState.Unchecked)
    item.setData(QtCore.Qt.ItemDataRole.UserRole, match)
    if color_hex:
        item.setForeground(QtGui.QBrush(QtGui.QColor(color_hex)))
    return item


def section_label(text):
    lbl = QtWidgets.QLabel(text)
    lbl.setStyleSheet("""
        color: #8A8AA0; font-size: 11px; font-weight: 700;
        letter-spacing: 1px; padding: 10px 4px 4px 4px;
    """)
    return lbl


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------
class RedactProfessional(QtWidgets.QMainWindow):
    BASE_RENDER_SCALE = 1.5  # fitz scale corresponding to 100% zoom
    THUMB_SCALE = 0.18
    MAX_THUMBNAILS_WITH_PREVIEW = 200

    def __init__(self):
        super().__init__()
        self.engine = PDFEngine()
        self.detector = PIIDetector()

        self.current_page = 0
        self.zoom_percent = 100
        self._match_counter = 0
        self.search_matches = []
        self.pii_matches = []

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(self._make_app_icon())
        self.resize(1360, 860)
        self.setMinimumSize(1080, 680)

        self._build_toolbar()
        self._build_central_layout()
        self.statusBar().showMessage("Open a PDF to get started.")
        self._sync_ui_enabled_state()
        self._update_redaction_badge()

    # -- window chrome ---------------------------------------------------
    def _make_app_icon(self):
        size = 128
        pixmap = QtGui.QPixmap(size, size)
        pixmap.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(pixmap)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        gradient = QtGui.QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0.0, QtGui.QColor("#7C5CFC"))
        gradient.setColorAt(1.0, QtGui.QColor("#22D3B4"))
        painter.setBrush(QtGui.QBrush(gradient))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.drawRoundedRect(4, 4, size - 8, size - 8, 26, 26)
        painter.setBrush(QtGui.QBrush(QtGui.QColor("#12121A")))
        painter.drawRoundedRect(30, 46, size - 60, 26, 6, 6)
        painter.setPen(QtGui.QColor("#FFFFFF"))
        font = QtGui.QFont("Segoe UI", 14, QtGui.QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, "RP")
        painter.end()
        return QtGui.QIcon(pixmap)

    def _build_toolbar(self):
        toolbar = QtWidgets.QToolBar("Main")
        toolbar.setMovable(False)
        toolbar.setIconSize(QtCore.QSize(1, 1))
        self.addToolBar(toolbar)

        title = QtWidgets.QLabel(f"  🛡️  {APP_NAME}")
        title.setStyleSheet("font-size: 15px; font-weight: 800; color: #F2F2FA;")
        toolbar.addWidget(title)
        toolbar.addSeparator()

        self.btn_open = ActionButton("📂 Open PDF", "#7C5CFC", "#6A4BEA", "#5A3ED1")
        self.btn_open.clicked.connect(self.open_pdf)
        toolbar.addWidget(self.btn_open)

        self.btn_save = ActionButton("💾 Save Redacted PDF", "#22C55E", "#16A34A", "#15803D")
        self.btn_save.clicked.connect(self.save_redacted_pdf)
        toolbar.addWidget(self.btn_save)

        toolbar.addSeparator()

        nav_widget = QtWidgets.QWidget()
        nav_layout = QtWidgets.QHBoxLayout(nav_widget)
        nav_layout.setContentsMargins(4, 0, 4, 0)
        nav_layout.setSpacing(6)

        self.btn_prev = ActionButton("◀", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_prev.setFixedWidth(38)
        self.btn_prev.clicked.connect(self.prev_page)

        self.page_spin = QtWidgets.QSpinBox()
        self.page_spin.setMinimum(1)
        self.page_spin.setMaximum(1)
        self.page_spin.setFixedWidth(64)
        self.page_spin.valueChanged.connect(self._on_page_spin_changed)

        self.page_count_label = QtWidgets.QLabel("of 0")
        self.page_count_label.setStyleSheet("color: #B7B7C9; font-size: 12px;")

        self.btn_next = ActionButton("▶", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_next.setFixedWidth(38)
        self.btn_next.clicked.connect(self.next_page)

        nav_layout.addWidget(self.btn_prev)
        nav_layout.addWidget(self.page_spin)
        nav_layout.addWidget(self.page_count_label)
        nav_layout.addWidget(self.btn_next)
        toolbar.addWidget(nav_widget)

        toolbar.addSeparator()

        zoom_widget = QtWidgets.QWidget()
        zoom_layout = QtWidgets.QHBoxLayout(zoom_widget)
        zoom_layout.setContentsMargins(4, 0, 4, 0)
        zoom_layout.setSpacing(6)

        self.btn_zoom_out = ActionButton("−", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_zoom_out.setFixedWidth(32)
        self.btn_zoom_out.clicked.connect(self.zoom_out)

        self.zoom_label = QtWidgets.QLabel("100%")
        self.zoom_label.setFixedWidth(46)
        self.zoom_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.zoom_label.setStyleSheet("color: #E4E4EC; font-size: 12px;")

        self.btn_zoom_in = ActionButton("+", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_zoom_in.setFixedWidth(32)
        self.btn_zoom_in.clicked.connect(self.zoom_in)

        zoom_layout.addWidget(self.btn_zoom_out)
        zoom_layout.addWidget(self.zoom_label)
        zoom_layout.addWidget(self.btn_zoom_in)
        toolbar.addWidget(zoom_widget)

        spacer = QtWidgets.QWidget()
        spacer.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding,
                              QtWidgets.QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        self.redaction_badge = QtWidgets.QLabel("🔒 0 Pending")
        toolbar.addWidget(self.redaction_badge)
        toolbar.addWidget(QtWidgets.QLabel("   "))

    def _build_central_layout(self):
        splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)

        splitter.addWidget(self._build_left_sidebar())
        splitter.addWidget(self._build_center_viewer())
        splitter.addWidget(self._build_right_panel())
        splitter.setSizes([230, 760, 380])
        splitter.setCollapsible(0, False)
        splitter.setCollapsible(1, False)
        splitter.setCollapsible(2, False)

    # -- left sidebar: page thumbnails -----------------------------------
    def _build_left_sidebar(self):
        panel = QtWidgets.QWidget()
        panel.setObjectName("leftPanel")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(4)

        layout.addWidget(section_label("PAGES"))

        self.thumb_list = QtWidgets.QListWidget()
        self.thumb_list.setIconSize(QtCore.QSize(96, 128))
        self.thumb_list.currentRowChanged.connect(self._on_thumbnail_selected)
        layout.addWidget(self.thumb_list, 1)
        return panel

    # -- center: PDF page preview -----------------------------------------
    def _build_center_viewer(self):
        panel = QtWidgets.QWidget()
        panel.setObjectName("centerPanel")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)

        self.scroll_area = QtWidgets.QScrollArea()
        self.scroll_area.setWidgetResizable(False)
        self.scroll_area.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.scroll_area.setObjectName("viewerScroll")

        self.page_label = QtWidgets.QLabel()
        self.page_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.page_label.setText("Open a PDF to preview its pages here.")
        self.page_label.setStyleSheet("color: #6E6E7C; font-size: 14px;")
        self.scroll_area.setWidget(self.page_label)

        layout.addWidget(self.scroll_area)
        return panel

    # -- right panel: Find & Redact + Auto PII Detection -------------------
    def _build_right_panel(self):
        panel = QtWidgets.QWidget()
        panel.setObjectName("rightPanel")
        layout = QtWidgets.QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._build_find_redact_tab(), "🔍 Find & Redact")
        self.tabs.addTab(self._build_pii_tab(), "🛡️ Auto PII Detection")
        layout.addWidget(self.tabs, 1)

        layout.addWidget(self._build_action_bar())
        return panel

    def _build_find_redact_tab(self):
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 10, 6, 6)
        layout.setSpacing(8)

        search_row = QtWidgets.QHBoxLayout()
        self.search_input = QtWidgets.QLineEdit()
        self.search_input.setPlaceholderText("Search for a name, email, phone, address…")
        self.search_input.returnPressed.connect(self.do_search)
        self.btn_search = ActionButton("Search", "#7C5CFC", "#6A4BEA", "#5A3ED1")
        self.btn_search.setFixedWidth(80)
        self.btn_search.clicked.connect(self.do_search)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(self.btn_search)
        layout.addLayout(search_row)

        layout.addWidget(section_label("MATCHES"))

        self.search_results_list = QtWidgets.QListWidget()
        self.search_results_list.itemClicked.connect(self._on_search_item_clicked)
        layout.addWidget(self.search_results_list, 1)

        btn_row = QtWidgets.QHBoxLayout()
        self.btn_redact_all_matches = ActionButton("Redact All Matches", "#FF5C7A", "#F53F60", "#E0294B")
        self.btn_redact_all_matches.clicked.connect(self.redact_all_matches)
        self.btn_redact_selected_matches = ActionButton("Redact Selected", "#FF5C7A", "#F53F60", "#E0294B")
        self.btn_redact_selected_matches.clicked.connect(self.redact_selected_matches)
        btn_row.addWidget(self.btn_redact_all_matches)
        btn_row.addWidget(self.btn_redact_selected_matches)
        layout.addLayout(btn_row)

        return tab

    def _build_pii_tab(self):
        tab = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(tab)
        layout.setContentsMargins(6, 10, 6, 6)
        layout.setSpacing(8)

        layout.addWidget(section_label("SELECT DATA TYPES TO DETECT"))

        select_row = QtWidgets.QHBoxLayout()
        btn_all = ActionButton("Select All", "#2A2A3A", "#34344A", "#3E3E58")
        btn_all.clicked.connect(lambda: self._set_all_pii_checked(True))
        btn_none = ActionButton("Clear", "#2A2A3A", "#34344A", "#3E3E58")
        btn_none.clicked.connect(lambda: self._set_all_pii_checked(False))
        select_row.addWidget(btn_all)
        select_row.addWidget(btn_none)
        select_row.addStretch(1)
        layout.addLayout(select_row)

        self.hide_all_checkbox = QtWidgets.QCheckBox("🙈 Hide All Selected Details At Once")
        self.hide_all_checkbox.setStyleSheet("""
            QCheckBox { color: #DADAE6; font-size: 12px; font-weight: 700; spacing: 8px; padding: 2px 0; }
            QCheckBox::indicator {
                width: 15px; height: 15px; border-radius: 4px;
                border: 1.5px solid #8A8AA0;
                background-color: transparent;
            }
            QCheckBox::indicator:checked { background-color: #8A8AA0; border: 1.5px solid #8A8AA0; }
            QCheckBox::indicator:hover { border: 1.5px solid #ACACC0; }
        """)
        self.hide_all_checkbox.setToolTip(
            "Selects every data type, detects it across the document, and "
            "immediately marks every finding for redaction. Uncheck to clear "
            "those pending redactions."
        )
        self.hide_all_checkbox.toggled.connect(self._on_hide_all_toggled)
        layout.addWidget(self.hide_all_checkbox)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        self.pii_checkboxes = {}
        keys = [k for k in CATEGORY_LABELS if k != "SEARCH"]
        for i, key in enumerate(keys):
            cb = QtWidgets.QCheckBox(CATEGORY_LABELS[key])
            color = CATEGORY_COLORS[key]
            cb.setStyleSheet(f"""
                QCheckBox {{ color: #DADAE6; font-size: 12px; spacing: 8px; }}
                QCheckBox::indicator {{
                    width: 14px; height: 14px; border-radius: 4px;
                    border: 1.5px solid {color};
                }}
                QCheckBox::indicator:checked {{ background-color: {color}; }}
            """)
            self.pii_checkboxes[key] = cb
            grid.addWidget(cb, i // 2, i % 2)
        layout.addLayout(grid)

        self.nlp_status_label = QtWidgets.QLabel(self.detector.status_message())
        self.nlp_status_label.setWordWrap(True)
        color = "#68D391" if self.detector.nlp_status == "ready" else "#F6AD55"
        self.nlp_status_label.setStyleSheet(f"color: {color}; font-size: 11px; padding: 4px 2px;")
        layout.addWidget(self.nlp_status_label)

        self.btn_auto_detect = ActionButton("🛡️ Auto Detect PII", "#22D3B4", "#1CB89C", "#159E85",
                                             text_color="#0B1F1B")
        self.btn_auto_detect.clicked.connect(self.auto_detect_pii)
        layout.addWidget(self.btn_auto_detect)

        layout.addWidget(section_label("DETECTED ITEMS"))
        self.pii_results_list = QtWidgets.QListWidget()
        self.pii_results_list.itemClicked.connect(self._on_pii_item_clicked)
        layout.addWidget(self.pii_results_list, 1)

        self.btn_apply_selected = ActionButton("Apply Selected Detections", "#FF5C7A", "#F53F60", "#E0294B")
        self.btn_apply_selected.clicked.connect(self.apply_selected_detections)
        layout.addWidget(self.btn_apply_selected)

        return tab

    def _build_action_bar(self):
        box = QtWidgets.QWidget()
        box.setObjectName("actionBar")
        layout = QtWidgets.QVBoxLayout(box)
        layout.setContentsMargins(2, 8, 2, 2)
        layout.setSpacing(6)

        row1 = QtWidgets.QHBoxLayout()
        self.btn_clear_redactions = ActionButton("Clear Redactions", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_clear_redactions.clicked.connect(self.clear_redactions)
        self.btn_undo = ActionButton("↩ Undo", "#FFB454", "#F5A623", "#E0941A", text_color="#1A1A1A")
        self.btn_undo.clicked.connect(self.undo_last)
        row1.addWidget(self.btn_clear_redactions)
        row1.addWidget(self.btn_undo)

        row2 = QtWidgets.QHBoxLayout()
        self.btn_clear_all = ActionButton("🗑 Clear All", "#2A2A3A", "#34344A", "#3E3E58")
        self.btn_clear_all.clicked.connect(self.clear_all)
        row2.addWidget(self.btn_clear_all)

        layout.addLayout(row1)
        layout.addLayout(row2)
        return box

    # -- helpers -----------------------------------------------------------
    def _next_match_id(self):
        self._match_counter += 1
        return self._match_counter

    def _render_scale(self):
        return self.BASE_RENDER_SCALE * (self.zoom_percent / 100.0)

    def _sync_ui_enabled_state(self):
        has_doc = self.engine.is_open
        for w in (self.btn_save, self.btn_prev, self.btn_next, self.page_spin,
                  self.btn_zoom_in, self.btn_zoom_out, self.btn_search,
                  self.search_input, self.btn_auto_detect, self.thumb_list):
            w.setEnabled(has_doc)
        has_matches = has_doc and bool(self.search_matches)
        self.btn_redact_all_matches.setEnabled(has_matches)
        self.btn_redact_selected_matches.setEnabled(has_matches)
        has_pii = has_doc and bool(self.pii_matches)
        self.btn_apply_selected.setEnabled(has_pii)

    def _update_redaction_badge(self):
        count = self.engine.pending_count if self.engine.is_open else 0
        label = "1 Pending" if count == 1 else f"{count} Pending"
        self.redaction_badge.setText(f"🔒 {label}")
        if count > 0:
            self.redaction_badge.setStyleSheet("""
                background-color: #FF5C7A; color: white; font-weight: 700;
                border-radius: 12px; padding: 6px 14px; font-size: 12px;
            """)
        else:
            self.redaction_badge.setStyleSheet("""
                background-color: #2A2A3A; color: #B7B7C9; font-weight: 600;
                border-radius: 12px; padding: 6px 14px; font-size: 12px;
            """)

    def _set_all_pii_checked(self, checked):
        for cb in self.pii_checkboxes.values():
            cb.setChecked(checked)

    def _on_hide_all_toggled(self, checked):
        """Master toggle: checked = detect every data type and redact every
        finding immediately; unchecked = clear those pending redactions."""
        if not self.engine.is_open:
            if checked:
                QtWidgets.QMessageBox.information(self, "No PDF Open", "Please open a PDF first.")
                self.hide_all_checkbox.blockSignals(True)
                self.hide_all_checkbox.setChecked(False)
                self.hide_all_checkbox.blockSignals(False)
            return

        if checked:
            self._set_all_pii_checked(True)
            self.auto_detect_pii()
            if self.pii_matches:
                for i in range(self.pii_results_list.count()):
                    item = self.pii_results_list.item(i)
                    if item.flags() & QtCore.Qt.ItemFlag.ItemIsUserCheckable:
                        item.setCheckState(QtCore.Qt.CheckState.Checked)
                self._stage_redactions(self.pii_matches)
                self.statusBar().showMessage(
                    f"Hid {len(self.pii_matches)} detected item(s) across all selected data types.", 5000)
            else:
                self.statusBar().showMessage("No sensitive details were found to hide.", 4000)
        else:
            self.clear_redactions()

    # -- opening files -------------------------------------------------------
    def open_pdf(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open PDF", "", "PDF Files (*.pdf)"
        )
        if not path:
            return

        try:
            count = self.engine.open(path)
        except PermissionError:
            pwd, ok = QtWidgets.QInputDialog.getText(
                self, "Password Required",
                "This PDF is encrypted. Enter its password:",
                QtWidgets.QLineEdit.EchoMode.Password,
            )
            if not ok:
                return
            try:
                count = self.engine.open(path, password=pwd)
            except PermissionError:
                QtWidgets.QMessageBox.critical(self, "Incorrect Password",
                                                "The password you entered is incorrect.")
                return
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Cannot Open PDF", str(exc))
                return
        except Exception as exc:
            QtWidgets.QMessageBox.critical(
                self, "Cannot Open PDF",
                f"This file could not be opened as a valid PDF.\n\n{exc}",
            )
            return

        self.current_page = 0
        self.zoom_percent = 100
        self.zoom_label.setText("100%")

        self.page_spin.blockSignals(True)
        self.page_spin.setMaximum(count)
        self.page_spin.setValue(1)
        self.page_spin.blockSignals(False)
        self.page_count_label.setText(f"of {count}")

        self._reset_session_lists()
        self._build_thumbnails()
        self._render_current_page()
        self._sync_ui_enabled_state()
        self._update_redaction_badge()

        self.setWindowTitle(f"{APP_NAME} — {os.path.basename(path)}")
        self.statusBar().showMessage(f"Opened {os.path.basename(path)} ({count} pages)", 5000)

    def _reset_session_lists(self):
        self.search_matches = []
        self.pii_matches = []
        self.search_results_list.clear()
        self.pii_results_list.clear()
        self.search_input.clear()

    def _build_thumbnails(self):
        self.thumb_list.blockSignals(True)
        self.thumb_list.clear()
        count = self.engine.page_count
        use_preview = count <= self.MAX_THUMBNAILS_WITH_PREVIEW

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            for i in range(count):
                item = QtWidgets.QListWidgetItem(f"  Page {i + 1}")
                if use_preview:
                    try:
                        item.setIcon(QtGui.QIcon(self.engine.render_page(i, self.THUMB_SCALE)))
                    except Exception:
                        pass
                self.thumb_list.addItem(item)
                if i % 15 == 0:
                    QtWidgets.QApplication.processEvents()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        if count > 0:
            self.thumb_list.setCurrentRow(0)
        self.thumb_list.blockSignals(False)

    # -- navigation & zoom -----------------------------------------------
    def _render_current_page(self):
        if not self.engine.is_open:
            return
        try:
            pixmap = self.engine.render_page(self.current_page, self._render_scale())
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Render Error", str(exc))
            return
        self.page_label.setPixmap(pixmap)
        self.page_label.resize(pixmap.size())

    def _on_thumbnail_selected(self, row):
        if row < 0 or not self.engine.is_open:
            return
        self.goto_page(row)

    def goto_page(self, page_index):
        if not self.engine.is_open:
            return
        page_index = max(0, min(self.engine.page_count - 1, page_index))
        self.current_page = page_index
        self.page_spin.blockSignals(True)
        self.page_spin.setValue(page_index + 1)
        self.page_spin.blockSignals(False)
        self.thumb_list.blockSignals(True)
        self.thumb_list.setCurrentRow(page_index)
        self.thumb_list.blockSignals(False)
        self._render_current_page()

    def _on_page_spin_changed(self, value):
        self.goto_page(value - 1)

    def prev_page(self):
        self.goto_page(self.current_page - 1)

    def next_page(self):
        self.goto_page(self.current_page + 1)

    def zoom_in(self):
        self.zoom_percent = min(400, self.zoom_percent + 10)
        self.zoom_label.setText(f"{self.zoom_percent}%")
        self._render_current_page()

    def zoom_out(self):
        self.zoom_percent = max(25, self.zoom_percent - 10)
        self.zoom_label.setText(f"{self.zoom_percent}%")
        self._render_current_page()

    # -- find & redact -----------------------------------------------------
    def do_search(self):
        if not self.engine.is_open:
            QtWidgets.QMessageBox.information(self, "No PDF Open", "Please open a PDF first.")
            return
        query = self.search_input.text().strip()
        if not query:
            QtWidgets.QMessageBox.information(self, "Empty Search", "Type some text to search for.")
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            matches = self.engine.search_text(query)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self.search_results_list.clear()
        self.search_matches = matches

        if not matches:
            placeholder = QtWidgets.QListWidgetItem(f'No matches found for "{query}".')
            placeholder.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            self.search_results_list.addItem(placeholder)
            self.statusBar().showMessage(f"No matches found for '{query}'", 4000)
        else:
            for m in matches:
                m.match_id = self._next_match_id()
                label = f"Page {m.page + 1}  —  \"{m.text}\""
                self.search_results_list.addItem(
                    make_checkable_item(label, m, CATEGORY_COLORS["SEARCH"]))
            self.statusBar().showMessage(f"Found {len(matches)} match(es) for '{query}'", 4000)

        self._sync_ui_enabled_state()

    def _on_search_item_clicked(self, item):
        match = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if match is not None:
            self.goto_page(match.page)

    def redact_all_matches(self):
        self._stage_redactions(self.search_matches)

    def redact_selected_matches(self):
        selected = self._checked_matches(self.search_results_list)
        if not selected:
            QtWidgets.QMessageBox.information(self, "Nothing Selected",
                                               "Check one or more matches first.")
            return
        self._stage_redactions(selected)

    # -- auto PII detection --------------------------------------------------
    def auto_detect_pii(self):
        if not self.engine.is_open:
            QtWidgets.QMessageBox.information(self, "No PDF Open", "Please open a PDF first.")
            return
        categories = [k for k, cb in self.pii_checkboxes.items() if cb.isChecked()]
        if not categories:
            QtWidgets.QMessageBox.information(self, "No Data Types Selected",
                                               "Select at least one sensitive data type to detect.")
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            matches = self.engine.detect_pii(self.detector, categories)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()

        self.pii_results_list.clear()
        self.pii_matches = matches

        if not matches:
            placeholder = QtWidgets.QListWidgetItem("No PII matches found for the selected data types.")
            placeholder.setFlags(QtCore.Qt.ItemFlag.NoItemFlags)
            self.pii_results_list.addItem(placeholder)
            self.statusBar().showMessage("No PII matches found.", 4000)
        else:
            for m in matches:
                m.match_id = self._next_match_id()
                label = f"[{CATEGORY_LABELS[m.category]}]  Page {m.page + 1}  —  \"{m.text}\""
                self.pii_results_list.addItem(
                    make_checkable_item(label, m, CATEGORY_COLORS[m.category]))
            self.statusBar().showMessage(f"Detected {len(matches)} potential PII item(s).", 5000)

        self._sync_ui_enabled_state()

    def _on_pii_item_clicked(self, item):
        match = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if match is not None:
            self.goto_page(match.page)

    def apply_selected_detections(self):
        selected = self._checked_matches(self.pii_results_list)
        if not selected:
            QtWidgets.QMessageBox.information(self, "Nothing Selected",
                                               "Check one or more detected items first.")
            return
        self._stage_redactions(selected)

    # -- shared redaction staging / undo / clear ----------------------------
    @staticmethod
    def _checked_matches(list_widget):
        result = []
        for i in range(list_widget.count()):
            item = list_widget.item(i)
            if item.checkState() == QtCore.Qt.CheckState.Checked:
                match = item.data(QtCore.Qt.ItemDataRole.UserRole)
                if match is not None:
                    result.append(match)
        return result

    def _stage_redactions(self, matches):
        if not matches:
            return
        for m in matches:
            self.engine.mark_redaction(m.page, m.rect)
        self._render_current_page()
        self._update_redaction_badge()
        count = len(matches)
        self.statusBar().showMessage(
            f"Marked {count} item(s) for redaction. Click 'Save Redacted PDF' to make it permanent.",
            5000,
        )

    def clear_redactions(self):
        if not self.engine.is_open or self.engine.pending_count == 0:
            self.statusBar().showMessage("There are no pending redactions to clear.", 3000)
            return
        self.engine.clear_pending()
        self._render_current_page()
        self._update_redaction_badge()
        self.statusBar().showMessage("Cleared all pending redaction marks.", 3000)

    def undo_last(self):
        if not self.engine.is_open or not self.engine.undo_last():
            self.statusBar().showMessage("Nothing to undo.", 3000)
            return
        self._render_current_page()
        self._update_redaction_badge()
        self.statusBar().showMessage("Undid the last redaction mark.", 3000)

    def clear_all(self):
        if not self.engine.is_open:
            return
        reply = QtWidgets.QMessageBox.question(
            self, "Clear All",
            "This clears all pending redaction marks and search/detection "
            "results (nothing has been saved yet). Continue?",
            QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
        )
        if reply != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.engine.clear_pending()
        self._reset_session_lists()
        self._render_current_page()
        self._update_redaction_badge()
        self._sync_ui_enabled_state()
        self.statusBar().showMessage("Cleared all redaction marks and results.", 4000)

    # -- saving --------------------------------------------------------------
    def save_redacted_pdf(self):
        if not self.engine.is_open:
            QtWidgets.QMessageBox.information(self, "No PDF Open", "Please open a PDF first.")
            return
        if self.engine.pending_count == 0:
            QtWidgets.QMessageBox.information(
                self, "Nothing To Save",
                "Mark some text for redaction first (via Find & Redact or "
                "Auto PII Detection), then save.",
            )
            return

        default_name = os.path.splitext(os.path.basename(self.engine.path))[0] + "_redacted.pdf"
        out_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Redacted PDF", default_name, "PDF Files (*.pdf)"
        )
        if not out_path:
            return

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            applied = self.engine.save_redacted(out_path)
        except Exception as exc:
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.critical(self, "Save Failed", str(exc))
            return
        QtWidgets.QApplication.restoreOverrideCursor()

        self._reset_session_lists()
        self._render_current_page()
        self._update_redaction_badge()
        self._sync_ui_enabled_state()

        QtWidgets.QMessageBox.information(
            self, "Redacted PDF Saved",
            f"{applied} redaction(s) permanently applied.\n\nSaved to:\n{out_path}\n\n"
            "The redacted text and images have been removed from the file "
            "and cannot be recovered from it.",
        )
        self.statusBar().showMessage(f"Saved redacted PDF to {out_path}", 6000)

    # -- shutdown --------------------------------------------------------------
    def closeEvent(self, event):
        if self.engine.is_open and self.engine.pending_count > 0:
            reply = QtWidgets.QMessageBox.question(
                self, "Unsaved Redactions",
                f"You have {self.engine.pending_count} pending redaction mark(s) "
                "that have not been saved. Close anyway?",
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No,
            )
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.engine.close()
        event.accept()


# ---------------------------------------------------------------------------
# Dark, vibrant SaaS-dashboard-style theme
# ---------------------------------------------------------------------------
DARK_STYLESHEET = """
QMainWindow, QWidget { background-color: #12121A; color: #E4E4EC; font-family: 'Segoe UI', Arial, sans-serif; }
QToolBar { background-color: #171722; border-bottom: 1px solid #262636; padding: 6px; spacing: 6px; }
QStatusBar { background-color: #171722; color: #9494A8; border-top: 1px solid #262636; }

#leftPanel { background-color: #14141F; border-right: 1px solid #23233333; }
#centerPanel { background-color: #0E0E15; }
#rightPanel { background-color: #14141F; border-left: 1px solid #23233333; }
#viewerScroll { background-color: #0E0E15; border: none; }
#actionBar { background-color: #191926; border: 1px solid #262636; border-radius: 10px; padding: 6px; }

QListWidget {
    background-color: #191926; border: 1px solid #262636; border-radius: 8px;
    padding: 4px; font-size: 12px; outline: none;
}
QListWidget::item { padding: 7px 6px; border-radius: 6px; }
QListWidget::item:selected { background-color: #2A2A45; color: #FFFFFF; }
QListWidget::item:hover { background-color: #22223A; }

QTabWidget::pane { border: 1px solid #262636; border-radius: 8px; top: -1px; background-color: #14141F; }
QTabBar::tab {
    background-color: #191926; color: #9494A8; padding: 9px 16px;
    font-weight: 600; font-size: 12px; border-top-left-radius: 8px; border-top-right-radius: 8px;
    margin-right: 3px;
}
QTabBar::tab:selected { background-color: #14141F; color: #7C5CFC; }
QTabBar::tab:hover { background-color: #22223A; }

QLineEdit, QSpinBox {
    background-color: #191926; border: 1.5px solid #2E2E42; border-radius: 7px;
    padding: 7px; color: #F0F0F6; font-size: 12px;
}
QLineEdit:focus, QSpinBox:focus { border: 1.5px solid #7C5CFC; }

QScrollBar:vertical { background: #14141F; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: #34344A; border-radius: 6px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #46466A; }
QScrollBar:horizontal { background: #14141F; height: 12px; }
QScrollBar::handle:horizontal { background: #34344A; border-radius: 6px; min-width: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }

QCheckBox { color: #DADAE6; }
QMessageBox { background-color: #191926; }
QLabel { color: #E4E4EC; }
"""


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(DARK_STYLESHEET)

    window = RedactProfessional()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
