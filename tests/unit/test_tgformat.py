from lib.tgformat import esc, header, item, split_html, strip_tags


def test_esc_and_header():
    assert "&amp;" in esc("a & b")
    assert header("Tasks") == "<b><u>Tasks</u></b>"


def test_item_uses_nbsp_indent():
    text = item("Call the bank", ["Due Fri", "personal"])
    assert text.startswith("• Call the bank")
    assert "\u00a0\u00a0\u00a0◦ Due Fri" in text


def test_split_html_keeps_tags_intact():
    chunk = header("A") + "\n" + item("one") + "\n"
    long = chunk * 200
    parts = split_html(long, limit=500)
    assert all(len(part) <= 500 for part in parts)
    assert all(part.count("<b>") == part.count("</b>") for part in parts)
    assert all(part.count("<u>") == part.count("</u>") for part in parts)
    assert "\n".join(parts) == long.rstrip("\n") or "\n".join(parts) == long


def test_strip_tags():
    assert strip_tags("<b><u>Hi</u></b> there") == "Hi there"
