"""🎉 Yenilikler penceresi: güncellemeden sonra bir kez açılır; ⚙ menüsünden de açılabilir."""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QTextBrowser, QVBoxLayout, QWidget

from .. import __version__, whatsnew
from .. import strings as T
from ..i18n import get_language

RELEASES_URL = "https://github.com/Denizstyy/custom-launcher/releases"


def releases_html(releases: list, lang: str) -> str:
    parts = []
    for rel in releases:
        parts.append(f"<h3>v{escape(rel.version)} — {escape(whatsnew.text(rel.title, lang))}"
                     f" <span style='color:#8b8fa3;font-weight:normal'>· {escape(rel.date)}</span></h3><ul>")
        parts.extend(f"<li>{escape(whatsnew.text(it, lang))}</li>" for it in rel.items)
        parts.append("</ul>")
    return "".join(parts)


class WhatsNewDialog(QDialog):
    def __init__(self, parent: QWidget, releases: list):
        super().__init__(parent)
        self.setWindowTitle(T.WN_TITLE.format(v=__version__))
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        head = QLabel(T.WN_HEAD.format(v=__version__))
        head.setObjectName("WizardTitle")
        lay.addWidget(head)
        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        lang = get_language()
        body.setHtml(releases_html(releases, lang)
                     + f"<p><a href='{RELEASES_URL}'>{escape(T.WN_ALL)}</a></p>")
        lay.addWidget(body, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self.accept)
        lay.addWidget(buttons)
