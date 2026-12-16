"""
Document Parser & OCR Service — Local-first extraction for PDF, DOCX, TXT, Markdown, CSV, XLSX, PPTX, and Images.
Preserves exact page numbers, headings, Markdown tables, embedded visual flags, and runs offline RapidOCR for scans.
"""
import base64
import csv
import hashlib
import io
import json
import os
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

SUPPORTED_EXTENSIONS = {
    # Priority 1
    ".pdf",
    ".docx",
    ".txt",
    ".md",
    ".markdown",
    ".csv",
    # Priority 2
    ".xlsx",
    ".pptx",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tiff",
    ".tif",
}

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif"}


class DocumentValidationError(ValueError):
    """Raised when an uploaded file fails security, type, size, or integrity validation."""


@dataclass
class ParsedPage:
    page_number: int
    page_label: str
    text: str
    headings: List[str] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    ocr_applied: bool = False
    image_count: int = 0
    visual_notes: str = ""


@dataclass
class ParsedDocument:
    filename: str
    file_ext: str
    page_count: int
    pages: List[ParsedPage]
    has_tables: bool = False
    has_images: bool = False
    ocr_used: bool = False
    visual_limitations: str = ""
    metadata_summary: Dict[str, Any] = field(default_factory=dict)


class DocumentParserService:
    """Extracts structured, page-referenced text, tables, and OCR content safely offline."""

    def __init__(self):
        self._ocr_engine = None
        self._ocr_init_error: Optional[str] = None

    def _get_ocr_engine(self):
        """Lazy-load offline RapidOCR ONNX engine once."""
        if self._ocr_engine is not None:
            return self._ocr_engine
        if self._ocr_init_error:
            return None
        try:
            from rapidocr_onnxruntime import RapidOCR
            self._ocr_engine = RapidOCR()
            logger.info("RapidOCR local ONNX engine initialized.")
            return self._ocr_engine
        except Exception as e:
            self._ocr_init_error = str(e)
            logger.warning(f"Failed to initialize RapidOCR engine: {e}")
            return None

    def validate_file(self, file_path: Path, original_filename: str, max_mb: Optional[int] = None) -> str:
        """
        Validate file existence, extension, size, path containment, and basic magic bytes.
        Returns normalized lowercase extension.
        """
        safe_name = Path(original_filename).name
        if not safe_name:
            raise DocumentValidationError("Filename cannot be empty.")

        ext = Path(safe_name).suffix.lower()
        if ext in (".doc", ".xls", ".ppt"):
            raise DocumentValidationError(
                f"Legacy binary format '{ext}' is not supported for safety reasons. "
                f"Please convert it to '{ext}x' or PDF and re-upload."
            )
        if ext not in SUPPORTED_EXTENSIONS:
            supported_list = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise DocumentValidationError(
                f"Unsupported file format '{ext or '(none)'}'. Supported formats: {supported_list}"
            )

        if not file_path.exists() or not file_path.is_file():
            raise DocumentValidationError("Uploaded file could not be found on disk.")

        size_bytes = file_path.stat().st_size
        if size_bytes == 0:
            raise DocumentValidationError(f"File '{safe_name}' is empty (0 bytes).")

        limit_mb = max_mb if max_mb is not None else getattr(settings, "DOC_MAX_FILE_SIZE_MB", 50)
        max_bytes = limit_mb * 1024 * 1024
        if size_bytes > max_bytes:
            raise DocumentValidationError(
                f"File '{safe_name}' ({size_bytes / (1024 * 1024):.1f} MB) exceeds the {limit_mb} MB size limit."
            )

        # Basic integrity / magic-byte validation
        try:
            with open(file_path, "rb") as f:
                header = f.read(16)
        except OSError as e:
            raise DocumentValidationError(f"Cannot read file '{safe_name}': {e}")

        if ext == ".pdf" and b"%PDF" not in header:
            # Allow leading whitespace/BOM before %PDF in first 1024 bytes
            with open(file_path, "rb") as f:
                head_1k = f.read(1024)
            if b"%PDF" not in head_1k:
                raise DocumentValidationError(f"File '{safe_name}' is not a valid or readable PDF (missing PDF header).")

        if ext in (".docx", ".xlsx", ".pptx"):
            if not zipfile.is_zipfile(file_path):
                raise DocumentValidationError(f"File '{safe_name}' appears corrupted (invalid Office OpenXML archive).")

        return ext

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        """Stream-compute SHA-256 without loading entire file into memory."""
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def _run_ocr_on_image_bytes(self, img_bytes: bytes) -> tuple[str, Optional[str]]:
        """Run local OCR on PNG/JPEG bytes. Returns (extracted_text, error_message)."""
        if not getattr(settings, "DOC_OCR_ENABLED", True):
            return "", "OCR is disabled in configuration."

        engine = self._get_ocr_engine()
        if engine is None:
            return "", f"Local OCR engine unavailable: {self._ocr_init_error or 'not initialized'}"

        try:
            from PIL import Image
            import numpy as np

            with Image.open(io.BytesIO(img_bytes)) as pil_img:
                rgb = pil_img.convert("RGB")
                arr = np.array(rgb)
            result, _ = engine(arr)
            if not result:
                return "", None
            lines = []
            for item in result:
                # RapidOCR returns [box, text, score]
                if len(item) >= 2 and item[1]:
                    lines.append(str(item[1]).strip())
            return "\n".join(lines).strip(), None
        except Exception as e:
            logger.warning(f"OCR execution error: {e}")
            return "", f"OCR failed: {e}"

    def _try_vision_description(self, img_bytes: bytes, context_label: str) -> Optional[str]:
        """
        Optionally describe visual diagrams/charts if a local Ollama vision model is configured.
        Never uploads outside localhost. Returns None if no vision model is configured.
        """
        vision_model = (getattr(settings, "DOC_VISION_MODEL", "") or "").strip()
        if not vision_model:
            return None

        try:
            import urllib.request
            b64 = base64.b64encode(img_bytes).decode("ascii")
            payload = {
                "model": vision_model,
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            f"Describe any diagrams, charts, graphs, tables, or circuit schematics in this {context_label}. "
                            "Be factual and concise; include labels, axes, values, or component connections."
                        ),
                        "images": [b64],
                    }
                ],
                "stream": False,
            }
            req = urllib.request.Request(
                f"{settings.OLLAMA_HOST.rstrip('/')}/api/chat",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return (data.get("message", {}).get("content") or "").strip() or None
        except Exception as e:
            logger.debug(f"Optional vision description skipped for {context_label}: {e}")
            return None

    def parse(
        self,
        file_path: Path,
        original_filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        """Parse any supported document into normalized page-referenced content."""
        ext = self.validate_file(file_path, original_filename)
        safe_name = Path(original_filename).name

        if progress_cb:
            progress_cb(10, f"Validating {safe_name}...")

        if ext == ".pdf":
            parsed = self._parse_pdf(file_path, safe_name, progress_cb=progress_cb)
        elif ext == ".docx":
            parsed = self._parse_docx(file_path, safe_name, progress_cb=progress_cb)
        elif ext in (".txt", ".md", ".markdown"):
            parsed = self._parse_text_or_markdown(file_path, safe_name, ext, progress_cb=progress_cb)
        elif ext == ".csv":
            parsed = self._parse_csv(file_path, safe_name, progress_cb=progress_cb)
        elif ext == ".xlsx":
            parsed = self._parse_xlsx(file_path, safe_name, progress_cb=progress_cb)
        elif ext == ".pptx":
            parsed = self._parse_pptx(file_path, safe_name, progress_cb=progress_cb)
        elif ext in IMAGE_EXTENSIONS:
            parsed = self._parse_image(file_path, safe_name, ext, progress_cb=progress_cb)
        else:
            raise DocumentValidationError(f"Unsupported extension: {ext}")

        parsed.metadata_summary = self._extract_document_concepts(parsed)
        return parsed

    # ─── Format Parsers ──────────────────────────────────────────────────────

    @staticmethod
    def _rows_to_markdown_table(rows: List[List[Any]]) -> str:
        """Convert 2D cell list to clean Markdown table."""
        if not rows:
            return ""
        clean_rows = []
        max_cols = max((len(r) for r in rows), default=0)
        if max_cols == 0:
            return ""
        for r in rows:
            padded = [str(c if c is not None else "").replace("\n", " ").replace("|", "\\|").strip() for c in r]
            while len(padded) < max_cols:
                padded.append("")
            clean_rows.append(padded)

        if not any(any(cell for cell in r) for r in clean_rows):
            return ""

        header = clean_rows[0]
        sep = ["---"] * max_cols
        lines = [
            "| " + " | ".join(header) + " |",
            "| " + " | ".join(sep) + " |",
        ]
        for row in clean_rows[1:]:
            lines.append("| " + " | ".join(row) + " |")
        return "\n".join(lines)

    def _parse_pdf(
        self,
        file_path: Path,
        filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        import pymupdf

        try:
            doc = pymupdf.open(str(file_path))
        except Exception as e:
            raise DocumentValidationError(f"Corrupted or unreadable PDF '{filename}': {e}")

        if doc.needs_pass:
            doc.close()
            raise DocumentValidationError(f"PDF '{filename}' is password-protected/encrypted.")

        total_pages = len(doc)
        if total_pages == 0:
            doc.close()
            raise DocumentValidationError(f"PDF '{filename}' contains 0 pages.")

        pages: List[ParsedPage] = []
        has_tables = False
        has_images = False
        ocr_used = False
        visual_pages: List[int] = []
        ocr_errors: List[str] = []

        try:
            for idx in range(total_pages):
                page_num = idx + 1
                if progress_cb and (page_num == 1 or page_num % 5 == 0 or page_num == total_pages):
                    pct = 15 + int((page_num / total_pages) * 55)
                    progress_cb(pct, f"Extracting page {page_num}/{total_pages}...")

                page = doc[idx]

                # 1. Extract structured text & headings via span font-size heuristics
                headings: List[str] = []
                text_parts: List[str] = []
                try:
                    tdict = page.get_text("dict")
                    font_sizes = []
                    for block in tdict.get("blocks", []):
                        if block.get("type") == 0:
                            for line in block.get("lines", []):
                                for span in line.get("spans", []):
                                    if span.get("text", "").strip():
                                        font_sizes.append(span.get("size", 11.0))
                    median_size = sorted(font_sizes)[len(font_sizes) // 2] if font_sizes else 11.0

                    for block in tdict.get("blocks", []):
                        if block.get("type") != 0:
                            continue
                        block_lines = []
                        is_heading_block = False
                        for line in block.get("lines", []):
                            line_str = "".join(s.get("text", "") for s in line.get("spans", [])).strip()
                            if not line_str:
                                continue
                            max_span_size = max((s.get("size", 11.0) for s in line.get("spans", [])), default=11.0)
                            if max_span_size >= median_size * 1.18 and len(line_str) <= 120:
                                is_heading_block = True
                            block_lines.append(line_str)
                        block_text = " ".join(block_lines).strip()
                        if not block_text:
                            continue
                        if is_heading_block and len(block_text) <= 140:
                            headings.append(block_text)
                            text_parts.append(f"## {block_text}")
                        else:
                            text_parts.append(block_text)
                except Exception:
                    raw_txt = page.get_text("text") or ""
                    if raw_txt.strip():
                        text_parts.append(raw_txt.strip())

                page_text = "\n\n".join(text_parts).strip()

                # 2. Extract structured tables via PyMuPDF
                page_tables: List[Dict[str, Any]] = []
                try:
                    tab_finder = page.find_tables()
                    for t_idx, tab in enumerate(getattr(tab_finder, "tables", []) or []):
                        extracted_rows = tab.extract()
                        md_table = self._rows_to_markdown_table(extracted_rows)
                        if md_table:
                            has_tables = True
                            page_tables.append({
                                "table_index": t_idx + 1,
                                "rows": len(extracted_rows),
                                "markdown": md_table,
                            })
                            page_text += f"\n\n[Table {t_idx + 1} on Page {page_num}]\n{md_table}"
                except Exception as te:
                    logger.debug(f"Table detection skipped on page {page_num}: {te}")

                # 3. Detect embedded images & vector diagrams
                images = page.get_images(full=True) or []
                drawings = page.get_drawings() or []
                img_count = len(images)
                if img_count > 0 or len(drawings) >= 12:
                    has_images = True
                    visual_pages.append(page_num)

                # 4. Scanned PDF detection & local OCR fallback
                alnum_len = len(re.sub(r"[^a-zA-Z0-9]", "", page_text))
                page_ocr_applied = False
                visual_note_parts = []

                if alnum_len < 30:
                    # Render page at ~200 DPI for OCR
                    pix = page.get_pixmap(dpi=200, alpha=False)
                    img_bytes = pix.tobytes("png")
                    ocr_text, ocr_err = self._run_ocr_on_image_bytes(img_bytes)
                    if ocr_text:
                        ocr_used = True
                        page_ocr_applied = True
                        page_text = f"[OCR Extracted Text — Page {page_num}]\n{ocr_text}"
                        visual_note_parts.append(f"Scanned page text extracted via local OCR ({len(ocr_text)} chars).")
                    elif ocr_err:
                        ocr_errors.append(f"Page {page_num}: {ocr_err}")
                        visual_note_parts.append(f"No selectable text; {ocr_err}")
                    else:
                        visual_note_parts.append("Page contains no extractable text or recognizable OCR text.")

                    # Optional vision model description if configured
                    vis_desc = self._try_vision_description(img_bytes, f"PDF '{filename}' Page {page_num}")
                    if vis_desc:
                        page_text += f"\n\n[Visual Diagram Description — Page {page_num}]\n{vis_desc}"
                        visual_note_parts.append("Visual description generated via local vision model.")
                    pix = None  # release memory promptly
                elif img_count > 0 or len(drawings) >= 12:
                    vision_model = (getattr(settings, "DOC_VISION_MODEL", "") or "").strip()
                    if vision_model:
                        pix = page.get_pixmap(dpi=150, alpha=False)
                        vis_desc = self._try_vision_description(pix.tobytes("png"), f"PDF '{filename}' Page {page_num}")
                        if vis_desc:
                            page_text += f"\n\n[Visual Figure/Diagram Description — Page {page_num}]\n{vis_desc}"
                            visual_note_parts.append("Embedded figures described via local vision model.")
                        pix = None
                    else:
                        visual_note_parts.append(
                            f"Contains {img_count} embedded image(s)" +
                            (" and vector drawings/diagrams" if len(drawings) >= 12 else "") +
                            "; non-text visual interpretation unavailable without a vision model."
                        )

                pages.append(
                    ParsedPage(
                        page_number=page_num,
                        page_label=f"Page {page_num}",
                        text=page_text.strip(),
                        headings=headings,
                        tables=page_tables,
                        ocr_applied=page_ocr_applied,
                        image_count=img_count,
                        visual_notes=" ".join(visual_note_parts),
                    )
                )
        finally:
            doc.close()

        limitations = []
        if visual_pages and not (getattr(settings, "DOC_VISION_MODEL", "") or "").strip():
            page_str = ", ".join(str(p) for p in visual_pages[:12])
            if len(visual_pages) > 12:
                page_str += f" (+{len(visual_pages) - 12} more)"
            limitations.append(
                f"Embedded images/diagrams detected on page(s) {page_str}. "
                f"Text/OCR was extracted, but non-text visual diagrams, charts, and circuit schematics cannot be visually inspected because no Ollama vision model (`DOC_VISION_MODEL`) is configured."
            )
        if ocr_errors:
            limitations.append("OCR issues: " + "; ".join(ocr_errors[:5]))

        return ParsedDocument(
            filename=filename,
            file_ext=".pdf",
            page_count=total_pages,
            pages=pages,
            has_tables=has_tables,
            has_images=has_images,
            ocr_used=ocr_used,
            visual_limitations=" ".join(limitations),
        )

    def _parse_docx(
        self,
        file_path: Path,
        filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        import docx
        from docx.document import Document as DocxDoc
        from docx.oxml.table import CT_Tbl
        from docx.oxml.text.paragraph import CT_P
        from docx.table import Table
        from docx.text.paragraph import Paragraph

        try:
            doc = docx.Document(str(file_path))
        except Exception as e:
            raise DocumentValidationError(f"Corrupted or unreadable DOCX '{filename}': {e}")

        pages: List[ParsedPage] = []
        current_lines: List[str] = []
        current_headings: List[str] = []
        current_tables: List[Dict[str, Any]] = []
        has_tables = False
        has_images = False
        page_num = 1
        char_count = 0
        MAX_CHARS_PER_LOGICAL_PAGE = 3200

        def flush_page():
            nonlocal page_num, current_lines, current_headings, current_tables, char_count
            body = "\n\n".join(current_lines).strip()
            if body or current_tables:
                pages.append(
                    ParsedPage(
                        page_number=page_num,
                        page_label=f"Section/Page {page_num}",
                        text=body,
                        headings=list(current_headings),
                        tables=list(current_tables),
                    )
                )
                page_num += 1
            current_lines = []
            current_headings = []
            current_tables = []
            char_count = 0

        # Check embedded images in archive
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
                if media_files:
                    has_images = True
        except Exception:
            pass

        table_counter = 0
        body = doc.element.body
        for child in body.iterchildren():
            if isinstance(child, CT_P):
                para = Paragraph(child, doc)
                # Explicit page break check
                if 'w:type="page"' in child.xml:
                    flush_page()
                txt = para.text.strip()
                if not txt:
                    continue
                style_name = (para.style.name if para.style else "") or ""
                if style_name.lower().startswith("heading"):
                    if char_count > 1200:
                        flush_page()
                    current_headings.append(txt)
                    level = 2
                    m = re.search(r"(\d+)", style_name)
                    if m:
                        level = min(4, max(1, int(m.group(1))))
                    current_lines.append(f"{'#' * level} {txt}")
                else:
                    current_lines.append(txt)
                char_count += len(txt)
                if char_count >= MAX_CHARS_PER_LOGICAL_PAGE:
                    flush_page()
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, doc)
                rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
                md_table = self._rows_to_markdown_table(rows)
                if md_table:
                    table_counter += 1
                    has_tables = True
                    current_tables.append({"table_index": table_counter, "rows": len(rows), "markdown": md_table})
                    current_lines.append(f"[Table {table_counter}]\n{md_table}")
                    char_count += len(md_table)

        flush_page()
        if not pages:
            pages.append(ParsedPage(page_number=1, page_label="Page 1", text="(Document contains no extractable text)"))

        lim = ""
        if has_images and not (getattr(settings, "DOC_VISION_MODEL", "") or "").strip():
            lim = "Embedded images detected in DOCX; images themselves cannot be visually analyzed without a configured vision model."

        return ParsedDocument(
            filename=filename,
            file_ext=".docx",
            page_count=len(pages),
            pages=pages,
            has_tables=has_tables,
            has_images=has_images,
            visual_limitations=lim,
        )

    def _parse_text_or_markdown(
        self,
        file_path: Path,
        filename: str,
        ext: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        raw_bytes = file_path.read_bytes()
        text = None
        for enc in ("utf-8", "utf-8-sig", "utf-16", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise DocumentValidationError(f"Could not decode text file '{filename}' as readable text.")

        text = text.replace("\r\n", "\n").strip()
        if not text:
            raise DocumentValidationError(f"Text file '{filename}' contains no readable text.")

        pages: List[ParsedPage] = []
        # Split Markdown by top-level headings or 3500-char segments for clear section numbering
        lines = text.split("\n")
        current_lines: List[str] = []
        current_headings: List[str] = []
        char_count = 0
        page_num = 1

        for line in lines:
            stripped = line.strip()
            is_h1_or_h2 = bool(re.match(r"^#{1,2}\s+\S", stripped))
            if is_h1_or_h2 and char_count > 800:
                pages.append(
                    ParsedPage(
                        page_number=page_num,
                        page_label=f"Section {page_num}",
                        text="\n".join(current_lines).strip(),
                        headings=list(current_headings),
                    )
                )
                page_num += 1
                current_lines = []
                current_headings = []
                char_count = 0

            if is_h1_or_h2:
                current_headings.append(re.sub(r"^#+\s+", "", stripped))
            current_lines.append(line)
            char_count += len(line) + 1
            if char_count >= 3500:
                pages.append(
                    ParsedPage(
                        page_number=page_num,
                        page_label=f"Section {page_num}",
                        text="\n".join(current_lines).strip(),
                        headings=list(current_headings),
                    )
                )
                page_num += 1
                current_lines = []
                current_headings = []
                char_count = 0

        if current_lines:
            pages.append(
                ParsedPage(
                    page_number=page_num,
                    page_label=f"Section {page_num}" if len(pages) > 0 else "Section 1",
                    text="\n".join(current_lines).strip(),
                    headings=list(current_headings),
                )
            )

        return ParsedDocument(
            filename=filename,
            file_ext=ext,
            page_count=len(pages),
            pages=pages,
            has_tables=("|" in text and "---" in text),
        )

    def _parse_csv(
        self,
        file_path: Path,
        filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        raw_bytes = file_path.read_bytes()
        text = None
        for enc in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None or not text.strip():
            raise DocumentValidationError(f"CSV file '{filename}' could not be decoded or is empty.")

        try:
            sample = text[:4096]
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except Exception:
            dialect = csv.excel

        reader = csv.reader(io.StringIO(text), dialect=dialect)
        all_rows = [r for r in reader if any(cell.strip() for cell in r)]
        if not all_rows:
            raise DocumentValidationError(f"CSV file '{filename}' contains no data rows.")

        headers = all_rows[0]
        data_rows = all_rows[1:]
        ROWS_PER_PAGE = 40
        pages: List[ParsedPage] = []

        if not data_rows:
            md_table = self._rows_to_markdown_table([headers])
            pages.append(
                ParsedPage(
                    page_number=1,
                    page_label="Rows 1-1 (Headers only)",
                    text=f"Columns ({len(headers)}): {', '.join(headers)}\n\n{md_table}",
                    headings=[f"CSV Schema ({len(headers)} columns)"],
                    tables=[{"table_index": 1, "rows": 1, "markdown": md_table}],
                )
            )
        else:
            total_data = len(data_rows)
            for idx in range(0, total_data, ROWS_PER_PAGE):
                batch = data_rows[idx : idx + ROWS_PER_PAGE]
                p_num = (idx // ROWS_PER_PAGE) + 1
                row_start = idx + 1
                row_end = idx + len(batch)
                md_table = self._rows_to_markdown_table([headers] + batch)
                summary_hdr = f"CSV Data (Total rows: {total_data}, Columns: {', '.join(headers)})"
                pages.append(
                    ParsedPage(
                        page_number=p_num,
                        page_label=f"Rows {row_start}-{row_end}",
                        text=f"{summary_hdr}\n\n{md_table}",
                        headings=[f"Rows {row_start}-{row_end}"],
                        tables=[{"table_index": 1, "rows": len(batch) + 1, "markdown": md_table}],
                    )
                )

        return ParsedDocument(
            filename=filename,
            file_ext=".csv",
            page_count=len(pages),
            pages=pages,
            has_tables=True,
        )

    def _parse_xlsx(
        self,
        file_path: Path,
        filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        import openpyxl

        try:
            wb = openpyxl.load_workbook(str(file_path), read_only=True, data_only=True)
        except Exception as e:
            raise DocumentValidationError(f"Corrupted or unreadable XLSX '{filename}': {e}")

        pages: List[ParsedPage] = []
        page_num = 1
        ROWS_PER_PAGE = 45

        try:
            for sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
                rows_buffer: List[List[Any]] = []
                header_row: Optional[List[Any]] = None

                for row in ws.iter_rows(values_only=True):
                    vals = ["" if v is None else str(v) for v in row]
                    if not any(v.strip() for v in vals):
                        continue
                    if header_row is None:
                        header_row = vals
                        continue
                    rows_buffer.append(vals)
                    if len(rows_buffer) >= ROWS_PER_PAGE:
                        md_table = self._rows_to_markdown_table([header_row] + rows_buffer)
                        pages.append(
                            ParsedPage(
                                page_number=page_num,
                                page_label=f"Sheet '{sheet_name}' (Part)",
                                text=f"## Sheet: {sheet_name}\n\n{md_table}",
                                headings=[f"Sheet: {sheet_name}"],
                                tables=[{"table_index": 1, "rows": len(rows_buffer) + 1, "markdown": md_table}],
                            )
                        )
                        page_num += 1
                        rows_buffer = []

                if header_row is not None and (rows_buffer or not any(p.page_label.startswith(f"Sheet '{sheet_name}'") for p in pages)):
                    md_table = self._rows_to_markdown_table([header_row] + rows_buffer)
                    pages.append(
                        ParsedPage(
                            page_number=page_num,
                            page_label=f"Sheet '{sheet_name}'",
                            text=f"## Sheet: {sheet_name}\n\n{md_table}",
                            headings=[f"Sheet: {sheet_name}"],
                            tables=[{"table_index": 1, "rows": len(rows_buffer) + 1, "markdown": md_table}],
                        )
                    )
                    page_num += 1
        finally:
            wb.close()

        if not pages:
            raise DocumentValidationError(f"XLSX workbook '{filename}' contains no non-empty cells.")

        return ParsedDocument(
            filename=filename,
            file_ext=".xlsx",
            page_count=len(pages),
            pages=pages,
            has_tables=True,
        )

    def _parse_pptx(
        self,
        file_path: Path,
        filename: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        try:
            prs = Presentation(str(file_path))
        except Exception as e:
            raise DocumentValidationError(f"Corrupted or unreadable PPTX '{filename}': {e}")

        if not prs.slides:
            raise DocumentValidationError(f"PPTX '{filename}' contains 0 slides.")

        pages: List[ParsedPage] = []
        has_tables = False
        has_images = False
        ocr_used = False
        visual_slides: List[int] = []

        for idx, slide in enumerate(prs.slides, start=1):
            headings: List[str] = []
            parts: List[str] = []
            slide_tables: List[Dict[str, Any]] = []
            img_count = 0
            page_ocr = False

            if slide.shapes.title and slide.shapes.title.text.strip():
                title = slide.shapes.title.text.strip()
                headings.append(title)
                parts.append(f"## Slide {idx}: {title}")
            else:
                parts.append(f"## Slide {idx}")

            for shape in slide.shapes:
                if shape.has_text_frame:
                    txt = shape.text_frame.text.strip()
                    if txt and txt not in headings:
                        parts.append(txt)
                if shape.has_table:
                    rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    md_table = self._rows_to_markdown_table(rows)
                    if md_table:
                        has_tables = True
                        slide_tables.append({"table_index": len(slide_tables) + 1, "rows": len(rows), "markdown": md_table})
                        parts.append(f"[Table on Slide {idx}]\n{md_table}")
                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    img_count += 1
                    has_images = True
                    visual_slides.append(idx)
                    try:
                        ocr_txt, _ = self._run_ocr_on_image_bytes(shape.image.blob)
                        if ocr_txt:
                            ocr_used = True
                            page_ocr = True
                            parts.append(f"[Image OCR on Slide {idx}]\n{ocr_txt}")
                    except Exception:
                        pass

            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"[Speaker Notes — Slide {idx}]\n{notes}")

            pages.append(
                ParsedPage(
                    page_number=idx,
                    page_label=f"Slide {idx}",
                    text="\n\n".join(parts).strip(),
                    headings=headings,
                    tables=slide_tables,
                    ocr_applied=page_ocr,
                    image_count=img_count,
                    visual_notes=f"{img_count} embedded image(s) on slide." if img_count else "",
                )
            )

        lim = ""
        if visual_slides and not (getattr(settings, "DOC_VISION_MODEL", "") or "").strip():
            lim = f"Slides {sorted(set(visual_slides))} contain embedded images; OCR text was extracted where legible, but diagrams/visuals cannot be interpreted without a vision model."

        return ParsedDocument(
            filename=filename,
            file_ext=".pptx",
            page_count=len(pages),
            pages=pages,
            has_tables=has_tables,
            has_images=has_images,
            ocr_used=ocr_used,
            visual_limitations=lim,
        )

    def _parse_image(
        self,
        file_path: Path,
        filename: str,
        ext: str,
        progress_cb: Optional[Callable[[int, str], None]] = None,
    ) -> ParsedDocument:
        from PIL import Image

        try:
            with Image.open(file_path) as im:
                im.verify()
        except Exception as e:
            raise DocumentValidationError(f"Corrupted or unreadable image '{filename}': {e}")

        img_bytes = file_path.read_bytes()
        ocr_text, ocr_err = self._run_ocr_on_image_bytes(img_bytes)
        vis_desc = self._try_vision_description(img_bytes, f"image document '{filename}'")

        parts = []
        if ocr_text:
            parts.append(f"[OCR Extracted Text]\n{ocr_text}")
        if vis_desc:
            parts.append(f"[Visual Understanding]\n{vis_desc}")

        if not parts:
            err_detail = f" ({ocr_err})" if ocr_err else ""
            parts.append(
                f"[Image Document — No Readable Text Extracted{err_detail}. "
                f"Non-text visual elements require a configured vision model (`DOC_VISION_MODEL`) for interpretation.]"
            )

        lim = ""
        if not vis_desc:
            lim = (
                "This is an image-based document. Text labels were extracted via local OCR, "
                "but visual diagrams, charts, graphs, or circuit schematics cannot be directly interpreted visually without an Ollama vision model."
            )

        return ParsedDocument(
            filename=filename,
            file_ext=ext,
            page_count=1,
            pages=[
                ParsedPage(
                    page_number=1,
                    page_label="Image 1",
                    text="\n\n".join(parts),
                    ocr_applied=bool(ocr_text),
                    image_count=1,
                    visual_notes=lim,
                )
            ],
            has_images=True,
            ocr_used=bool(ocr_text),
            visual_limitations=lim,
        )

    # ─── Concept / Definition / Formula Extraction ───────────────────────────

    @staticmethod
    def _extract_document_concepts(parsed: ParsedDocument) -> Dict[str, Any]:
        """Extract headings outline, key definitions, formulas, and table inventory."""
        outline: List[Dict[str, Any]] = []
        definitions: List[Dict[str, Any]] = []
        formulas: List[Dict[str, Any]] = []
        table_pages: List[int] = []

        def_pat = re.compile(r"^(?:[\*\-\•]\s*)?([A-Z][A-Za-z0-9\s\-\(\)/]{2,45})\s*(?::|—|-|\bis defined as\b)\s+(.{15,240})$")
        formula_pat = re.compile(r"(?:[A-Za-z_ΩπΔΣ][A-Za-z0-9_\(\)\s]{0,18}\s*=\s*[^=\n]{3,80}|[∑∫√±≈≠≤≥])")

        for p in parsed.pages:
            for h in p.headings[:6]:
                outline.append({"page": p.page_number, "heading": h})
            if p.tables:
                table_pages.append(p.page_number)

            for raw_line in p.text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("|"):
                    continue
                if len(definitions) < 25:
                    dm = def_pat.match(line)
                    if dm:
                        term = dm.group(1).strip()
                        defn = dm.group(2).strip()
                        if len(term.split()) <= 6:
                            definitions.append({"page": p.page_number, "term": term, "definition": defn[:220]})
                if len(formulas) < 20 and "=" in line and len(line) <= 120:
                    if formula_pat.search(line) and not line.startswith("http"):
                        formulas.append({"page": p.page_number, "expression": line})

        return {
            "page_count": parsed.page_count,
            "outline": outline[:40],
            "definitions": definitions,
            "formulas": formulas,
            "table_pages": table_pages,
            "has_tables": parsed.has_tables,
            "has_images": parsed.has_images,
            "ocr_used": parsed.ocr_used,
            "visual_limitations": parsed.visual_limitations,
        }


document_parser_service = DocumentParserService()
