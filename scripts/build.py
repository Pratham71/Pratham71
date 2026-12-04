"""Build the profile README SVGs into assets/. Run: python scripts/build.py"""
import base64
import io
import json
import os
import subprocess
import tempfile
import textwrap
import urllib.request
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

from fontTools import subset
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONT = ASSETS / "fonts" / "MartianMono[wdth,wght].ttf"
MAX_BYTES = 50_000
OUT = ASSETS
# Every image is 840 units wide and shown at the README column's width: about 840px on a desktop and
# about 330px on a phone. Text at 30 units or more stays at about 12px on the phone.
W = 840
MIN_TEXT = 30
NARROW = 75  # Martian Mono's narrowest width axis, so a 30-unit line still fits ~43 characters

C = {
    "ink": "#0A0D10", "panel": "#12171C", "line": "#232B33", "text": "#E6EDF3",
    "muted": "#7D8A96", "amber": "#FFB547", "ok": "#3DDC97",
}
FALLBACK = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
LOGIN = os.environ.get("GH_LOGIN", "Pratham71")

# Projects, summaries, languages and status are copied from the portfolio's
# content/projects/index.ts (same order), so the two never disagree.
CONTENT = {
    "name": "PRATHAM NAGPAL",
    "prompt": "pratham@prathlabs:~",
    "lines": ["infrastructure, devops and backend", "cs @ bits pilani dubai · dxb / del"],
    "status": [("shipped", "kleene-star shipped"), ("active", "homelab active")],
    "projects": {
        "kleene-star": {"name": "kleene-star", "desc": "a small language for automata theory",
                        "lang": "Rust", "status": "shipped"},
        "homelab": {"name": "homelab-infrastructure", "desc": "multi-node self-hosted stack",
                    "lang": "Shell", "status": "active"},
        "vessel": {"name": "Vessel", "desc": "minimal interactive java notebook",
                   "lang": "Java", "status": "shipped"},
        "infirmary": {"name": "medical-appointment-system", "desc": "college infirmary booking and records",
                      "lang": "Python", "status": "shipped"},
        "ytdl": {"name": "yt-downloader", "desc": "video and audio from over 1000 sites",
                 "lang": "Python", "status": "shipped"},
    },
    "stack": [
        ("build", [("python", "Python"), ("openjdk", "Java"), ("typescript", "TypeScript"), ("rust", "Rust"),
                   ("fastapi", "FastAPI"), ("nextdotjs", "Next.js"), ("postgresql", "PostgreSQL"), ("mongodb", "MongoDB")]),
        ("run", [("docker", "Docker"), ("debian", "Debian"), ("tailscale", "Tailscale"), ("coolify", "Coolify"),
                 ("grafana", "Grafana"), ("prometheus", "Prometheus"), ("n8n", "n8n"), ("gnubash", "Bash")]),
    ],
}


def esc(s):
    return escape(s, {'"': "&quot;"})


def validate(svg):
    size = len(svg.encode("utf-8"))
    if size >= MAX_BYTES:
        raise ValueError(f"svg is {size} bytes, limit {MAX_BYTES}")
    try:
        ET.fromstring(svg)
    except ET.ParseError as e:
        raise ValueError(f"invalid svg: {e}") from e


def write_atomic(path, text):
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100) {
      totalCount
      nodes { languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name } } } }
    }
  }
}
"""


def lang_shares(nodes):
    totals = {}
    for repo in nodes:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            totals[name] = totals.get(name, 0) + edge["size"]
    top = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
    whole = sum(size for _, size in top)
    return [(name, round(size * 100 / whole, 1)) for name, size in top] if whole else []


def token():
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        return tok
    return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()


def fetch(login, tok):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"bearer {tok}", "User-Agent": "profile-build"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = json.load(r)
    user = (body.get("data") or {}).get("user")
    if body.get("errors") or not user:
        raise RuntimeError(f"GraphQL error: {body.get('errors')}")
    return user


def summarize(user):
    cal = user["contributionsCollection"]["contributionCalendar"]
    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    repos = user["repositories"]
    return {
        "total": cal["totalContributions"], "repos": repos["totalCount"],
        "langs": lang_shares(repos["nodes"]), "updated": days[-1]["date"],
    }


@lru_cache(maxsize=None)
def _instance_bytes(wght, wdth):
    buf = io.BytesIO()
    instantiateVariableFont(TTFont(FONT), {"wght": wght, "wdth": wdth}).save(buf)
    return buf.getvalue()


def _font(wght, wdth):
    return TTFont(io.BytesIO(_instance_bytes(wght, wdth)))


def _check_glyphs(text, font):
    cmap = font.getBestCmap()
    missing = sorted({ch for ch in text if ch != "\n" and ord(ch) not in cmap})
    if missing:
        raise ValueError(f"font lacks glyphs: {missing}")


def font_face(text, family, wght=400, wdth=100):
    font = _font(wght, wdth)
    _check_glyphs(text, font)
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = []
    opts.name_IDs = []
    sub = subset.Subsetter(opts)
    sub.populate(text="".join(sorted(set(text))))
    sub.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff2"
    font.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"@font-face{{font-family:{family};src:url(data:font/woff2;base64,{b64}) format('woff2')}}"


def char_w(size, wght=400, wdth=100):
    font = _font(wght, wdth)
    return font["hmtx"][font.getBestCmap()[ord("0")]][0] * size / font["head"].unitsPerEm


def name_path(text, size, wght=800, wdth=112.5):
    font = _font(wght, wdth)
    _check_glyphs(text, font)
    glyphs, cmap = font.getGlyphSet(), font.getBestCmap()
    k = size / font["head"].unitsPerEm
    pen = SVGPathPen(glyphs, ntos=lambda v: format(round(v, 1), "g"))
    x = 0.0
    for ch in text:
        g = glyphs[cmap[ord(ch)]]
        g.draw(TransformPen(pen, (k, 0, 0, -k, x, 0)))
        x += g.width * k
    return pen.getCommands(), x


# Defaults live on the root as presentation attributes so per-element fill/font-size
# attributes still win (a CSS `text{fill:..}` rule would override them).
SVG_OPEN = ('<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            'role="img" aria-label="{label}" fill="' + C["muted"] + '" font-size="' + str(MIN_TEXT) + '">')


def _style(css, extra=""):
    return f"<style>{css}text{{font-family:pm,{FALLBACK}}}{extra}</style>"


def _frame(w, h):
    return f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="8" fill="{C["panel"]}" stroke="{C["line"]}"/>'


def status_mark(kind, x, y, k=1.0):
    """The status glyph, drawn on a 10-unit grid and scaled by k, sitting on a text line at baseline y."""
    cy = y - 4 * k  # on the text's x-height
    t = f'transform="translate({x:.1f} {cy:.1f}) scale({k:g})"'
    if kind == "active":
        return f'<circle {t} cx="4" cy="0" r="4" fill="{C["ok"]}"/>'
    if kind == "building":
        return (f'<g {t}><circle cx="4" cy="0" r="3.5" fill="none" stroke="{C["amber"]}" stroke-width="1.5"/>'
                f'<path d="M4 -3.5a3.5 3.5 0 0 1 0 7z" fill="{C["amber"]}"/></g>')
    if kind == "shipped":
        return (f'<path {t} d="M0 0l3 3l5-6" fill="none" stroke="{C["text"]}" stroke-width="1.8" '
                f'stroke-linecap="round" stroke-linejoin="round"/>')
    raise ValueError(f"unknown status {kind!r}")


def icon_d(slug):
    root = ET.parse(ASSETS / "icons" / f"{slug}.svg").getroot()
    return root.find("{http://www.w3.org/2000/svg}path").get("d")


def render_header(c):
    w, h = W, 392
    body = ["$ whoami", *c["lines"], *(t for _, t in c["status"])]
    css = font_face(c["prompt"] + "".join(body), "pm", wdth=87.5)
    name_d, name_w = name_path(c["name"], 72)
    if name_w > w - 64:
        raise ValueError(f"name is {name_w:.0f}px wide, max {w - 64}")
    # Base state is visible; `backwards` hides lines only while an animation actually runs,
    # so renderers without CSS animation still show the finished terminal.
    anim = ("text,.l{animation:in .5s cubic-bezier(.22,1,.36,1) backwards}"
            ".bar text{animation:none}"
            "@keyframes in{from{transform:translateY(4px);opacity:0}to{transform:none;opacity:1}}"
            ".cur{animation:blink 1s steps(1) infinite}@keyframes blink{50%{opacity:0}}"
            "@media (prefers-reduced-motion:reduce){text,.l,.cur{animation:none}}")
    cw = char_w(MIN_TEXT, wdth=87.5)
    for line in [c["prompt"], *c["lines"]]:
        if 32 + len(line) * cw > w - 32:
            raise ValueError(f"header line too wide: {line!r}")

    def delay(i):
        return f' style="animation-delay:{i * 80}ms"'

    out = [SVG_OPEN.format(w=w, h=h, label=esc(f"{c['name'].title()}, {c['lines'][0]}")),
           _style(css, anim), _frame(w, h),
           f'<g class="bar"><circle cx="30" cy="32" r="8" fill="{C["line"]}"/><circle cx="54" cy="32" r="8" fill="{C["line"]}"/>'
           f'<circle cx="78" cy="32" r="8" fill="{C["line"]}"/><text x="108" y="43">{esc(c["prompt"])}</text></g>',
           f'<path d="M0 64.5H{w}" stroke="{C["line"]}"/>',
           f'<text x="32" y="118" fill="{C["amber"]}"{delay(0)}>$ whoami</text>',
           f'<g class="l"{delay(1)}><path transform="translate(32 200)" d="{name_d}" fill="{C["text"]}"/></g>',
           f'<text x="32" y="256"{delay(2)}>{esc(c["lines"][0])}</text>',
           f'<text x="32" y="300"{delay(3)}>{esc(c["lines"][1])}</text>']
    x = 32.0
    for kind, label in c["status"]:
        out.append(f'<g class="l"{delay(4)}>{status_mark(kind, x, 356, 2)}</g>')
        out.append(f'<text x="{x + 28:.1f}" y="356" fill="{C["text"]}"{delay(4)}>{esc(label)}</text>')
        x += 28 + len(label) * cw + 40
    if x - 12 > w - 32:
        raise ValueError("header status line too wide")
    out.append(f'<g class="l"{delay(5)}><rect class="cur" x="{x - 28:.1f}" y="332" width="14" height="30" fill="{C["amber"]}"/></g>')
    out.append("</svg>")
    return "".join(out)


def render_card(p):
    """One project as a full-width strip, like a line of `ls -l`: name, language and status on the
    first row, the one-line summary under it."""
    w, h, pad = W, 124, 28
    cw = char_w(MIN_TEXT, wdth=NARROW)
    css = (font_face(p["desc"] + p["lang"] + p["status"], "pm", wdth=NARROW)
           + font_face(p["name"], "pb", wght=600, wdth=NARROW))
    word = p["status"]
    chip_w = len(p["lang"]) * cw + 16
    status_w = 16 + 10 + len(word) * cw
    right = w - pad - status_w - 20 - chip_w  # where the language chip starts
    name_end = pad + len(p["name"]) * cw
    if name_end + 16 > right:
        raise ValueError(f"name {p['name']} collides with its language and status")
    if pad + len(p["desc"]) * cw > w - pad:
        raise ValueError(f"description for {p['name']} is too long for one line")
    sx = w - pad - status_w
    out = [SVG_OPEN.format(w=w, h=h, label=esc(f"{p['name']}: {p['desc']}. {p['lang']}, {word}")),
           _style(css), _frame(w, h),
           f'<text x="{pad}" y="52" fill="{C["text"]}" style="font-family:pb,{FALLBACK}">{esc(p["name"])}</text>',
           f'<rect x="{right:.1f}" y="22.5" width="{chip_w:.1f}" height="40" rx="4" fill="none" stroke="{C["line"]}"/>',
           f'<text x="{right + 8:.1f}" y="52">{esc(p["lang"])}</text>',
           status_mark(p["status"], sx, 52, 2),
           f'<text x="{sx + 26:.1f}" y="52" fill="{C["text"]}">{esc(word)}</text>',
           f'<text x="{pad}" y="100">{esc(p["desc"])}</text>', "</svg>"]
    return "".join(out)


def render_stack(rows, cols=4):
    """Icons in rows of `cols`, each with its name under it, one block per group (build, run)."""
    pad, row_h, head_h, icon = 28, 112, 56, 2.0  # icons are 24-unit Simple Icons, drawn at 48
    cell = (W - 2 * pad) / cols
    cw = char_w(MIN_TEXT, wdth=NARROW)
    labels = "".join(name for _, items in rows for _, name in items) + "".join(r for r, _ in rows)
    css = font_face(labels, "pm", wdth=NARROW)
    for _, items in rows:
        for _, name in items:
            if len(name) * cw > cell - 12:
                raise ValueError(f"stack label {name!r} is wider than its cell")
    gap = 20  # between groups
    h = 24 + sum(head_h + -(-len(items) // cols) * row_h for _, items in rows) + gap * (len(rows) - 1) + 8
    out = [SVG_OPEN.format(w=W, h=h, label=esc("Stack. " + " ".join(
        f"{r}: {', '.join(n for _, n in items)}." for r, items in rows))), _style(css), _frame(W, h)]
    top = 24
    for label, items in rows:
        out.append(f'<text x="{pad}" y="{top + 34}" fill="{C["amber"]}">{esc(label)}</text>')
        top += head_h
        for i, (slug, name) in enumerate(items):
            cx = pad + cell * (i % cols) + cell / 2
            y = top + (i // cols) * row_h
            out.append(f'<path transform="translate({cx - 24:.1f} {y + 6}) scale({icon:g})" d="{icon_d(slug)}" fill="{C["muted"]}"/>')
            out.append(f'<text x="{cx:.1f}" y="{y + 90}" text-anchor="middle" fill="{C["text"]}">{esc(name)}</text>')
        top += -(-len(items) // cols) * row_h + gap
    out.append("</svg>")
    return "".join(out)


def render_stats(s):
    """Contributions in the last year and public repos, then the top languages as a bar with a
    two-column legend. No streaks: they read as zero on a quiet day."""
    w, pad = W, 32
    metrics = [(f"{s['total']:,}", "contributions in the last year"), (str(s["repos"]), "public repos")]
    langs = s["langs"]
    rows = -(-len(langs) // 2) if langs else 1
    h = 290 + rows * 46 + 56
    text = ("".join(a + b for a, b in metrics) + "".join(f"{n}{p}%" for n, p in langs)
            + "top languagesno language dataupdated " + s["updated"])
    css = font_face(text, "pm", wdth=NARROW) + font_face("".join(a for a, _ in metrics) + ",", "pv", wght=700)
    cw = char_w(MIN_TEXT, wdth=NARROW)
    vw = char_w(56, wght=700)
    out = [SVG_OPEN.format(w=w, h=h, label=esc(
        f"{s['total']} contributions in the last year, {s['repos']} public repos, top languages: "
        + (", ".join(f"{n} {p}%" for n, p in langs) or "no data"))),
        _style(css, f".v{{font-family:pv,{FALLBACK};font-size:56px;fill:{C['text']};font-variant-numeric:tabular-nums}}"),
        _frame(w, h)]
    val_w = max(len(a) for a, _ in metrics) * vw
    for i, (value, label) in enumerate(metrics):
        y = 92 + i * 76
        if pad + val_w + 24 + len(label) * cw > w - pad:
            raise ValueError(f"stats line too wide: {label!r}")
        out.append(f'<text class="v" x="{pad + val_w:.1f}" y="{y}" text-anchor="end">{esc(value)}</text>'
                   f'<text x="{pad + val_w + 24:.1f}" y="{y}">{esc(label)}</text>')
    out.append(f'<path d="M{pad} 196.5H{w - pad}" stroke="{C["line"]}"/>')
    out.append(f'<text x="{pad}" y="244">top languages</text>')
    if not langs:
        out.append(f'<text x="{pad}" y="{290 + 30}">no language data</text>')
    shades = [1, .72, .5, .34, .22]
    x, bar_w = float(pad), w - 2 * pad
    col = bar_w / 2
    for i, (name, pct) in enumerate(langs):
        seg = bar_w * pct / 100
        out.append(f'<rect x="{x:.1f}" y="262" width="{max(seg - 3, 1):.1f}" height="16" rx="2" '
                   f'fill="{C["amber"]}" fill-opacity="{shades[i]}"/>')
        x += seg
        lx, y = pad + (i % 2) * col, 290 + 30 + (i // 2) * 46
        out.append(f'<rect x="{lx}" y="{y - 20}" width="20" height="20" rx="2" fill="{C["amber"]}" fill-opacity="{shades[i]}"/>'
                   f'<text x="{lx + 32}" y="{y}" fill="{C["text"]}">{esc(name)}</text>'
                   f'<text x="{lx + col - 24:.1f}" y="{y}" text-anchor="end">{pct}%</text>')
    out.append(f'<text x="{w - pad}" y="{h - 24}" text-anchor="end">updated {esc(s["updated"])}</text></svg>')
    return "".join(out)


def build_all(stats):
    c = CONTENT
    return {
        "header.svg": render_header(c),
        **{f"card-{key}.svg": render_card(p) for key, p in c["projects"].items()},
        "stack.svg": render_stack(c["stack"]),
        "stats.svg": render_stats(stats),
    }


def main():
    svgs = build_all(summarize(fetch(LOGIN, token())))
    for name, svg in svgs.items():  # validate everything before touching disk
        try:
            validate(svg)
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from e
    for name, svg in svgs.items():
        write_atomic(OUT / name, svg)
        print(f"wrote {name} ({len(svg.encode()):,} bytes)")


if __name__ == "__main__":
    main()
