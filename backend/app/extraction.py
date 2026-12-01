"""Bounded, text-only document extraction. Uploaded files are never executed."""

from __future__ import annotations

import csv
import io
import json
import re
import unicodedata
import zipfile
from html.parser import HTMLParser
from pathlib import PurePosixPath
from typing import Iterable
from xml.parsers import expat

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
SUPPORTED_FORMATS = ["pdf", "docx", "txt", "md", "csv", "json", "html", "pptx", "xlsx"]
_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
_MAX_ARCHIVE_MEMBERS = 2_000


class ExtractionError(ValueError):
    """An expected user-facing file validation or extraction failure."""


class _Text:
    def __init__(self) -> None:
        self.parts: list[str] = []
        self.size = 0

    def add(self, value: object) -> None:
        text = str(value).strip()
        if not text:
            return
        self.size += len(text) + 2
        if self.size > MAX_TEXT_CHARS:
            raise ExtractionError("This document contains too much text. Split it into files under 200,000 characters.")
        self.parts.append(text)

    def finish(self) -> str:
        return "\n\n".join(self.parts)


def _validated_archive(data: bytes) -> None:
    """Check OOXML containers before libraries expand any member."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > _MAX_ARCHIVE_MEMBERS:
                raise ExtractionError("This office document has too many embedded parts. Export a simpler copy.")
            total = 0
            names: set[str] = set()
            for info in infos:
                path = PurePosixPath(info.filename.replace("\\", "/"))
                if path.is_absolute() or ".." in path.parts or info.filename in names:
                    raise ExtractionError("This office document has an unsafe or invalid archive structure.")
                names.add(info.filename)
                if info.flag_bits & 1:
                    raise ExtractionError("Password-protected documents are not supported. Upload an unlocked copy.")
                total += info.file_size
                if total > _MAX_ARCHIVE_BYTES or info.file_size > 20 * 1024 * 1024:
                    raise ExtractionError("This office document expands beyond the safe processing limit. Export a smaller copy.")
                if info.file_size > 1_000_000 and info.file_size / max(info.compress_size, 1) > 200:
                    raise ExtractionError("This office document has an unsafe compression ratio. Export a simpler copy.")
            if "[Content_Types].xml" not in names:
                raise ExtractionError("This file is not a valid modern Office document.")
            # Validate XML with a streaming parser before a format library reads
            # it. Office XML needs neither DTDs nor entities. Rejecting them
            # prevents entity expansion and external entity resolution, including
            # declarations in UTF-16 files that a byte-string scan would miss.
            for info in infos:
                if info.filename.lower().endswith((".xml", ".rels")):
                    _validate_office_xml(archive, info)
    except zipfile.BadZipFile as exc:
        raise ExtractionError("This office document is corrupted or encrypted. Upload a valid unlocked copy.") from exc


def _validate_office_xml(archive: zipfile.ZipFile, info: zipfile.ZipInfo) -> None:
    parser = expat.ParserCreate()

    def reject_declaration(*_args: object) -> None:
        raise ExtractionError("This office document contains unsupported XML declarations. Export a fresh copy without embedded entities.")

    parser.StartDoctypeDeclHandler = reject_declaration
    parser.EntityDeclHandler = reject_declaration
    parser.ExternalEntityRefHandler = reject_declaration
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    is_worksheet = info.filename.lower().startswith("xl/worksheets/")
    row_count = 0
    column_count = 0

    def check_element(name: str, attrs: dict[str, str]) -> None:
        nonlocal row_count, column_count
        if not is_worksheet:
            return
        name = name.rsplit(":", 1)[-1]
        if name == "row":
            row_count += 1
            column_count = 0
            number = attrs.get("r", str(row_count))
            if not number.isdecimal() or int(number) > 10_000 or row_count > 10_000:
                raise ExtractionError("This spreadsheet exceeds 10,000 rows per sheet. Export the relevant range as CSV.")
        elif name == "c":
            column_count += 1
            reference = attrs.get("r")
            if reference:
                match = re.fullmatch(r"([A-Za-z]+)([0-9]+)", reference)
                if not match or len(match[1]) > 3:
                    raise ExtractionError("This spreadsheet contains an invalid cell reference.")
                column = 0
                for letter in match[1].upper():
                    column = column * 26 + ord(letter) - ord("A") + 1
                if column > 200 or int(match[2]) > 10_000:
                    raise ExtractionError("This spreadsheet exceeds 10,000 rows or 200 columns per sheet. Export the relevant range as CSV.")
            if column_count > 200:
                raise ExtractionError("This spreadsheet exceeds 200 columns per sheet. Export the relevant range as CSV.")

    parser.StartElementHandler = check_element
    try:
        with archive.open(info) as member:
            while chunk := member.read(128 * 1024):
                parser.Parse(chunk, False)
            parser.Parse(b"", True)
    except expat.ExpatError as exc:
        raise ExtractionError("This office document contains malformed XML. Export a fresh copy and upload again.") from exc


def _decode_text(data: bytes) -> str:
    try:
        if data.startswith((b"\xff\xfe", b"\xfe\xff")):
            text = data.decode("utf-16")
        else:
            text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError("This text file is not valid UTF-8 or UTF-16. Save it as UTF-8 and upload again.") from exc
    if "\x00" in text or any(ord(c) < 32 and c not in "\n\r\t\f" for c in text):
        raise ExtractionError("This file contains binary data. Upload a supported document or UTF-8 text file.")
    return text


class _HTMLText(HTMLParser):
    _hidden = {"script", "style", "noscript", "iframe", "svg", "object", "template", "head"}
    _blocks = {"p", "div", "section", "article", "header", "footer", "blockquote", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[str] = []
        self.size = 0

    def _append(self, value: str) -> None:
        self.size += len(value)
        if self.size > MAX_TEXT_CHARS:
            raise ExtractionError("This document contains too much text. Split it into smaller documents.")
        self.parts.append(value)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._hidden:
            self.hidden.append(tag)
            return
        if self.hidden:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self._append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in self._blocks:
            self._append("\n\n")
        elif tag == "li":
            self._append("\n- ")
        elif tag == "br":
            self._append("\n")
        elif tag in {"td", "th"}:
            self._append(" | ")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
            return
        if tag in self._blocks or re.fullmatch(r"h[1-6]", tag):
            self._append("\n\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self._append(data)


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader, apply_configuration
    from pypdf.errors import LimitReachedError

    if not data.lstrip().startswith(b"%PDF-"):
        raise ExtractionError("This file does not contain a valid PDF document.")
    try:
        # Per-call context avoids mutating pypdf global limits across requests.
        # Text limits alone are insufficient: a small compressed PDF may expand
        # into a very large content stream before any text has been extracted.
        with apply_configuration(
            maximum_declared_stream_length=MAX_UPLOAD_BYTES,
            array_based_stream_maximum_output_length=8 * 1024 * 1024,
            zlib_maximum_output_length=8 * 1024 * 1024,
            lzw_maximum_output_length=8 * 1024 * 1024,
            run_length_maximum_output_length=8 * 1024 * 1024,
            brotli_maximum_output_length=8 * 1024 * 1024,
            stream_decoding_work_maximum_length=32 * 1024 * 1024,
            stream_parsing_work_maximum_count=200_000,
            page_tree_maximum_entries=1000,
            xform_maximum_invocations_per_extraction=1000,
            jbig2dec_binary=None,
        ):
            reader = PdfReader(io.BytesIO(data), strict=False)
            if reader.is_encrypted:
                raise ExtractionError("Password-protected PDFs are not supported. Upload an unlocked copy.")
            if len(reader.pages) > 300:
                raise ExtractionError("This PDF has more than 300 pages. Split it into smaller documents.")
            result = _Text()
            decoded_total = 0
            for page in reader.pages:
                contents = page.get_contents()
                if contents is not None:
                    decoded_total += len(contents.get_data())
                    if decoded_total > _MAX_ARCHIVE_BYTES:
                        raise ExtractionError("This PDF expands beyond the safe processing limit. Export a smaller or simpler copy.")
                result.add(page.extract_text() or "")
            text = result.finish()
    except LimitReachedError as exc:
        raise ExtractionError("This PDF exceeds the safe processing limits. Export a smaller or simpler copy.") from exc
    if not text.strip():
        raise ExtractionError("No selectable text was found in this PDF. Scanned documents need OCR before upload.")
    return text


def _docx(data: bytes) -> str:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(data))
    result = _Text()
    for child in document.element.body:
        if child.tag == qn("w:p"):
            paragraph = Paragraph(child, document)
            style = paragraph.style.name if paragraph.style else ""
            match = re.fullmatch(r"Heading ([1-6])", style, flags=re.I)
            prefix = "#" * int(match[1]) + " " if match else ""
            result.add(prefix + paragraph.text if paragraph.text.strip() else "")
        elif child.tag == qn("w:tbl"):
            table = Table(child, document)
            for row in table.rows:
                result.add(" | ".join(cell.text for cell in row.cells))
    seen: set[str] = set()
    for section in document.sections:
        for frame in (section.header, section.footer):
            text = "\n".join(p.text for p in frame.paragraphs).strip()
            if text and text not in seen:
                result.add(text)
                seen.add(text)
    return result.finish()


def _pptx(data: bytes) -> str:
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    presentation = Presentation(io.BytesIO(data))
    if len(presentation.slides) > 300:
        raise ExtractionError("This presentation has more than 300 slides. Split it into smaller files.")
    result = _Text()

    def shapes_text(shapes: Iterable, depth: int = 0) -> None:
        if depth > 20:
            raise ExtractionError("This presentation contains excessively nested shapes.")
        for shape in shapes:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                shapes_text(shape.shapes, depth + 1)
            if shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    result.add(paragraph.text)
            if shape.has_table:
                for row in shape.table.rows:
                    result.add(" | ".join(cell.text for cell in row.cells))

    for slide in presentation.slides:
        shapes_text(slide.shapes)
    return result.finish()


def _xlsx(data: bytes) -> str:
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    result = _Text()
    try:
        if len(workbook.worksheets) > 100:
            raise ExtractionError("This spreadsheet has too many sheets. Split it into smaller workbooks.")
        for sheet in workbook.worksheets:
            if (sheet.max_row or 0) > 10_000 or (sheet.max_column or 0) > 200:
                raise ExtractionError("This spreadsheet exceeds 10,000 rows or 200 columns per sheet. Export the relevant range as CSV.")
            first_row = True
            for row in sheet.iter_rows(values_only=True):
                values = ["" if cell is None else str(cell) for cell in row]
                while values and not values[-1]:
                    values.pop()
                if any(values):
                    if first_row:
                        result.add("# " + sheet.title)
                        first_row = False
                    result.add(" | ".join(values))
    finally:
        workbook.close()
    return result.finish()


def _csv(text: str) -> str:
    result = _Text()
    for row in csv.reader(io.StringIO(text), strict=True):
        if any(cell.strip() for cell in row):
            result.add(" | ".join(row))
    return result.finish()


def extract_document(filename: str, data: bytes) -> str:
    """Return normalized extracted text, or a safe actionable validation error.

    PDF extraction requires selectable text. Office files retain text, tables and
    headings where available; images, macros and spreadsheet formulas are never run.
    XLSX uses only literal values and already-cached formula results.
    """
    if not data:
        raise ExtractionError("This file is empty. Upload a document with readable text.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise ExtractionError("This file is larger than 15 MB. Upload a smaller file.")
    extension = PurePosixPath(filename.replace("\\", "/")).suffix.lower().lstrip(".")
    if extension == "htm":
        extension = "html"
    if extension not in SUPPORTED_FORMATS:
        raise ExtractionError("Unsupported format. Upload PDF, DOCX, TXT, MD, CSV, JSON, HTML, PPTX or XLSX.")
    try:
        if extension in {"docx", "pptx", "xlsx"}:
            _validated_archive(data)
        if extension == "pdf":
            text = _pdf(data)
        elif extension == "docx":
            text = _docx(data)
        elif extension == "pptx":
            text = _pptx(data)
        elif extension == "xlsx":
            text = _xlsx(data)
        else:
            text = _decode_text(data)
            if len(text) > MAX_TEXT_CHARS:
                raise ExtractionError("This document contains too much text. Split it into files under 200,000 characters.")
            if extension == "json":
                text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
            elif extension == "csv":
                text = _csv(text)
            elif extension == "html":
                parser = _HTMLText()
                parser.feed(text)
                parser.close()
                text = "".join(parser.parts)
    except ExtractionError:
        raise
    except (json.JSONDecodeError, csv.Error) as exc:
        raise ExtractionError(f"This {extension.upper()} file is malformed. Correct its format and upload again.") from exc
    except (Exception,) as exc:
        # Third-party parsers use different exception types for malformed files.
        # Never return raw parser details, which can contain document contents.
        raise ExtractionError(f"Could not read this {extension.upper()} file. It may be corrupted or encrypted; export a fresh copy.") from exc

    text = unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " "))
    text = "\n".join(line.rstrip() for line in text.splitlines())
    text = re.sub(r"\n{4,}", "\n\n\n", text).strip()
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractionError("This document contains too much text. Split it into files under 200,000 characters.")
    if not text or not any(character.isalnum() for character in text):
        raise ExtractionError("No readable text was found. Upload a text-based document; images and scanned files need OCR first.")
    return text
