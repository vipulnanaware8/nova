"""Website (web/public/index.html) checks that run its JavaScript with node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parent.parent / "web" / "public" / "index.html"


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_pictures_only_when_asked():
    # regression: the picture tool was always offered, so normal questions got a photo instead of text
    src = PAGE.read_text(encoding="utf-8")
    code = src[src.index("const IMAGE_WORDS"):src.index("// Google Search grounding")]
    assert "\x08" not in code
    cases = {
        "What is the weather in Pune?": False, "Tell me about the Taj Mahal": False,
        "How does a photo camera work?": False, "Who is Virat Kohli": False, "Show my photos folder size": False,
        "draw a cat": True, "Make a logo for my shop": True, "ek sunset ki photo banao": True,
        "Generate an image of a red car": True,
    }
    script = code + f"\nconst c = {json.dumps(list(cases))};\nconsole.log(JSON.stringify(c.map(wantsImage)));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    assert dict(zip(cases, json.loads(out.stdout))) == cases
    assert "allowImage ? IMAGE_TOOL.functionDeclarations : []" in src  # the tool isn't sent unless asked


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_news_questions_get_live_headlines():
    # regression: "Top news in India today" got "Sorry, I didn't get an answer" (Google Search grounding has no
    # free quota) -> news questions now fetch Google News headlines through rss2json
    src = PAGE.read_text(encoding="utf-8")
    code = src[src.index("const NEWS_WORDS"):src.index("async function fetchNews")]
    assert "\x08" not in code
    cases = ["Top news in India today", "cricket news", "aaj ki khabar", "आज की खबरें", "What is 12 times 7?",
             "newspaper subscription price", "latest news about ISRO launch"]
    script = code + f"\nconsole.log(JSON.stringify({json.dumps(cases)}.map((t) => [wantsNews(t), newsFeedUrl(t)])));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    got = dict(zip(cases, json.loads(out.stdout)))
    assert [got[c][0] for c in cases] == [True, True, True, True, False, False, True]
    assert got["Top news in India today"][1] == "https://news.google.com/rss?hl=en-IN&gl=IN&ceid=IN:en"
    assert got["cricket news"][1].startswith("https://news.google.com/rss/search?q=cricket&")
    assert "q=isro%20launch&" in got["latest news about ISRO launch"][1]
    assert "hl=hi" in got["आज की खबरें"][1]
    assert "wantsNews(text)" in src and "news.sources" in src


def test_website_has_live_tools_memory_and_a_tool_loop():
    # regression: the website could only chat - no weather, facts, memory or past-chat search
    src = PAGE.read_text(encoding="utf-8")
    for name in ("get_weather", "get_news", "search_web", "search_wikipedia", "remember", "forget_memory", "search_past_chats"):
        assert f'name: "{name}"' in src and f'case "{name}"' in src
    assert "api.open-meteo.com" in src and "origin=*" in src  # both allow browser (CORS) calls
    assert "functionResponse" in src and "round < 5" in src
    assert "${memoryBlock()}" in src
    assert "let searchOff = true;" in src  # grounding has 0 free quota: don't burn a 429 on every message
    assert "r.jina.ai/https://html.duckduckgo.com/html/" in src and "uddg=" in src  # web search that a browser may call
    assert "++searchCount > 3" in src


def test_play_policy_pages_and_controls():
    # Google Play: AI answers can be reported, accounts can be deleted in-app and on the web, privacy policy online
    src = PAGE.read_text(encoding="utf-8")
    assert 'data-report="${i}"' in src and "mailto:" in src
    assert 'id="b-delete"' in src and "fa.deleteUser(user)" in src and "auth/requires-recent-login" in src
    assert 'href="privacy.html"' in src
    web = PAGE.parent
    privacy = (web / "privacy.html").read_text(encoding="utf-8")
    assert "[DATE]" not in privacy and "[YOUR SUPPORT EMAIL]" not in privacy
    for service in ("Firebase Authentication", "Firebase AI Logic", "Open-Meteo", "Play Integrity", "delete-account.html"):
        assert service in privacy
    delete = (web / "delete-account.html").read_text(encoding="utf-8")
    assert "deleteUser(user)" in delete and "Delete my account and data" in delete


def test_phone_app_play_policy_code():
    root = PAGE.parents[2] / "mobile"
    assistant = (root / "src" / "Assistant.tsx").read_text(encoding="utf-8")
    assert "reportUrl(item.text)" in assistant and "deleteFirebaseAccount" in assistant and "wipeData" in assistant
    kt = root / "modules" / "nova-phone" / "android" / "src" / "main" / "java" / "expo" / "modules" / "novaphone"
    tools = (kt / "PhoneTools.kt").read_text(encoding="utf-8")
    assert '"gmail_search", "gmail_read", "gmail_send"' in tools and "PhoneTools.declarations(ctx)" in (kt / "NovaBrain.kt").read_text(encoding="utf-8")
    assert "X-Firebase-AppCheck" in (kt / "Gemini.kt").read_text(encoding="utf-8")
    assert "PlayIntegrityAppCheckProviderFactory" in (kt / "AppCheck.kt").read_text(encoding="utf-8")


def test_canvas_editor():
    # ChatGPT-style canvas: long writing/code goes to an editable side panel that Nova can revise
    src = PAGE.read_text(encoding="utf-8")
    for needle in ('id="canvas"', 'id="cv-body"', 'name: "open_canvas"', 'name: "update_canvas"', 'case "open_canvas"',
                   "current.canvas.content.slice(0, 30000)", "!current.canvas && !CANVAS_WORDS.test(text)", "font-family: inherit"):
        assert needle in src, needle


def test_play_listing_matches_the_play_build():
    # the listing described a PC companion app that needed Windows; Nova is a standalone assistant now, and
    # the Play build has no SMS / calls / Gmail - promising them in the listing gets the release rejected
    listing = (PAGE.parents[2] / "store" / "listing.md").read_text(encoding="utf-8")
    assert "<your support email>" not in listing and "<public URL" not in listing
    assert "privacy.html" in listing and "delete-account.html" in listing
    name = listing.split("## App name (max 30 characters)")[1].split("##")[0].strip()
    short = listing.split("## Short description (max 80 characters)")[1].split("##")[0].strip()
    full = listing.split("## Full description (max 4000 characters)")[1].split("## Category")[0].strip()
    assert len(name) <= 30 and len(short) <= 80 and len(full) <= 4000
    english = full.lower()
    for promise in ("send an sms", "send sms", "make a call", "read your email", "gmail", "reply to email"):
        assert promise not in english, f"the Play build can't do this: {promise}"
    assert "hey nova" in english and "optional" in english  # the PC is a bonus, not a requirement


def test_local_phone_build_reapplies_signing_after_prebuild():
    # regression: `expo prebuild --clean` regenerates android/ and wipes the release signing config, so the
    # build quietly shipped debug-signed output; the build script now patches it back every time
    src = (PAGE.parents[2] / "tools" / "build_phone_local.py").read_text(encoding="utf-8")
    assert "def prebuild(" in src and "NOVA_KS_PATH" in src
    assert "signingConfig signingConfigs.release" in src and "repository.max.retries" in src
    # regression: a prebuild wiped the arm64-only setting and the APK doubled to 127 MB
    assert "reactNativeArchitectures=arm64-v8a" in src
    assert 'os.environ.get("NOVA_FLAVOR", "full")' in src  # play builds need the flavour at prebuild time


def test_phone_app_has_chatgpt_style_chat_features():
    # owner: "like all features from Gemini and ChatGPT" - streaming answers, markdown, a chat list and
    # per-message actions were the gaps
    root = PAGE.parents[2] / "mobile"
    kt = root / "modules" / "nova-phone" / "android" / "src" / "main" / "java" / "expo" / "modules" / "novaphone"
    gemini = (kt / "Gemini.kt").read_text(encoding="utf-8")
    assert "streamGenerateContent?alt=sse" in gemini and "fun generateStreaming" in gemini
    assert "onChunk(piece)" in gemini
    brain = (kt / "NovaBrain.kt").read_text(encoding="utf-8")
    assert "Gemini.generateStreaming(key, body) { piece -> ui.chunk(piece) }" in brain
    assert 'AppBridge.emit("chunk", text)' in brain
    assert '"copyText"' in (kt / "NovaPhoneModule.kt").read_text(encoding="utf-8")

    assistant = (root / "src" / "Assistant.tsx").read_text(encoding="utf-8")
    for needle in ("case 'chunk'", "addChunk", "const finish", "const retry", "const stop", "const copy",
                   "Share.share", "openChat", "deleteChat", "titleFor(c)", "<Markdown text={item.text} />"):
        assert needle in assistant, needle
    assert "TypingText" not in assistant  # streaming replaces the fake typing animation
    types = (root / "modules" / "nova-phone" / "src" / "NovaPhone.types.ts").read_text(encoding="utf-8")
    assert "'chunk'" in types


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_phone_markdown_renderer(tmp_path):
    # the renderer is hand-written (no new npm package): check it splits real answers correctly
    src = (PAGE.parents[2] / "mobile" / "src" / "markdown.tsx").read_text(encoding="utf-8")
    body = src[src.index("const FENCE"):src.index("function Inline")]
    body = body.replace("export function", "function")
    script = body + r"""
const answer = [
  '# Title', '', 'Some **bold** and `code` and [a link](https://x.com).', '',
  '- one', '- two', '1. first', '', '| a | b |', '|---|---|', '| 1 | 2 |', '',
  '```js', 'const x = 1;', '```', '> quoted',
].join('\n');
const blocks = parseBlocks(answer);
const spans = parseSpans('Some **bold** and `code` and [a link](https://x.com).');
console.log(JSON.stringify({
  kinds: blocks.map((b) => b.kind),
  table: blocks.find((b) => b.kind === 'table').rows,
  code: blocks.find((b) => b.kind === 'code'),
  bold: spans.filter((s) => s.bold).map((s) => s.text),
  codeSpan: spans.filter((s) => s.code).map((s) => s.text),
  link: spans.filter((s) => s.href).map((s) => [s.text, s.href]),
}));
"""
    # the snippet still has TypeScript types; node strips those from a .ts file, not from `node -e`
    f = tmp_path / "markdown.ts"
    f.write_text(script, encoding="utf-8")
    out = subprocess.run(["node", str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout)
    assert got["kinds"] == ["h", "p", "li", "li", "li", "table", "code", "quote"]
    assert got["table"] == [["a", "b"], ["1", "2"]]
    assert got["code"] == {"kind": "code", "text": "const x = 1;", "lang": "js"}
    assert got["bold"] == ["bold"] and got["codeSpan"] == ["code"]
    assert got["link"] == [["a link", "https://x.com"]]
