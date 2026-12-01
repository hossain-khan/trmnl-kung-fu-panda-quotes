#!/usr/bin/env python3
"""
Render TRMNL Liquid templates to PNG previews for regression checking.

Generates 16 PNGs in assets/demo/:
- TRMNL OG Landscape (800x480, 1-bit):        preview-{layout}.png
- TRMNL OG Portrait (480x800, 1-bit):         preview-og-portrait-{layout}.png
- TRMNL-X Landscape (1040x780, 4-bit):        preview-trmnl-x-landscape-{layout}.png
- TRMNL-X Portrait (780x1040, 4-bit):         preview-trmnl-x-portrait-{layout}.png

Usage:
  python3 generate_previews.py
"""

from __future__ import annotations

import functools
import http.server
import json
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATES_DIR = ROOT / "src"
DEMO_DIR = ROOT / "assets" / "demo"

LAYOUTS = [
    ("full", "full.liquid", "view--full", None),
    ("half-horizontal", "half_horizontal.liquid", "view--half_horizontal", "mashup mashup--1Tx1B"),
    ("half-vertical", "half_vertical.liquid", "view--half_vertical", "mashup mashup--1Lx1R"),
    ("quadrant", "quadrant.liquid", "view--quadrant", "mashup mashup--2x2"),
]

PROFILES = [
    {
        "name": "og-landscape",
        "prefix": "preview",
        "viewport": (800, 480),
        "screen_classes": "screen screen--og_png screen--md screen--1bit screen--density-1x",
        "css_vars": "--screen-w: 800px; --screen-h: 480px; --pixel-ratio: 1.0; --dither-pixel-ratio: 1.0; --device-ui-scale: 1.0; --gap-scale: 1.0;",
        "colors": 2,
    },
    {
        "name": "og-portrait",
        "prefix": "preview-og-portrait",
        "viewport": (480, 800),
        "screen_classes": "screen screen--og_png screen--md screen--1bit screen--density-1x screen--portrait",
        "css_vars": "--screen-w: 480px; --screen-h: 800px; --pixel-ratio: 1.0; --dither-pixel-ratio: 1.0; --device-ui-scale: 1.0; --gap-scale: 1.0;",
        "colors": 2,
    },
    {
        "name": "trmnl-x-landscape",
        "prefix": "preview-trmnl-x-landscape",
        "viewport": (1040, 780),
        "screen_classes": "screen screen--v2 screen--lg screen--4bit screen--density-2x",
        "css_vars": "--screen-w: 1040px; --screen-h: 780px; --pixel-ratio: 1.8; --dither-pixel-ratio: 2.0; --device-ui-scale: 1.0; --gap-scale: 1.0;",
        "colors": 16,
    },
    {
        "name": "trmnl-x-portrait",
        "prefix": "preview-trmnl-x-portrait",
        "viewport": (780, 1040),
        "screen_classes": "screen screen--v2 screen--lg screen--4bit screen--density-2x screen--portrait",
        "css_vars": "--screen-w: 780px; --screen-h: 1040px; --pixel-ratio: 1.8; --dither-pixel-ratio: 2.0; --device-ui-scale: 1.0; --gap-scale: 1.0;",
        "colors": 16,
    },
]


def load_shared(path: Path) -> tuple[dict[str, str], dict[str, str]]:
    """Extract {% capture %} variables and {% template %} partials from shared.liquid."""
    content = path.read_text(encoding="utf-8")
    captures: dict[str, str] = {}
    for name, body in re.findall(
        r"\{%-?\s*capture\s+(\w+)\s*-?%\}(.*?)\{%-?\s*endcapture\s*-?%\}",
        content,
        re.DOTALL,
    ):
        captures[name] = body.strip()

    partials: dict[str, str] = {}
    for name, body in re.findall(
        r"\{%-?\s*template\s+(\w+)\s*-?%\}(.*?)\{%-?\s*endtemplate\s*-?%\}",
        content,
        re.DOTALL,
    ):
        partials[name] = body.strip()

    return captures, partials


def eval_condition(expr: str, ctx: dict[str, str]) -> bool:
    """Evaluate simple Liquid if/elsif conditions used in this plugin."""
    expr = expr.strip()
    if " and " in expr:
        return all(eval_condition(part, ctx) for part in expr.split(" and "))
    m_eq = re.match(r'^(\w+)\s*==\s*"([^"]*)"$', expr)
    if m_eq:
        return ctx.get(m_eq.group(1), "") == m_eq.group(2)
    m_ne = re.match(r'^(\w+)\s*!=\s*"([^"]*)"$', expr)
    if m_ne:
        return ctx.get(m_ne.group(1), "") != m_ne.group(2)
    return bool(ctx.get(expr, ""))


def render_liquid(text: str, ctx: dict[str, str], partials: dict[str, str]) -> str:
    """Render the subset of Liquid used in this plugin's templates and partials."""
    out = re.sub(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}", "", text, flags=re.DOTALL)

    # Expand {% render "name", k: v, ... %}
    def expand_render(match: re.Match[str]) -> str:
        name = match.group(1)
        args_str = match.group(2) or ""
        local_ctx = dict(ctx)
        for k, v in re.findall(r'(\w+)\s*:\s*("[^"]*"|\w+)', args_str):
            if v.startswith('"'):
                local_ctx[k] = v[1:-1]
            else:
                local_ctx[k] = ctx.get(v, "")
        return render_liquid(partials.get(name, ""), local_ctx, partials)

    out = re.sub(r'\{%\s*render\s+"(\w+)"(?:\s*,\s*(.*?))?\s*%\}', expand_render, out, flags=re.DOTALL)

    # Resolve {% if ... %} ... {% elsif ... %} ... {% else %} ... {% endif %}
    if_pattern = re.compile(r"\{%\s*if\s+(.*?)\s*%\}(.*?)\{%\s*endif\s*%\}", re.DOTALL)

    def eval_if(match: re.Match[str]) -> str:
        first_cond = match.group(1)
        rest = match.group(2)
        parts = re.split(r"\{%\s*(elsif\s+.*?|else)\s*%\}", rest)
        branches: list[tuple[str | None, str]] = [(first_cond, parts[0])]
        for i in range(1, len(parts) - 1, 2):
            tag = parts[i].strip()
            cond = None if tag == "else" else tag[len("elsif"):].strip()
            branches.append((cond, parts[i + 1]))
        for cond, body in branches:
            if cond is None or eval_condition(cond, ctx):
                return body.strip()
        return ""

    out = if_pattern.sub(eval_if, out)

    # Replace {{ var | default: '...' }} and {{ var }}
    def replace_expr(match: re.Match[str]) -> str:
        expr = match.group(1).strip()
        if "|" in expr:
            var_part, filter_part = [p.strip() for p in expr.split("|", 1)]
            val = ctx.get(var_part, "")
            m_def = re.match(r"^default:\s*['\"]([^'\"]*)['\"]$", filter_part)
            if m_def:
                return val if val else m_def.group(1)
            if filter_part == "capitalize":
                return val.capitalize()
            return val
        return ctx.get(expr, "")

    return re.sub(r"\{\{\s*(.*?)\s*\}\}", replace_expr, out)


def build_html(
    rendered_body: str,
    view_class: str,
    mashup_class: str | None,
    screen_classes: str,
    css_vars: str,
) -> str:
    """Wrap rendered template markup in TRMNL Framework v2 HTML shell."""
    view_html = f'<div class="view {view_class}">\n      {rendered_body}\n    </div>'
    if mashup_class:
        view_html = f'<div class="{mashup_class}">\n      {view_html}\n    </div>'
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <link rel="stylesheet" href="https://trmnl.com/css/latest/plugins.css" />
  <script src="https://trmnl.com/js/latest/plugins.js"></script>
  <style>
    html, body {{
      margin: 0;
      padding: 0;
      background: #ffffff;
    }}
    .screen {{
      {css_vars}
      margin: 0;
    }}
  </style>
</head>
<body class="environment trmnl">
  <div class="{screen_classes}">
    {view_html}
  </div>
</body>
</html>
"""


def quantize_png(path: Path, colors: int) -> None:
    """Convert screenshot to grayscale palette matching TRMNL bit depth."""
    from PIL import Image

    img = Image.open(path).convert("L")
    if colors == 2:
        img = img.convert("1", dither=Image.Dither.NONE)
    else:
        img = img.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    img.save(path, format="PNG", optimize=True)


def run_cli(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["playwright-cli", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or "### Error" in result.stdout:
        raise RuntimeError(f"playwright-cli {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}")
    return result.stdout


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> int:
    quote_path = ROOT / "api" / "random-quote-all.json"
    quote = json.loads(quote_path.read_text(encoding="utf-8"))

    captures, partials = load_shared(TEMPLATES_DIR / "shared.liquid")
    theme = quote.get("theme", "")
    context = {
        **captures,
        "text": quote["text"],
        "author": quote["author"],
        "movie": quote["movie"],
        "theme": theme,
        "resolved_title": "Kung Fu Panda Quotes",
        "resolved_instance": theme.capitalize() if theme and theme.lower() != "all" else "",
    }

    DEMO_DIR.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        handler = functools.partial(QuietHandler, directory=str(tmp))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        jobs: list[dict] = []
        try:
            for profile in PROFILES:
                vw, vh = profile["viewport"]
                for layout_slug, template_file, view_class, mashup_class in LAYOUTS:
                    template_text = (TEMPLATES_DIR / template_file).read_text(encoding="utf-8")
                    rendered = render_liquid(template_text, context, partials)
                    html = build_html(
                        rendered,
                        view_class,
                        mashup_class,
                        profile["screen_classes"],
                        profile["css_vars"],
                    )
                    filename = f"{profile['name']}-{layout_slug}.html"
                    (tmp / filename).write_text(html, encoding="utf-8")
                    out_png = DEMO_DIR / f"{profile['prefix']}-{layout_slug}.png"
                    jobs.append({
                        "url": f"http://127.0.0.1:{port}/{filename}",
                        "outPath": str(out_png),
                        "width": vw,
                        "height": vh,
                        "colors": profile["colors"],
                    })

            session = "kfp-preview"
            run_cli(tmp, f"-s={session}", "open", jobs[0]["url"])
            try:
                js_jobs = json.dumps([
                    {"url": j["url"], "outPath": j["outPath"], "width": j["width"], "height": j["height"]}
                    for j in jobs
                ])
                js_code = (
                    "async (page) => {"
                    f" const jobs = {js_jobs};"
                    " for (const job of jobs) {"
                    "   await page.setViewportSize({ width: job.width, height: job.height });"
                    "   await page.goto(job.url, { waitUntil: 'networkidle' });"
                    "   await page.evaluate(() => document.fonts.ready);"
                    "   await page.waitForTimeout(300);"
                    "   await page.locator('.view').screenshot({ path: job.outPath });"
                    " }"
                    " return jobs.length;"
                    "}"
                )
                run_cli(tmp, f"-s={session}", "run-code", js_code)
            finally:
                subprocess.run(["playwright-cli", f"-s={session}", "close"], cwd=tmp, capture_output=True)
        finally:
            server.shutdown()

        for job in jobs:
            out_png = Path(job["outPath"])
            quantize_png(out_png, job["colors"])
            print(f"Generated {out_png.relative_to(ROOT)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
