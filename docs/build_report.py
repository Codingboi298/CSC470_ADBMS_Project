"""Builds CRLP_Group9_Final_Report.pdf from CRLP_Group9_Final_Report.md.

Needs Chrome, Edge or Chromium, and: pip install -r docs/requirements.txt
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown
import pymupdf

SOURCE = Path(__file__).resolve().parent / "CRLP_Group9_Final_Report.md"
PDF = SOURCE.parents[1] / "CRLP_Group9_Final_Report.pdf"
MAX_PAGES = 18
BROWSERS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser", "microsoft-edge",
]
STYLE = """
@page { size: A4; margin: 13mm 14mm 14mm; @bottom-left { content: "CRLP, Group 9, CSC 470"; font: 7.5pt "Segoe UI", Arial, sans-serif; color: #5a6875; }
        @bottom-right { content: counter(page) " / " counter(pages); font: 7.5pt "Segoe UI", Arial, sans-serif; color: #5a6875; } }
body { font: 9.4pt/1.38 "Segoe UI", Arial, sans-serif; color: #1b2733; margin: 0; }
h1 { font-size: 14pt; line-height: 1.2; margin: 13pt 0 5pt; padding-bottom: 2pt; border-bottom: 1.5pt solid #1f5fa8; color: #173f70; break-after: avoid; }
h1:first-child { font-size: 18pt; margin-top: 0; border: 0; }
h3 { font-size: 9.6pt; margin: 7pt 0 2pt; break-after: avoid; }
h2 { font-size: 11.4pt; margin: 9pt 0 3pt; color: #1f5fa8; break-after: avoid; }
p, ul, ol { margin: 3.5pt 0; } ul, ol { padding-left: 15pt; } li { margin: 1.5pt 0; }
table { width: 100%; border-collapse: collapse; margin: 4pt 0 6pt; font-size: 8.5pt; line-height: 1.3; break-inside: avoid; } td:first-child code { white-space: nowrap; }
th { background: #edf2f7; text-align: left; border-bottom: 1pt solid #1f5fa8; } th, td { padding: 2.2pt 4.5pt; vertical-align: top; } td { border-bottom: .5pt solid #d5dbe1; }
tr { break-inside: avoid; } thead { display: table-header-group; }
code { font: 92% Consolas, monospace; overflow-wrap: anywhere; } blockquote { margin: 4pt 0; padding: 2pt 8pt; border-left: 2pt solid #b3322b; font: 7.8pt Consolas, monospace; }
figure { margin: 6pt 0; break-inside: avoid; } figure img { display: block; width: 100%; } img[src$="architecture.svg"] { width: 78%; margin: auto; } img[src$="er_diagram.svg"] { width: 88%; margin: auto; } figcaption { font-size: 8pt; color: #5a6875; margin-top: 2pt; }
figure.two { display: grid; grid-template-columns: 3.85fr 1fr; gap: 8pt; align-items: start; } figure.two figcaption { grid-column: 1 / -1; margin: 0; }
a { color: #1f5fa8; }
"""


def browser() -> str:
    for name in BROWSERS:
        if found := shutil.which(name):
            return found
    sys.exit("Chrome, Edge or Chromium was not found.")


def main() -> None:
    body = markdown.markdown(SOURCE.read_text(encoding="utf-8"), extensions=["tables", "sane_lists"])
    body = re.sub(r'<p><img alt="([^"]*)" src="([^"]*)" ?/></p>', r'<figure><img src="\2" alt=""><figcaption>\1</figcaption></figure>', body)
    body = re.sub(r"(\d) (ms|s|MB|GB|min|km|µs|pages|minutes|seconds)\b", "\\1\u00a0\\2", body)  # keep numbers with their units
    with tempfile.TemporaryDirectory() as folder:
        page = Path(folder) / "report.html"
        page.write_text(f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><base href="{SOURCE.parent.as_uri()}/"><title>CRLP final report, Group 9</title><style>{STYLE}</style><body>{body}</body></html>', encoding="utf-8")
        made = Path(folder) / "report.pdf"
        subprocess.run([browser(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={folder}/profile", f"--print-to-pdf={made}", page.as_uri()],
                       check=True, capture_output=True, timeout=120)
        shutil.copy(made, PDF)
    with pymupdf.open(PDF) as document:
        pages = document.page_count
    print(f"{PDF.name}: {pages} pages")
    if pages > MAX_PAGES:
        sys.exit(f"The limit is {MAX_PAGES} pages.")


if __name__ == "__main__":
    main()
