"""Extract a small allow-list of form facts from complaint-owned attachments."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, Iterable, Tuple

MAX_FILES = int(os.environ.get("CW_ATTACHMENT_FACT_MAX_FILES", "8"))
MAX_FILE_BYTES = int(os.environ.get("CW_ATTACHMENT_FACT_MAX_BYTES", str(8 * 1024 * 1024)))
MAX_TEXT_CHARS = int(os.environ.get("CW_ATTACHMENT_FACT_MAX_TEXT", "80000"))
TEXT_SUFFIXES = {".txt", ".md", ".csv", ".log"}

# Only facts with clear form uses are extracted. Passport, driver's-licence,
# payment-card, signature, and credential data are deliberately not extracted.
_PATTERNS = (
    ("complaint.reference", "rental_agreement",
     re.compile(r"\b(?:rental\s+agreement(?:\s+number)?|rental\s+agreement\s+no\.?|RA)\s*[:#№]?\s*([A-Z0-9][A-Z0-9-]{5,24})\b", re.I)),
    ("complaint.reference", "invoice",
     re.compile(r"\b(?:invoice|order|booking|reservation)\s*(?:number|no\.?|#)?\s*[:#№]?\s*([A-Z0-9][A-Z0-9-]{5,24})\b", re.I)),
    ("complaint.profile_number", "profile_number",
     re.compile(r"\bprofile\s*(?:number|no\.?|#)\s*[:#№]?\s*([A-Z0-9][A-Z0-9-]{4,24})\b", re.I)),
    ("complaint.vehicle_registration", "vehicle_registration",
     re.compile(r"\b(?:vehicle\s+registration|registration)\s*[:#№]?\s*([A-Z0-9][A-Z0-9 -]{3,15})\b", re.I)),
)


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _attachment_paths(raw: dict, upload_root=None) -> Iterable[Path]:
    root = Path(upload_root or os.environ.get("CW_UPLOAD_DIR", "cw_uploads")).resolve()
    for item in list(raw.get("docs") or [])[:MAX_FILES]:
        if not isinstance(item, str) or not item.strip():
            continue
        path = Path(item)
        if not path.is_absolute():
            path = Path.cwd() / path
        try:
            path = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if not _inside(path, root) or not path.is_file():
            continue
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        if path.suffix.lower() in TEXT_SUFFIXES | {".pdf"}:
            yield path


def _read_text(path: Path) -> str:
    if path.suffix.lower() in TEXT_SUFFIXES:
        return path.read_text(encoding="utf-8", errors="replace")[:MAX_TEXT_CHARS]
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                return ""
            chunks = []
            remaining = MAX_TEXT_CHARS
            for page in reader.pages[:40]:
                if remaining <= 0:
                    break
                text = (page.extract_text() or "")[:remaining]
                chunks.append(text)
                remaining -= len(text)
            return "\n".join(chunks)
        except Exception:
            return ""
    return ""


def extract_attachment_facts(raw: dict, upload_root=None) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return allow-listed values and their attachment filenames."""
    facts: Dict[str, str] = {}
    sources: Dict[str, str] = {}
    remaining = MAX_TEXT_CHARS
    for path in _attachment_paths(raw, upload_root):
        if remaining <= 0:
            break
        text = _read_text(path)[:remaining]
        remaining -= len(text)
        for key, _kind, pattern in _PATTERNS:
            if key in facts:
                continue
            match = pattern.search(text)
            if not match:
                continue
            value = re.sub(r"\s+", " ", match.group(1)).strip(" .,:;")
            if value:
                facts[key] = value
                sources[key] = path.name
    return facts, sources


def enrich_values_from_attachments(raw: dict, values: Dict[str, str], upload_root=None) -> Dict[str, str]:
    """Fill missing structured values; explicit complaint data always wins."""
    enriched = dict(values)
    facts, _sources = extract_attachment_facts(raw, upload_root)
    for key, value in facts.items():
        if not enriched.get(key):
            enriched[key] = value
    return enriched

