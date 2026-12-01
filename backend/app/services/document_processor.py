from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import hashlib
import io
import re
from typing import Optional
import zipfile

from docx import Document as DocxDocument
from pypdf import PdfReader

from app.core.config import Settings, get_settings
from app.core.exceptions import OCRRequiredError, ValidationError


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}
ALLOWED_MIME_TYPES = {
    ".pdf": {"application/pdf", "application/x-pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    },
    ".txt": {"text/plain", "text/markdown", "application/octet-stream"},
}

HEADING_PATTERNS = [
    re.compile(r"^(ARTICLE|SECTION|CLAUSE|SCHEDULE|ANNEXURE|ANNEX|EXHIBIT|APPENDIX)\s+[IVXLC0-9A-Z]+[\.:\-\s]*(.*)$", re.IGNORECASE),
    re.compile(r"^(\d+(?:\.\d+){0,3})[\.\)]\s+([A-Z][^\n]{2,90})$"),
    re.compile(r"^([A-Z][A-Z\s,&/\-]{3,70})$"),
]

CROSS_REF_PATTERN = re.compile(
    r"\b(?:Section|Clause|Article|Paragraph|Schedule|Annexure|Exhibit|Appendix)\s+[A-Za-z0-9\.\-]+",
    re.IGNORECASE,
)


class OCRProvider(ABC):
    """Optional future remote OCR adapter interface (not active in free prototype)."""

    @abstractmethod
    def extract_text(self, file_bytes: bytes, mime_type: str) -> str:
        pass


@dataclass
class ExtractedPage:
    page_number: int
    text: str
    char_start: int
    char_end: int


@dataclass
class ExtractedSection:
    temp_id: str
    section_number: Optional[str]
    heading: str
    level: int
    page_start: Optional[int]
    page_end: Optional[int]
    char_start: int
    char_end: int
    paragraph_ref: Optional[str]
    text: str


@dataclass
class DocumentChunkData:
    chunk_index: int
    chunk_type: str  # parent, child, table, definition, annexure
    parent_temp_index: Optional[int]
    heading: Optional[str]
    section_number: Optional[str]
    page_start: Optional[int]
    page_end: Optional[int]
    paragraph_ref: Optional[str]
    char_start: int
    char_end: int
    token_estimate: int
    content: str
    cross_references: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


@dataclass
class ProcessedDocument:
    filename: str
    file_extension: str
    mime_type: str
    file_size_bytes: int
    sha256_checksum: str
    title_guess: str
    page_count: Optional[int]
    has_verified_pagination: bool
    normalized_text: str
    char_count: int
    word_count: int
    extraction_quality: str  # good, partial, ocr_required
    quality_notes: Optional[str]
    pages: list[ExtractedPage]
    sections: list[ExtractedSection]
    chunks: list[DocumentChunkData]


def estimate_tokens(text: str) -> int:
    # Conservative whitespace/character heuristic (~4 chars per token)
    return max(1, (len(text) + 3) // 4)


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def validate_upload_file(
    filename: str,
    content: bytes,
    declared_mime: Optional[str],
    settings: Optional[Settings] = None,
) -> tuple[str, str]:
    cfg = settings or get_settings()
    if not filename or "." not in filename:
        raise ValidationError("Uploaded file must include a valid file extension (.pdf, .docx, .txt).")

    ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(f"Unsupported file extension '{ext}'. Allowed formats: PDF, DOCX, TXT.")

    if not content:
        raise ValidationError("Uploaded file is empty.")

    if len(content) > cfg.max_upload_bytes:
        raise ValidationError(
            f"File exceeds maximum allowed size of {cfg.max_upload_mb} MB."
        )

    mime = (declared_mime or "").split(";")[0].strip().lower()
    if mime and mime not in ALLOWED_MIME_TYPES[ext]:
        raise ValidationError(f"MIME type '{mime}' does not match extension '{ext}'.")

    # Signature / magic-byte checks
    if ext == ".pdf":
        if not content[:1024].lstrip().startswith(b"%PDF-"):
            raise ValidationError("Invalid PDF signature. File is malformed or disguised.")
        canonical_mime = "application/pdf"
    elif ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise ValidationError("Invalid DOCX archive signature.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    raise ValidationError("Invalid DOCX structure: missing word/document.xml.")
        except zipfile.BadZipFile as exc:
            raise ValidationError("Corrupted DOCX file.") from exc
        canonical_mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        if b"\x00" in content[:4096]:
            raise ValidationError("Binary null bytes detected in TXT upload.")
        canonical_mime = "text/plain"

    return ext, canonical_mime


def _normalize_whitespace(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _extract_pdf(content: bytes, max_pages: int) -> tuple[list[ExtractedPage], str, int, str, Optional[str]]:
    try:
        reader = PdfReader(io.BytesIO(content))
    except Exception as exc:
        raise ValidationError(f"Failed to parse PDF document: {exc}") from exc

    if reader.is_encrypted:
        raise ValidationError("Password-protected or encrypted PDFs are not supported. Please upload an unlocked PDF.")

    page_count = len(reader.pages)
    if page_count == 0:
        raise ValidationError("PDF document contains 0 pages.")
    if page_count > max_pages:
        raise ValidationError(f"PDF has {page_count} pages, exceeding the limit of {max_pages} pages.")

    pages: list[ExtractedPage] = []
    cursor = 0
    all_parts: list[str] = []
    empty_pages = 0

    for idx, page in enumerate(reader.pages, start=1):
        raw_page_text = page.extract_text() or ""
        clean_page = _normalize_whitespace(raw_page_text)
        if len(clean_page) < 20:
            empty_pages += 1
        if all_parts:
            cursor += 2  # "\n\n" separator
        start = cursor
        end = start + len(clean_page)
        pages.append(ExtractedPage(page_number=idx, text=clean_page, char_start=start, char_end=end))
        all_parts.append(clean_page)
        cursor = end

    full_text = "\n\n".join(all_parts)
    total_chars = len(full_text.strip())
    avg_chars_per_page = total_chars / max(1, page_count)

    if total_chars < 120 or (page_count >= 2 and avg_chars_per_page < 50):
        raise OCRRequiredError(
            "This PDF appears to be scanned or image-based with insufficient extractable text "
            f"({total_chars} characters across {page_count} page(s)). "
            "OCR is required before analysis; local heavyweight OCR is disabled on the free cloud tier."
        )

    quality = "good"
    notes = None
    if empty_pages > 0 and empty_pages / page_count > 0.3:
        quality = "partial"
        notes = f"{empty_pages} of {page_count} pages had minimal extractable text (possible scanned exhibits or images)."

    return pages, full_text, page_count, quality, notes


def _extract_docx(content: bytes) -> tuple[str, list[tuple[str, str]], str, Optional[str]]:
    try:
        doc = DocxDocument(io.BytesIO(content))
    except Exception as exc:
        raise ValidationError(f"Failed to parse DOCX document: {exc}") from exc

    blocks: list[tuple[str, str]] = []  # (paragraph_ref, text)
    para_idx = 0

    for para in doc.paragraphs:
        txt = _normalize_whitespace(para.text)
        if not txt:
            continue
        para_idx += 1
        style_name = (para.style.name if para.style else "") or ""
        ref = f"para-{para_idx}"
        if "Heading" in style_name:
            ref = f"heading-{para_idx}"
        blocks.append((ref, txt))

    for t_idx, table in enumerate(doc.tables, start=1):
        rows_text: list[str] = []
        for row in table.rows:
            cells = [_normalize_whitespace(c.text).replace("\n", " ") for c in row.cells]
            if any(cells):
                rows_text.append(" | ".join(cells))
        if rows_text:
            blocks.append((f"table-{t_idx}", "\n".join(rows_text)))

    full_text = "\n\n".join(txt for _, txt in blocks)
    if len(full_text.strip()) < 40:
        raise ValidationError("DOCX document contains insufficient extractable text.")

    return full_text, blocks, "good", "DOCX pagination is not verified; stable paragraph and section references are used."


def _extract_txt(content: bytes) -> tuple[str, list[tuple[str, str]], str, Optional[str]]:
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        text = content.decode("latin-1", errors="replace")

    normalized = _normalize_whitespace(text)
    if len(normalized) < 40:
        raise ValidationError("TXT document contains insufficient text.")

    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    blocks = [(f"para-{i}", p) for i, p in enumerate(paragraphs, start=1)]
    return normalized, blocks, "good", "Plain text document; stable paragraph references are used."


def _detect_heading(line: str) -> tuple[bool, Optional[str], int]:
    stripped = line.strip()
    if not stripped or len(stripped) > 110:
        return False, None, 1

    # Match Article / Section / Schedule / Annexure
    m0 = HEADING_PATTERNS[0].match(stripped)
    if m0:
        kw = m0.group(1).upper()
        level = 1 if kw in {"ARTICLE", "SCHEDULE", "ANNEXURE", "ANNEX", "EXHIBIT", "APPENDIX"} else 2
        sec_num = stripped.split()[1].rstrip(".:") if len(stripped.split()) > 1 else None
        return True, sec_num, level

    # Match 1. Heading or 1.1 Subheading
    m1 = HEADING_PATTERNS[1].match(stripped)
    if m1 and not stripped.endswith("."):
        num = m1.group(1)
        level = min(3, num.count(".") + 1)
        return True, num, level

    # Match ALL CAPS short heading
    m2 = HEADING_PATTERNS[2].match(stripped)
    if m2 and len(stripped.split()) <= 8 and not any(ch.isdigit() for ch in stripped):
        return True, None, 1

    return False, None, 1


def _page_for_offset(pages: list[ExtractedPage], offset: int) -> Optional[int]:
    for p in pages:
        if p.char_start <= offset <= p.char_end + 2:
            return p.page_number
    return pages[-1].page_number if pages else None


def _segment_sections(
    full_text: str,
    pages: list[ExtractedPage],
    blocks: Optional[list[tuple[str, str]]] = None,
) -> list[ExtractedSection]:
    sections: list[ExtractedSection] = []
    lines = full_text.split("\n")
    current_heading = "Preamble & General Provisions"
    current_sec_num: Optional[str] = None
    current_level = 1
    current_start = 0
    current_lines: list[str] = []
    offset = 0
    sec_counter = 0

    for line in lines:
        line_len = len(line) + 1  # + "\n"
        is_heading, sec_num, level = _detect_heading(line)
        if is_heading and current_lines and len("\n".join(current_lines).strip()) > 30:
            sec_text = "\n".join(current_lines).strip()
            sec_counter += 1
            sec_end = offset - 1
            p_start = _page_for_offset(pages, current_start) if pages else None
            p_end = _page_for_offset(pages, sec_end) if pages else None
            sections.append(
                ExtractedSection(
                    temp_id=f"sec-{sec_counter}",
                    section_number=current_sec_num,
                    heading=current_heading,
                    level=current_level,
                    page_start=p_start,
                    page_end=p_end,
                    char_start=current_start,
                    char_end=max(current_start, sec_end),
                    paragraph_ref=f"sec-{sec_counter}" if not pages else None,
                    text=sec_text,
                )
            )
            current_heading = line.strip()
            current_sec_num = sec_num
            current_level = level
            current_start = offset
            current_lines = [line]
        else:
            if not current_lines and is_heading:
                current_heading = line.strip()
                current_sec_num = sec_num
                current_level = level
            current_lines.append(line)
        offset += line_len

    if current_lines:
        sec_text = "\n".join(current_lines).strip()
        if sec_text:
            sec_counter += 1
            sec_end = len(full_text)
            p_start = _page_for_offset(pages, current_start) if pages else None
            p_end = _page_for_offset(pages, sec_end) if pages else None
            sections.append(
                ExtractedSection(
                    temp_id=f"sec-{sec_counter}",
                    section_number=current_sec_num,
                    heading=current_heading,
                    level=current_level,
                    page_start=p_start,
                    page_end=p_end,
                    char_start=current_start,
                    char_end=sec_end,
                    paragraph_ref=f"sec-{sec_counter}" if not pages else None,
                    text=sec_text,
                )
            )

    return sections


def _classify_chunk_type(heading: str, content: str) -> str:
    h_low = heading.lower()
    if any(k in h_low for k in ("definition", "interpretation", "defined terms")):
        return "definition"
    if any(k in h_low for k in ("annex", "schedule", "exhibit", "appendix")):
        return "annexure"
    if "|" in content and content.count("|") >= 2:
        return "table"
    return "child"


def _build_hierarchical_chunks(
    sections: list[ExtractedSection],
    pages: list[ExtractedPage],
    cfg: Settings,
) -> list[DocumentChunkData]:
    chunks: list[DocumentChunkData] = []
    target_chars = cfg.child_chunk_target_tokens * 4  # ~1920 chars (~480 tokens)
    max_chars = cfg.child_chunk_max_tokens * 4        # ~2600 chars (~650 tokens)
    overlap_chars = cfg.chunk_overlap_tokens * 4      # ~400 chars (~100 tokens)

    chunk_idx = 0
    for sec in sections:
        sec_text = sec.text.strip()
        if not sec_text:
            continue

        cross_refs = sorted(set(CROSS_REF_PATTERN.findall(sec_text)))[:15]
        parent_idx = chunk_idx

        # Create parent chunk for large sections or as context anchor
        chunks.append(
            DocumentChunkData(
                chunk_index=chunk_idx,
                chunk_type="parent",
                parent_temp_index=None,
                heading=sec.heading,
                section_number=sec.section_number,
                page_start=sec.page_start,
                page_end=sec.page_end,
                paragraph_ref=sec.paragraph_ref,
                char_start=sec.char_start,
                char_end=sec.char_end,
                token_estimate=estimate_tokens(sec_text),
                content=sec_text,
                cross_references=cross_refs,
                metadata={"section_temp_id": sec.temp_id},
            )
        )
        chunk_idx += 1

        # Build child chunks keeping conditions/exceptions intact when section fits
        if len(sec_text) <= max_chars:
            ctype = _classify_chunk_type(sec.heading, sec_text)
            chunks.append(
                DocumentChunkData(
                    chunk_index=chunk_idx,
                    chunk_type=ctype,
                    parent_temp_index=parent_idx,
                    heading=sec.heading,
                    section_number=sec.section_number,
                    page_start=sec.page_start,
                    page_end=sec.page_end,
                    paragraph_ref=sec.paragraph_ref,
                    char_start=sec.char_start,
                    char_end=sec.char_end,
                    token_estimate=estimate_tokens(sec_text),
                    content=sec_text,
                    cross_references=cross_refs,
                    metadata={"section_temp_id": sec.temp_id},
                )
            )
            chunk_idx += 1
        else:
            # Sliding-window fallback respecting paragraph boundaries where possible
            pos = 0
            text_len = len(sec_text)
            sub_num = 0
            while pos < text_len:
                sub_num += 1
                end = min(text_len, pos + target_chars)
                if end < text_len:
                    # Try breaking cleanly at paragraph or sentence boundary
                    nl = sec_text.rfind("\n\n", pos + target_chars // 2, min(text_len, pos + max_chars))
                    if nl != -1:
                        end = nl
                    else:
                        dot = sec_text.rfind(". ", pos + target_chars // 2, min(text_len, pos + max_chars))
                        if dot != -1:
                            end = dot + 1

                slice_text = sec_text[pos:end].strip()
                if slice_text:
                    abs_start = sec.char_start + pos
                    abs_end = sec.char_start + end
                    p_start = _page_for_offset(pages, abs_start) if pages else None
                    p_end = _page_for_offset(pages, abs_end) if pages else None
                    child_refs = sorted(set(CROSS_REF_PATTERN.findall(slice_text)))[:10]
                    ctype = _classify_chunk_type(sec.heading, slice_text)
                    chunks.append(
                        DocumentChunkData(
                            chunk_index=chunk_idx,
                            chunk_type=ctype,
                            parent_temp_index=parent_idx,
                            heading=sec.heading,
                            section_number=sec.section_number,
                            page_start=p_start,
                            page_end=p_end,
                            paragraph_ref=f"{sec.paragraph_ref or sec.temp_id}-p{sub_num}",
                            char_start=abs_start,
                            char_end=abs_end,
                            token_estimate=estimate_tokens(slice_text),
                            content=slice_text,
                            cross_references=child_refs,
                            metadata={"section_temp_id": sec.temp_id, "part": sub_num},
                        )
                    )
                    chunk_idx += 1

                if end >= text_len:
                    break
                pos = max(pos + 1, end - overlap_chars)

    return chunks


def _guess_title(full_text: str, filename: str) -> str:
    for line in full_text.split("\n")[:12]:
        clean = line.strip()
        if 4 <= len(clean) <= 100 and not clean.lower().startswith(("page ", "confidential", "draft")):
            return clean
    return filename.rsplit(".", 1)[0]


def process_contract_bytes(
    filename: str,
    content: bytes,
    declared_mime: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> ProcessedDocument:
    cfg = settings or get_settings()
    ext, canonical_mime = validate_upload_file(filename, content, declared_mime, cfg)
    checksum = compute_sha256(content)

    pages: list[ExtractedPage] = []
    blocks: Optional[list[tuple[str, str]]] = None
    has_verified_pagination = False

    if ext == ".pdf":
        pages, full_text, page_count, quality, quality_notes = _extract_pdf(content, cfg.max_document_pages)
        has_verified_pagination = True
    elif ext == ".docx":
        full_text, blocks, quality, quality_notes = _extract_docx(content)
        page_count = None
    else:
        full_text, blocks, quality, quality_notes = _extract_txt(content)
        page_count = None

    sections = _segment_sections(full_text, pages, blocks)
    chunks = _build_hierarchical_chunks(sections, pages, cfg)
    title_guess = _guess_title(full_text, filename)

    return ProcessedDocument(
        filename=filename,
        file_extension=ext,
        mime_type=canonical_mime,
        file_size_bytes=len(content),
        sha256_checksum=checksum,
        title_guess=title_guess,
        page_count=page_count,
        has_verified_pagination=has_verified_pagination,
        normalized_text=full_text,
        char_count=len(full_text),
        word_count=len(full_text.split()),
        extraction_quality=quality,
        quality_notes=quality_notes,
        pages=pages,
        sections=sections,
        chunks=chunks,
    )
