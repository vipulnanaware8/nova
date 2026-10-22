"""Files attached to a chat message.

Each provider says which kinds it can take natively (images, PDF, audio, video). Everything else
is turned into text: documents are read (PDF, Word, Excel, PowerPoint, OpenDocument, text/code),
and media the model can't take is described/transcribed by Gemini when a Gemini key is saved.
"""

from __future__ import annotations

import base64
import html
import io
import logging
import mimetypes
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("nova.attachments")

MAX_FILE_BYTES = 200 * 1024 * 1024  # bigger files are only mentioned by name
MAX_TEXT_CHARS = 60_000  # per file
INLINE_LIMIT = 15 * 1024 * 1024  # larger media goes through Gemini's Files API

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".heic", ".heif", ".tif", ".tiff"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".amr", ".aiff"}
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".m4v", ".3gp", ".mpeg", ".mpg", ".flv"}
OFFICE_EXT = {".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".docm", ".xlsm", ".pptm"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm", ".css", ".js", ".ts", ".tsx",
            ".jsx", ".py", ".java", ".kt", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".rb", ".php", ".swift",
            ".sql", ".sh", ".bat", ".ps1", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log", ".srt", ".vtt",
            ".rtf", ".tex", ".env", ".gradle", ".dart", ".lua", ".r", ".m", ".scss", ".vue", ".svelte", ".ipynb"}


@dataclass
class Attachment:
    path: Path
    name: str
    kind: str  # image | pdf | audio | video | document | text | other
    mime: str
    size: int
    _data: bytes | None = field(default=None, repr=False)

    @property
    def data(self) -> bytes:
        if self._data is None:
            self._data = self.path.read_bytes()
        return self._data

    @property
    def b64(self) -> str:
        return base64.b64encode(self.data).decode()


def load(path: str | Path) -> Attachment:
    p = Path(path)
    ext = p.suffix.lower()
    mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    if ext in IMAGE_EXT:
        kind = "image"
        mime = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".heic": "image/heic", ".heif": "image/heif"}.get(ext, mime)
    elif ext == ".pdf":
        kind, mime = "pdf", "application/pdf"
    elif ext in AUDIO_EXT:
        kind = "audio"
        mime = mime if mime.startswith("audio/") else "audio/" + ext.lstrip(".")
    elif ext in VIDEO_EXT:
        kind = "video"
        mime = mime if mime.startswith("video/") else "video/" + ext.lstrip(".")
    elif ext in OFFICE_EXT:
        kind = "document"
    elif ext in TEXT_EXT or mime.startswith("text/"):
        kind = "text"
    else:
        kind = "other"
    return Attachment(p, p.name, kind, mime, p.stat().st_size)


# ------------------------------------------------------------------ text extraction

def _xml_text(xml: str, para_tags: tuple[str, ...]) -> str:
    for tag in para_tags:
        xml = re.sub(rf"</{tag}>", "\n", xml)
    xml = re.sub(r"<(w:tab|text:tab)\s*/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return html.unescape(re.sub(r"\n{3,}", "\n\n", text)).strip()


def _num_key(name: str) -> int:
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _docx(z: zipfile.ZipFile) -> str:
    return _xml_text(z.read("word/document.xml").decode("utf-8", "replace"), ("w:p",))


def _pptx(z: zipfile.ZipFile) -> str:
    slides = sorted((n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)), key=_num_key)
    out = []
    for i, n in enumerate(slides, 1):
        out.append(f"--- Slide {i} ---\n" + _xml_text(z.read(n).decode("utf-8", "replace"), ("a:p",)))
    return "\n".join(out)


def _xlsx(z: zipfile.ZipFile) -> str:
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        xml = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        shared = [html.unescape(re.sub(r"<[^>]+>", "", si)) for si in re.findall(r"<si>(.*?)</si>", xml, re.S)]
    names = re.findall(r'<sheet [^>]*name="([^"]+)"', z.read("xl/workbook.xml").decode("utf-8", "replace"))
    sheets = sorted((n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n)), key=_num_key)
    out = []
    for i, n in enumerate(sheets):
        title = html.unescape(names[i]) if i < len(names) else f"Sheet{i + 1}"
        rows = []
        for row in re.findall(r"<row[^>]*>(.*?)</row>", z.read(n).decode("utf-8", "replace"), re.S)[:3000]:
            cells = []
            for attrs, body in re.findall(r"<c([^>]*?)(?:/>|>(.*?)</c>)", row, re.S):
                v = re.search(r"<v>(.*?)</v>", body or "", re.S)
                t = re.search(r'\bt="(\w+)"', attrs)
                if t and t.group(1) == "s" and v:
                    cells.append(shared[int(v.group(1))] if int(v.group(1)) < len(shared) else "")
                elif t and t.group(1) == "inlineStr":
                    cells.append(html.unescape(re.sub(r"<[^>]+>", "", body or "")))
                else:
                    cells.append(html.unescape(v.group(1)) if v else "")
            rows.append("\t".join(cells))
        out.append(f"--- Sheet: {title} ---\n" + "\n".join(rows))
    return "\n".join(out)


def _odf(z: zipfile.ZipFile) -> str:
    return _xml_text(z.read("content.xml").decode("utf-8", "replace"), ("text:p", "text:h", "table:table-row"))


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, 1):
        pages.append(f"--- Page {i} ---\n{(page.extract_text() or '').strip()}")
        if sum(len(p) for p in pages) > MAX_TEXT_CHARS:
            break
    return "\n".join(pages)


def _rtf(text: str) -> str:
    text = re.sub(r"\\par[d]?", "\n", text)
    text = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes.fromhex(m.group(1)).decode("latin-1"), text)
    text = re.sub(r"\\[a-z]+-?\d* ?|[{}]", "", text)
    return text.strip()


def extract_text(att: Attachment) -> str:
    """Readable text of a document/text file ('' if there is none)."""
    ext = att.path.suffix.lower()
    if att.kind == "pdf":
        text = _pdf_text(att.data)
    elif att.kind == "document":
        with zipfile.ZipFile(io.BytesIO(att.data)) as z:
            if ext.startswith(".doc"):
                text = _docx(z)
            elif ext.startswith(".ppt"):
                text = _pptx(z)
            elif ext.startswith(".xls"):
                text = _xlsx(z)
            else:
                text = _odf(z)
    elif att.kind == "text":
        raw = att.data
        text = raw.decode("utf-8-sig") if _is_utf8(raw) else raw.decode("cp1252", "replace")
        if ext == ".rtf":
            text = _rtf(text)
        elif ext == ".ipynb":
            text = _notebook(text)
    else:
        return ""
    if len(text) > MAX_TEXT_CHARS:
        text = text[:MAX_TEXT_CHARS] + f"\n[... cut: the file has {len(text):,} characters in total]"
    return text


def _is_utf8(raw: bytes) -> bool:
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _notebook(text: str) -> str:
    import json

    try:
        cells = json.loads(text).get("cells", [])
    except ValueError:
        return text
    return "\n\n".join(f"[{c.get('cell_type')}]\n" + "".join(c.get("source", [])) for c in cells)


# ------------------------------------------------------------------ media the model can't take

def describe_with_gemini(att: Attachment) -> str | None:
    """Describe an image / transcribe audio / summarise a video with Gemini, for models that can't."""
    from nova.core import aikeys

    key = aikeys.get_key("gemini")
    if not key:
        return None
    from google import genai
    from google.genai import types

    from nova.config import current

    ask = {"image": "Describe this image in detail, including any text in it (copy text exactly).",
           "audio": "Transcribe this audio word for word (keep the original language), then add a one-line summary.",
           "video": "Describe this video in detail: what happens, scene by scene, and transcribe any speech.",
           "pdf": "Give the full text of this PDF and describe any images or charts in it."}[att.kind]
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=180_000))  # videos take a while
        part = gemini_part(att, client)
        r = client.models.generate_content(model=current().gemini_model, contents=[part, ask])
        return (r.text or "").strip() or None
    except Exception as e:  # quota, network, unsupported format...
        log.warning("Gemini couldn't read %s: %s", att.name, e)
        return None


def gemini_part(att: Attachment, client=None):
    """A Gemini content part for the file: inline when small, otherwise uploaded via the Files API."""
    from google.genai import types

    if att.size <= INLINE_LIMIT or client is None:
        return types.Part.from_bytes(data=att.data, mime_type=att.mime)
    import time

    f = client.files.upload(file=str(att.path), config={"mime_type": att.mime})
    for _ in range(90):  # videos need processing before use
        if getattr(f.state, "name", str(f.state)) != "PROCESSING":
            break
        time.sleep(2)
        f = client.files.get(name=f.name)
    return types.Part.from_uri(file_uri=f.uri, mime_type=att.mime)


# ------------------------------------------------------------------ for a provider

def prepare(caps: set[str], files: list[Attachment]) -> tuple[list[Attachment], str]:
    """Split attachments into ones the provider takes natively and a text block for the rest."""
    native, blocks = [], []
    for att in files:
        if att.size > MAX_FILE_BYTES:
            blocks.append(_block(att, f"(File too large to read: {att.size / 1e6:.0f} MB.)"))
            continue
        if att.kind in caps:
            native.append(att)
            continue
        try:
            text = extract_text(att)
        except Exception as e:
            log.warning("couldn't read %s: %s", att.name, e)
            text = ""
        if not text and att.kind in ("image", "audio", "video", "pdf"):
            text = describe_with_gemini(att) or ""
            if text:
                text = "(Described by Gemini because the current AI model can't open this file type.)\n" + text
        if not text:
            text = {"image": "(The current AI model can't see images and no Gemini key is saved to describe it.)",
                    "audio": "(The current AI model can't listen to audio and no Gemini key is saved to transcribe it.)",
                    "video": "(The current AI model can't watch videos and no Gemini key is saved to describe it.)",
                    }.get(att.kind, "(Binary file: its contents can't be read as text. Only the name and size are known.)")
        blocks.append(_block(att, text))
    note = ("The user attached these files:\n" + "\n".join(blocks)) if blocks else ""
    if native:
        listed = ", ".join(f"{a.name} ({a.kind})" for a in native)
        note = (note + "\n" if note else "") + f"Also attached (included directly): {listed}"
    return native, note


def _block(att: Attachment, body: str) -> str:
    return f'<file name="{att.name}" type="{att.kind}" size="{att.size:,} bytes" path="{att.path}">\n{body}\n</file>'


def image_for_upload(att: Attachment, max_side: int = 2048, max_bytes: int = 4_500_000) -> tuple[bytes, str]:
    """Image bytes + mime small enough for APIs with image limits (Claude 5 MB, data URLs)."""
    if att.size <= max_bytes and att.mime in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        return att.data, att.mime
    from PIL import Image

    img = Image.open(io.BytesIO(att.data))
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue(), "image/jpeg"
