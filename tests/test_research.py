"""Deep Research: plan → search → read pages → cited report saved as Markdown + Word."""

from __future__ import annotations

from nova.core import research


def test_parse_queries_json_and_fallback():
    assert research.parse_queries('["ev scooters india", "ather vs ola"]', "EV scooters")[:1] == ["EV scooters"]
    assert "ather vs ola" in research.parse_queries('Sure: ["ev scooters india", "ather vs ola"]', "x")
    lines = research.parse_queries("1. best ev scooter 2026\n2. \"ola s1 review\"", "ev")
    assert "best ev scooter 2026" in lines and "ola s1 review" in lines


def test_gather_round_robin_dedupes_and_reads_pages(monkeypatch):
    results = {
        "a": [{"title": "A1", "url": "https://x.com/1", "snippet": "s1"}, {"title": "A2", "url": "https://x.com/2", "snippet": "s2"}],
        "b": [{"title": "B1", "url": "https://x.com/1?utm=1", "snippet": "dup"}, {"title": "B2", "url": "https://y.com/", "snippet": "s3"}],
    }
    monkeypatch.setattr(research.live, "search", lambda q, limit=5: results[q])
    monkeypatch.setattr(research, "page_text", lambda url: "long text " * 50 if "x.com/1" in url else "")
    out = research.gather(["a", "b"])
    assert [s["title"] for s in out] == ["A1", "A2", "B2"]  # x.com/1 twice -> once
    assert out[0]["text"].startswith("long text") and out[1]["text"] == "s2"  # unreadable page -> snippet


def test_save_word_and_markdown(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "research_dir", lambda: tmp_path / "Nova Research")
    md = research.finish_markdown(
        "# EV report\n\n**Short summary [1].**\n\n## Options\n\n| Model | Price |\n|---|---|\n| Ather | ₹1.4 lakh [1] |\n\n"
        "- point one\n1. first\n", [{"title": "Src", "url": "https://s.com", "text": "t"}])
    md_path, docx_path = research.save("EV under 1.5 lakh?", md)
    assert md_path.name.startswith("EV under 1.5 lakh ") and md_path.suffix == ".md" and docx_path.suffix == ".docx"
    assert "## Sources\n1. [Src](https://s.com)" in md_path.read_text(encoding="utf-8")
    import docx

    d = docx.Document(str(docx_path))
    assert d.tables[0].cell(1, 0).text == "Ather" and any(p.text == "EV report" for p in d.paragraphs)


def test_run_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr(research, "research_dir", lambda: tmp_path)
    monkeypatch.setattr(research, "gather", lambda q, progress=None: [{"title": "S", "url": "https://s", "text": "facts"}])
    calls = []

    def ask(system, prompt):
        calls.append(system)
        return '["q1", "q2"]' if system == research.PLAN_SYSTEM else "# Title\n\n**The answer is 42 [1].**\n\n## Conclusion\nDone."
    out = research.run("meaning of life", ask)
    assert out["summary"] == "The answer is 42 [1]." and out["sources"] == 1 and out["docx"].endswith(".docx")
    assert calls == [research.PLAN_SYSTEM, research.WRITE_SYSTEM] and out["queries"][0] == "meaning of life"
