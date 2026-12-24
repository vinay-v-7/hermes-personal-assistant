"""Self-contained editable HTML for docdesk deliveries."""

from __future__ import annotations

import html
import json
import re
from typing import Any


MARKER_RE = re.compile(
    r"<!--\s*docdesk:(?P<doc_id>[a-zA-Z0-9_-]+):v(?P<version>\d+)\s*-->"
)


def editor_marker(doc_id: str, version: int) -> str:
    return f"<!-- docdesk:{doc_id}:v{version} -->"


def parse_editor_marker(text: str) -> tuple[str, int] | None:
    match = MARKER_RE.search(text or "")
    if not match:
        return None
    return match.group("doc_id"), int(match.group("version"))


def _para_class(text: str) -> str:
    stripped = (text or "").lstrip()
    if stripped.startswith("# "):
        return "h1"
    if stripped.startswith("## "):
        return "h2"
    if stripped.startswith("### "):
        return "h3"
    if stripped.startswith(("- ", "* ", "1. ", "> ")):
        return "list"
    return "body"


def render_editor_html(
    *,
    title: str,
    doc_id: str,
    version: int,
    slug: str,
    paragraphs: list[str],
    state: str = "draft",
) -> str:
    """Mobile-friendly editor: contenteditable markdown blocks, no external URLs."""
    marker = editor_marker(doc_id, version)
    blocks: list[str] = []
    for index, para in enumerate(paragraphs, start=1):
        klass = _para_class(para)
        blocks.append(
            '<div class="para" data-n="{n}">'
            '<span class="badge">¶{n}</span>'
            '<div class="edit {klass}" contenteditable="plaintext-only">{text}</div>'
            "</div>".format(
                n=index,
                klass=klass,
                text=html.escape(para, quote=False),
            )
        )
    paras_json = json.dumps(paragraphs, ensure_ascii=False)
    meta: dict[str, Any] = {
        "doc_id": doc_id,
        "version": version,
        "slug": slug,
        "title": title,
        "state": state,
        "marker": marker,
    }
    meta_json = json.dumps(meta, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(title or "Draft", quote=False)}</title>
<style>
:root {{
  --bg: #f7f4ef;
  --ink: #1c1917;
  --muted: #78716c;
  --line: #e7e5e4;
  --accent: #0f766e;
  --card: #ffffff;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  font-family: Georgia, "Times New Roman", serif;
  background: var(--bg);
  color: var(--ink);
  line-height: 1.5;
  padding: 12px 12px 96px;
}}
header {{
  margin-bottom: 16px;
}}
h1 {{
  font-size: 1.35rem;
  margin: 0 0 4px;
  font-weight: 700;
}}
.meta {{
  color: var(--muted);
  font-size: 0.85rem;
  font-family: system-ui, sans-serif;
}}
.para {{
  position: relative;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 8px;
  margin: 0 0 10px;
  padding: 10px 12px 10px 42px;
}}
.badge {{
  position: absolute;
  left: 8px;
  top: 10px;
  font-family: system-ui, sans-serif;
  font-size: 0.7rem;
  color: var(--muted);
}}
.edit {{
  min-height: 1.4em;
  outline: none;
  white-space: pre-wrap;
  word-break: break-word;
}}
.edit.h1 {{ font-size: 1.25rem; font-weight: 700; }}
.edit.h2 {{ font-size: 1.1rem; font-weight: 700; }}
.edit.h3 {{ font-size: 1.05rem; font-weight: 600; }}
.edit.list {{ font-family: system-ui, sans-serif; font-size: 0.95rem; }}
.toolbar {{
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  gap: 8px;
  padding: 10px 12px calc(10px + env(safe-area-inset-bottom));
  background: rgba(247, 244, 239, 0.96);
  border-top: 1px solid var(--line);
  font-family: system-ui, sans-serif;
}}
button {{
  flex: 1;
  border: 0;
  border-radius: 8px;
  padding: 12px 10px;
  font-size: 0.95rem;
  font-weight: 600;
  background: var(--accent);
  color: #fff;
}}
button.secondary {{
  background: #44403c;
}}
footer {{
  margin-top: 18px;
  color: var(--muted);
  font-family: system-ui, sans-serif;
  font-size: 0.85rem;
}}
.status {{
  min-height: 1.2em;
  margin-top: 8px;
  font-family: system-ui, sans-serif;
  font-size: 0.8rem;
  color: var(--accent);
}}
</style>
</head>
<body>
<header>
  <h1>{html.escape(title or "Draft", quote=False)}</h1>
  <div class="meta">v{version} · {html.escape(state, quote=False)} · {html.escape(doc_id, quote=False)}</div>
  <div class="status" id="status"></div>
</header>
<main id="paras">
{"".join(blocks)}
</main>
<footer>
Share the saved file back to this bot. The download starts with a marker so the bot matches the piece.
</footer>
<div class="toolbar">
  <button type="button" id="save">Save edited copy</button>
  <button type="button" class="secondary" id="copy">Copy all</button>
</div>
<script>
(function () {{
  var META = {meta_json};
  var ORIG = {paras_json};
  var KEY = "docdesk:" + META.doc_id + ":v" + META.version;
  var statusEl = document.getElementById("status");

  function setStatus(msg) {{
    statusEl.textContent = msg || "";
  }}

  function blocks() {{
    return Array.prototype.slice.call(document.querySelectorAll(".para .edit"));
  }}

  function collect() {{
    return blocks().map(function (el) {{ return (el.innerText || "").replace(/\\r\\n/g, "\\n"); }});
  }}

  function restore() {{
    try {{
      var raw = localStorage.getItem(KEY);
      if (!raw) return;
      var data = JSON.parse(raw);
      if (!data || !data.paras || data.paras.length !== ORIG.length) return;
      var els = blocks();
      data.paras.forEach(function (text, i) {{
        if (els[i]) els[i].innerText = text;
      }});
      setStatus("Restored unsaved edits");
    }} catch (e) {{}}
  }}

  function autosave() {{
    try {{
      localStorage.setItem(KEY, JSON.stringify({{ paras: collect() }}));
    }} catch (e) {{}}
  }}

  function toMarkdown(paras) {{
    return META.marker + "\\n\\n" + paras.join("\\n\\n") + "\\n";
  }}

  document.getElementById("save").addEventListener("click", function () {{
    var md = toMarkdown(collect());
    var blob = new Blob([md], {{ type: "text/markdown;charset=utf-8" }});
    var name = META.slug + "-v" + META.version + "-edited.md";
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () {{
      URL.revokeObjectURL(a.href);
      a.remove();
    }}, 500);
    setStatus("Saved " + name + ". Share it back to this bot.");
  }});

  document.getElementById("copy").addEventListener("click", function () {{
    var md = toMarkdown(collect());
    function ok() {{ setStatus("Copied."); }}
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(md).then(ok).catch(function () {{
        var ta = document.createElement("textarea");
        ta.value = md;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
        ok();
      }});
    }} else {{
      var ta = document.createElement("textarea");
      ta.value = md;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      ok();
    }}
  }});

  document.getElementById("paras").addEventListener("input", function () {{
    autosave();
  }});
  restore();
}})();
</script>
</body>
</html>
"""
