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
TEMPLATES_DIR = ROOT / "templates"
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


def load_captures(*paths: Path) -> dict[str, str]:
    """Extract Liquid {% capture name %}...{% endcapture %} blocks."""
    captures: dict[str, str] = {}
    pattern = re.compile(
        r"\{%-?\s*capture\s+(\w+)\s*-?%\}(.*?)\{%-?\s*endcapture\s*-?%\}",
        re.DOTALL,
    )
    for path in paths:
        content = path.read_text(encoding="utf-8")
        for name, body in pattern.findall(content):
            captures[name] = body.strip()
    return captures


def render_liquid_template(template_text: str, context: dict[str, str]) -> str:
    """Render the subset of Liquid used in this plugin's templates."""
    out = re.sub(r"\{%\s*comment\s*%\}.*?\{%\s*endcomment\s*%\}", "", template_text, flags=re.DOTALL)

    # Resolve {% if movie == "..." %} ... {% elsif ... %} {% endif %}
    movie = context.get("movie", "")
    movie_block = re.compile(
        r'\{%\s*if\s+movie\s*==\s*"([^"]+)"\s*%\}(.*?)\{%\s*endif\s*%\}',
        re.DOTALL,
    )

    def eval_movie_block(match: re.Match[str]) -> str:
        first_movie = match.group(1)
        rest = match.group(2)
        parts = re.split(r'\{%\s*elsif\s+movie\s*==\s*"([^"]+)"\s*%\}', rest)
        # parts = [first_body, movie2, body2, movie3, body3, ...]
        candidates = [(first_movie, parts[0])]
        for i in range(1, len(parts) - 1, 2):
            candidates.append((parts[i], parts[i + 1]))
        for candidate, body in candidates:
            if candidate == movie:
                return body.strip()
        return ""

    out = movie_block.sub(eval_movie_block, out)

    theme = context.get("theme", "")
    theme_block = re.compile(
        r'\{%\s*if\s+theme\s+and\s+theme\s*!=\s*"all"\s*%\}(.*?)\{%\s*endif\s*%\}',
        re.DOTALL,
    )
    if theme and theme.lower() != "all":
        out = theme_block.sub(lambda m: m.group(1), out)
    else:
        out = theme_block.sub("", out)

    out = re.sub(r"\{\{\s*theme\s*\|\s*capitalize\s*\}\}", theme.capitalize(), out)
    out = re.sub(
        r"\{\{\s*trmnl\.plugin_settings\.instance_name\s*\}\}",
        context.get("instance_name", "Kung Fu Panda Quotes"),
        out,
    )

    def replace_var(match: re.Match[str]) -> str:
        key = match.group(1).strip()
        return context.get(key, "")

    return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", replace_var, out)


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

    captures = load_captures(
        TEMPLATES_DIR / "shared.liquid",
        TEMPLATES_DIR / "shared-posters.liquid",
    )
    context = {
        **captures,
        "text": quote["text"],
        "author": quote["author"],
        "movie": quote["movie"],
        "theme": quote["theme"],
        "instance_name": "Kung Fu Panda Quotes",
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
                    rendered = render_liquid_template(template_text, context)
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
