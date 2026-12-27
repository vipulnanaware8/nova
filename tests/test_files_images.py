"""Attachments of any type in chat, and picture generation."""

from __future__ import annotations

import base64
import io
import zipfile

import pytest

from nova.config import Settings
from nova.core import aikeys, attachments
from nova.core.tools import ToolResult


# ---------------------------------------------------------------- sample files

def _zip(path, files: dict[str, str]):
    with zipfile.ZipFile(path, "w") as z:
        for name, body in files.items():
            z.writestr(name, body)
    return path


def make_docx(path):
    return _zip(path, {"word/document.xml":
                       '<w:document><w:body><w:p><w:r><w:t>Hello &amp; welcome</w:t></w:r></w:p>'
                       '<w:p><w:r><w:t>Second</w:t></w:r><w:r><w:tab/><w:t>para</w:t></w:r></w:p></w:body></w:document>'})


def make_xlsx(path):
    return _zip(path, {
        "xl/workbook.xml": '<workbook><sheets><sheet name="Sales" sheetId="1"/><sheet name="Notes" sheetId="2"/></sheets></workbook>',
        "xl/sharedStrings.xml": "<sst><si><t>Item</t></si><si><t>Price</t></si><si><t>Tea</t></si></sst>",
        "xl/worksheets/sheet1.xml": '<worksheet><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                                    '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>12.5</v></c></row></sheetData></worksheet>',
        "xl/worksheets/sheet2.xml": '<worksheet><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>ok</t></is></c></row></sheetData></worksheet>',
    })


def make_pptx(path):
    return _zip(path, {
        "ppt/slides/slide1.xml": "<p:sld><a:p><a:r><a:t>Title slide</a:t></a:r></a:p></p:sld>",
        "ppt/slides/slide10.xml": "<p:sld><a:p><a:r><a:t>Last</a:t></a:r></a:p></p:sld>",
        "ppt/slides/slide2.xml": "<p:sld><a:p><a:r><a:t>Middle</a:t></a:r></a:p></p:sld>",
    })


def make_pdf(path, text="Invoice total 4200"):
    content = f"BT /F1 24 Tf 72 700 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>stream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + o + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer << /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref))
    path.write_bytes(out.getvalue())
    return path


PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


# ---------------------------------------------------------------- reading files

def test_kinds(tmp_path):
    for name, kind in [("a.PNG", "image"), ("b.pdf", "pdf"), ("c.mp3", "audio"), ("d.mp4", "video"),
                       ("e.docx", "document"), ("f.py", "text"), ("g.csv", "text"), ("h.exe", "other")]:
        (tmp_path / name).write_bytes(b"x")
        assert attachments.load(tmp_path / name).kind == kind, name


def test_word_excel_powerpoint_pdf_text(tmp_path):
    doc = attachments.extract_text(attachments.load(make_docx(tmp_path / "a.docx")))
    assert "Hello & welcome" in doc and "Second\tpara" in doc
    xls = attachments.extract_text(attachments.load(make_xlsx(tmp_path / "b.xlsx")))
    assert "--- Sheet: Sales ---\nItem\tPrice\nTea\t12.5" in xls and "--- Sheet: Notes ---\nok" in xls
    ppt = attachments.extract_text(attachments.load(make_pptx(tmp_path / "c.pptx")))
    assert ppt.index("Title slide") < ppt.index("Middle") < ppt.index("Last")  # slide10 after slide2
    pdf = attachments.extract_text(attachments.load(make_pdf(tmp_path / "d.pdf")))
    assert "Invoice total 4200" in pdf


def test_text_encodings_and_cut(tmp_path):
    (tmp_path / "u.txt").write_text("नमस्ते Nova", encoding="utf-8")
    (tmp_path / "w.txt").write_bytes("café".encode("cp1252"))
    (tmp_path / "big.log").write_text("x" * (attachments.MAX_TEXT_CHARS + 50))
    assert attachments.extract_text(attachments.load(tmp_path / "u.txt")) == "नमस्ते Nova"
    assert attachments.extract_text(attachments.load(tmp_path / "w.txt")) == "café"
    assert "[... cut" in attachments.extract_text(attachments.load(tmp_path / "big.log"))


def test_prepare_native_vs_text(tmp_path, monkeypatch):
    monkeypatch.setattr(attachments, "describe_with_gemini", lambda a: None)
    (tmp_path / "p.png").write_bytes(PNG)
    (tmp_path / "s.mp3").write_bytes(b"ID3")
    (tmp_path / "x.bin").write_bytes(b"\x00\x01")
    files = [attachments.load(p) for p in (tmp_path / "p.png", make_docx(tmp_path / "d.docx"),
                                            tmp_path / "s.mp3", tmp_path / "x.bin")]
    native, note = attachments.prepare({"image"}, files)
    assert [a.name for a in native] == ["p.png"]
    assert "Hello & welcome" in note and "can't listen to audio" in note and "Binary file" in note
    assert "p.png (image)" in note


def test_media_described_by_gemini_for_other_models(tmp_path, monkeypatch):
    monkeypatch.setattr(attachments, "describe_with_gemini", lambda a: "A man says hello.")
    (tmp_path / "s.mp3").write_bytes(b"ID3")
    _, note = attachments.prepare(set(), [attachments.load(tmp_path / "s.mp3")])
    assert "A man says hello." in note and "Described by Gemini" in note


# ---------------------------------------------------------------- providers get the files

def test_claude_gets_image_and_pdf_blocks(tmp_path):
    from nova.core.providers.claude import ClaudeProvider

    (tmp_path / "p.png").write_bytes(PNG)
    p = ClaudeProvider(Settings(), "sk-ant-x", lambda: None)
    p.add_user("what is this", [attachments.load(tmp_path / "p.png"), attachments.load(make_pdf(tmp_path / "i.pdf"))])
    blocks = p.messages[0]["content"]
    assert [b["type"] for b in blocks] == ["image", "document", "text"]
    assert blocks[1]["source"]["media_type"] == "application/pdf"
    assert blocks[2]["text"].startswith("what is this")


def test_gemini_gets_inline_parts(tmp_path):
    from nova.core.providers.gemini import GeminiProvider

    (tmp_path / "s.mp3").write_bytes(b"ID3abc")
    p = GeminiProvider(Settings(), "AIza-test", lambda: None)
    p.add_user("summarise", [attachments.load(tmp_path / "s.mp3"), attachments.load(make_xlsx(tmp_path / "b.xlsx"))])
    parts = p.contents[0].parts
    assert parts[0].inline_data.mime_type.startswith("audio/")
    assert "Item\tPrice" in parts[-1].text  # spreadsheet read as text


def test_openai_style_vision_and_text_only(tmp_path, monkeypatch):
    from nova.core.providers.openai_compat import OpenAICompatProvider

    monkeypatch.setattr(attachments, "describe_with_gemini", lambda a: None)
    (tmp_path / "p.png").write_bytes(PNG)
    img = attachments.load(tmp_path / "p.png")
    vis = OpenAICompatProvider(Settings(), "k", spec=aikeys.SPECS["openai"])
    vis.add_user("look", [img])
    content = vis.messages[0]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    blind = OpenAICompatProvider(Settings(), "k", spec=aikeys.SPECS["groq"])
    blind.add_user("look", [img])
    assert isinstance(blind.messages[0]["content"], str) and "can't see images" in blind.messages[0]["content"]


def test_assistant_passes_attachments_and_skips_instant_commands(tmp_path, monkeypatch):
    from nova.core import assistant as assistant_mod
    from nova.core.actionlog import ActionLog
    from nova.core.providers.base import Step

    got = {}

    class P:
        name, model_override = "gemini", None
        supports_web_search = supports_computer_use = False

        def __init__(self):
            self.msgs = []

        def reset(self):
            self.msgs = []

        @property
        def is_empty(self):
            return not self.msgs

        def add_user(self, text, attachments=None):
            self.msgs.append(text)
            got["atts"] = attachments

        def step(self, system, tools, computer=False):
            return Step(text="It's a spreadsheet.")

        def add_tool_results(self, r):
            pass

    monkeypatch.setattr(assistant_mod, "create_provider", lambda *a, **k: P())
    s = Settings()
    a = assistant_mod.Assistant(s, ActionLog(tmp_path / "a.db"), "k", lambda q: True, lambda *x: None)
    path = make_xlsx(tmp_path / "b.xlsx")
    assert a.handle("volume up", attachments=[str(path)]) == "It's a spreadsheet."  # not the instant command
    assert [x.name for x in got["atts"]] == ["b.xlsx"]
    a.reset()
    assert a.handle("", attachments=[str(path)]) == "It's a spreadsheet."  # file only, no text


# ---------------------------------------------------------------- pictures

@pytest.fixture
def pics(tmp_path, monkeypatch):
    from nova.agents import images

    monkeypatch.setattr(images, "pictures_dir", lambda: tmp_path)
    return images


class Resp:
    def __init__(self, status=200, data=None, content=b"", ctype="application/json"):
        self.status_code, self._data, self.content = status, data or {}, content
        self.headers = {"content-type": ctype}
        self.text = str(data)

    def json(self):
        return self._data


def _settings(keys):
    s = Settings()
    s.save = lambda: None
    s.ai_keys = [{"provider": p, "model": ""} for p in keys]
    return s


def test_image_tries_keys_in_order_then_free(pics, monkeypatch):
    monkeypatch.setattr(aikeys, "get_key", lambda p: {"gemini": "AIza", "nvidia": "nvapi"}.get(p))
    calls = []

    def post(url, **k):
        calls.append(url)
        if "nvidia" in url:
            return Resp(402, {"error": "no credits"})
        return Resp(429, {"error": "quota"})  # gemini free tier: 0 image quota

    monkeypatch.setattr(pics.requests, "post", post)
    monkeypatch.setattr(pics.requests, "get", lambda url, **k: Resp(200, content=PNG, ctype="image/png"))
    path, service = pics.create("a red fox", settings=_settings(["nvidia", "gemini"]))
    assert service == "Pollinations (free)" and path.suffix == ".png" and path.read_bytes() == PNG
    assert "nvidia" in calls[0] and all("generativelanguage" in c for c in calls[1:])


def test_image_from_openai_b64(pics, monkeypatch):
    monkeypatch.setattr(aikeys, "get_key", lambda p: "sk-proj-x" if p == "openai" else None)
    monkeypatch.setattr(pics.requests, "post",
                        lambda url, **k: Resp(200, {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}))
    path, service = pics.create("logo", "landscape", settings=_settings(["openai"]))
    assert service == "OpenAI (ChatGPT)" and path.read_bytes() == PNG and "logo" in path.name


def test_gemini_image_part(pics, monkeypatch):
    monkeypatch.setattr(aikeys, "get_key", lambda p: "AIza" if p == "gemini" else None)
    body = {"candidates": [{"content": {"parts": [{"text": "here"},
                                                  {"inlineData": {"mimeType": "image/png",
                                                                  "data": base64.b64encode(PNG).decode()}}]}}]}
    monkeypatch.setattr(pics.requests, "post", lambda url, **k: Resp(200, body))
    path, service = pics.create("cat", settings=_settings(["gemini"]))
    assert service == "Gemini (Google)" and path.read_bytes() == PNG


def test_no_service_works(pics, monkeypatch):
    monkeypatch.setattr(aikeys, "get_key", lambda p: None)
    s = _settings([])
    s.image_free_fallback = False
    with pytest.raises(pics.ImageError):
        pics.create("cat", settings=s)


def test_non_image_reply_rejected(pics):
    with pytest.raises(pics.ImageError):
        pics.image_ext(b"<html>error</html>")


def test_tool_reports_file_and_assistant_emits_it(tmp_path, monkeypatch, pics):
    from nova.core import assistant as assistant_mod
    from nova.core.actionlog import ActionLog
    from nova.core.providers.base import ToolCall

    monkeypatch.setattr(pics, "create", lambda prompt, shape="square": (tmp_path / "x.png", "Test"))
    events = []
    a = assistant_mod.Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True,
                                lambda k, d: events.append((k, d)))
    out = a._execute(ToolCall("1", "generate_image", {"prompt": "fox"}))
    assert isinstance(out, ToolResult) and out.files == [str(tmp_path / "x.png")]
    assert ("file", {"path": str(tmp_path / "x.png"), "tool": "generate_image"}) in events


def test_gemini_stall_retries_instead_of_hanging(monkeypatch):
    """Regression: Gemini's client had no timeout, so a stalled reply hung Nova forever."""
    import httpx2

    from nova.core.providers import gemini

    p = gemini.GeminiProvider(Settings(), "AIza-test", lambda: None)
    assert p.client._api_client._http_options.timeout == gemini.REQUEST_TIMEOUT_MS
    # google-genai 3 defaults to v1, which has no "-latest" models and no live voice
    assert p.client._api_client._http_options.api_version == "v1beta"
    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    calls = []

    def fake(model, contents, config):
        calls.append(model)
        if len(calls) == 1:
            raise httpx2.ReadTimeout("stalled")
        return type("R", (), {"usage_metadata": None})()

    monkeypatch.setattr(p.client.models, "generate_content", fake)
    assert p._generate(None) is not None and len(calls) == 2


def test_nvidia_flux_sizes_and_sd3_backup(pics, monkeypatch):
    sent = []

    def post(url, json=None, **k):
        sent.append((url, json))
        if "flux" in url:
            return Resp(404, {"detail": "not found"})
        return Resp(200, {"image": base64.b64encode(PNG).decode()})

    monkeypatch.setattr(pics.requests, "post", post)
    assert pics._nvidia("nvapi-x", "tall cat", 832, 1216) == PNG
    assert [u.rsplit("/", 1)[1] for u, _ in sent] == ["flux.1-dev", "flux.1-schnell", "stable-diffusion-3-medium"]
    assert (sent[0][1]["width"], sent[0][1]["height"]) == (768, 1344) and sent[0][1]["steps"] == 30
    assert sent[2][1]["aspect_ratio"] == "9:16"


def test_nvidia_prefers_flux_dev(pics, monkeypatch):
    sent = []
    monkeypatch.setattr(pics.requests, "post", lambda url, json=None, **k: (sent.append(url), Resp(200, {"image": base64.b64encode(PNG).decode()}))[1])
    assert pics._nvidia("nvapi-x", "cat", 1024, 1024) == PNG and sent[0].endswith("flux.1-dev") and len(sent) == 1


def test_failure_suggests_free_nvidia_key(pics, monkeypatch):
    s = _settings([])
    s.image_free_fallback = False
    monkeypatch.setattr(aikeys, "get_key", lambda p: None)
    monkeypatch.setattr("nova.config.current", lambda: s)
    out = pics.generate_image("cat")
    assert not out.ok and "build.nvidia.com" in out.text


def test_enhance_prompt_expands_short_requests(monkeypatch):
    from types import SimpleNamespace

    from nova.agents import images as img

    monkeypatch.setattr(img.requests, "post", lambda url, **k: SimpleNamespace(json=lambda: {"candidates": [{"content": {
        "parts": [{"text": "A fluffy orange cat on a beige sofa, golden-hour light, 50mm photo, highly detailed"}]}}]}))
    monkeypatch.setattr("nova.secrets.get_gemini_key", lambda: "AIza-test")
    assert img.enhance_prompt("a cat on a sofa").startswith("A fluffy orange cat")
    long = "x " * 200
    assert img.enhance_prompt(long) == long  # already detailed: kept
    monkeypatch.setattr("nova.secrets.get_gemini_key", lambda: None)
    assert img.enhance_prompt("a cat") == "a cat"  # no key: unchanged
