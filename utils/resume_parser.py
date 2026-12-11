"""
Resume processing module.
Handles PDF/DOCX text extraction and keyword-based skill detection.

This module is intentionally modular: `extract_text()` and `detect_skills()`
are separated so a smarter NLP/embedding-based matcher can be swapped in
later without touching the rest of the application.
"""
import re
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.opc.exceptions import PackageNotFoundError
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

# Known programming languages / skills the parser looks for in resume text.
KNOWN_SKILLS = [
    "Python", "JavaScript", "Java", "SQL", "C++", "C", "HTML", "CSS",
    "HTML/CSS", "TypeScript", "React", "Flask", "Django", "Node.js",
    "MySQL", "MongoDB", "Git",
]


def extract_text(stream, filename):
    """Read a text-based PDF or DOCX without saving the original file."""
    try:
        if Path(filename).suffix.lower() == ".pdf":
            header = stream.read(5)
            stream.seek(0)
            if header != b"%PDF-":
                raise ValueError("This resume could not be read. Upload a valid PDF.")
            reader = PdfReader(stream)
            if reader.is_encrypted or len(reader.pages) > 30:
                raise ValueError("Choose an unlocked PDF with at most 30 pages.")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        else:
            with ZipFile(stream) as archive:
                if sum(entry.file_size for entry in archive.infolist()) > 20 * 1024 * 1024:
                    raise ValueError("This DOCX expands beyond the supported size.")
            stream.seek(0)
            document = Document(stream)
            paragraphs = [paragraph.text for paragraph in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    paragraphs.extend(cell.text for cell in row.cells)
            text = "\n".join(paragraphs)
    except (PdfReadError, PackageNotFoundError, BadZipFile, XMLSyntaxError, KeyError, OSError) as error:
        raise ValueError("This resume could not be read. Upload a valid PDF or DOCX.") from error
    if not text.strip():
        raise ValueError("No readable text was found. Upload a text-based PDF or DOCX.")
    return text


def detect_skills(text):
    """
    Keyword/similarity-based skill detection from resume text.
    Returns a list of matched skill names (from KNOWN_SKILLS) found in the text.

    This is a simple case-insensitive keyword scan today; the function
    boundary is kept clean so it can later be replaced with an NLP/embedding
    based similarity matcher without changing any caller.
    """
    if not text:
        return []
    normalized = text.lower()
    found = []
    for skill in KNOWN_SKILLS:
        # handle "HTML/CSS" style compound skill names
        parts = re.split(r"[\/]", skill)
        for part in parts:
            suffix = r"(?![\w+#])" if part in {"C", "C++"} else r"(?!\w)"
            if re.search(r"(?<!\w)" + re.escape(part.lower()) + suffix, normalized):
                found.append(skill)
                break
    return found
