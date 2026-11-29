"""Generate the simplified top-to-bottom Figure 1 (v8) (architecture) SVG for the BECOS paper.

Usage: python -I fig1.py OUT.svg
Every text line is measured with PyMuPDF's Helvetica metrics; the script fails if a line overflows its box.
"""
import sys
from xml.sax.saxutils import escape

import pymupdf

W, H = 1136, 648
BASE = 1100   # layout width of the five memory boxes; the extra right margin carries the loop
FONT = "Helvetica, Arial, sans-serif"
INK, MUTED, ARROW = "#1f2d3a", "#4a5a68", "#2f4858"
GREEN = ("#e6f3ec", "#5b8f75")
BLUE = ("#e8f0fa", "#5a7ca8")
GREY = ("#f3f4f6", "#8a96a3")
AMBER = ("#fdf3e1", "#b58a3c")

out = []
problems = []


def width(text, size, bold=False):
    return pymupdf.get_text_length(text, fontname="hebo" if bold else "helv", fontsize=size)


def text(x, y, s, size=14, bold=False, color=INK, anchor="middle", italic=False, maxw=None):
    if maxw is not None and width(s, size, bold) > maxw:
        problems.append(f"overflow {width(s, size, bold):.0f}>{maxw:.0f}: {s!r}")
    out.append(
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" '
        f'{"font-weight=\"bold\" " if bold else ""}{"font-style=\"italic\" " if italic else ""}'
        f'fill="{color}" text-anchor="{anchor}">{escape(s)}</text>'
    )


def box(x, y, w, h, title, lines, colors, step=None, title_size=15, size=13.5, gap=17.5):
    fill, stroke = colors
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{stroke}" stroke-width="1.4"/>')
    cx = x + w / 2
    inner = w - 18
    head = f"{step}  {title}" if step else title
    text(cx, y + 24, head, size=title_size, bold=True, maxw=inner)
    yy = y + 24 + gap + 2
    for ln in lines:
        text(cx, yy, ln, size=size, color=MUTED, maxw=inner)
        yy += gap
    if yy - gap + 10 > y + h:
        problems.append(f"vertical overflow in {title!r}")


def arrow(points, dashed=False, color=ARROW, head=11, half=5.5):
    """Polyline with an explicit triangular head (no SVG markers, no dasharray: renders everywhere)."""
    (x1, y1), (x2, y2) = points[-2], points[-1]
    L = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    ux, uy = (x2 - x1) / L, (y2 - y1) / L
    bx, by = x2 - ux * head, y2 - uy * head
    pts = points[:-1] + [(bx, by)]
    segs = list(zip(pts, pts[1:]))
    if dashed:
        dash, gap, out_segs = 7.0, 5.0, []
        for (ax, ay), (cx, cy) in segs:
            l = ((cx - ax) ** 2 + (cy - ay) ** 2) ** 0.5
            vx, vy, s = (cx - ax) / l, (cy - ay) / l, 0.0
            while s < l:
                e = min(s + dash, l)
                out_segs.append(((ax + vx * s, ay + vy * s), (ax + vx * e, ay + vy * e)))
                s = e + gap
        segs = out_segs
    for (ax, ay), (cx, cy) in segs:
        out.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{cx:.1f}" y2="{cy:.1f}" stroke="{color}" stroke-width="2"/>')
    px, py = -uy, ux
    tri = [(x2, y2), (bx + px * half, by + py * half), (bx - px * half, by - py * half)]
    out.append('<polygon points="' + " ".join(f"{a:.1f},{b:.1f}" for a, b in tri) + f'" fill="{color}"/>')


# ---- layout: one phase per row, flow runs top to bottom --------------------------------------------
M, G, BW = 26, 17, 196            # memory row: 5 boxes as before
xs = [M + i * (BW + G) for i in range(5)]
CW = 600                          # width of the single-box phases
CX = BASE / 2
cx0 = CX - CW / 2


def label(y, title, sub=None):
    text(M, y, title, size=16, bold=True, anchor="start")
    if sub:
        text(M, y + 20, sub, size=13.5, anchor="start", color=MUTED)


# 1 Session
SY, SH = 18, 66
label(SY + 28, "SESSION")
box(cx0, SY, CW, SH, "Session exchange", ["tagged repo · file · symbol + author"], AMBER)
# 2 Remember
RY, RH = 118, 110
arrow([(CX, SY + SH + 2), (CX, RY - 3)])
label(RY + 28, "REMEMBER", "after each exchange")
box(cx0, RY, CW, RH, "Extract claims · Compare · Keep history and status", [
    "decisions, findings, requirements + who said it",
    "ADD · MERGE · REINFORCE · SUPERSEDE · CORRECT · NOOP",
    "change ≠ correction · proposed → accepted → implemented",
], GREEN)
# 3 Memory band (unchanged five sub-modules)
BY, BH = 268, 128
arrow([(CX, RY + RH + 2), (CX, BY - 2)])
text(CX + 10, RY + RH + 24, "save", size=13, anchor="start", color=MUTED, italic=True)
out.append(f'<rect x="{M - 10}" y="{BY}" width="{BASE - 2 * M + 20}" height="{BH}" rx="12" fill="none" '
           f'stroke="{GREY[1]}" stroke-width="1.2" stroke-dasharray="4 4"/>')
text(M, BY + 24, "MEMORY", size=16, bold=True, anchor="start")
text(M + 86, BY + 24, "filed by repository · access rules apply", size=15, anchor="start", color=MUTED)
MY = BY + 40
memory = [
    ("Episodes", ["source of every claim"]),
    ("Facts", ["scope · authors · links"]),
    ("Decisions", ["status · reasons ·", "rejected options"]),
    ("Evidence label", ["stated · reported ·", "verified (repo, test)"]),
    ("Timelines", ["per file and symbol"]),
]
for i, (t, ls) in enumerate(memory):
    box(xs[i], MY, BW, 74, t, ls, GREY)
# 4 Recall
QY, QH = 436, 110
arrow([(CX, BY + BH + 2), (CX, QY - 3)])
text(CX + 10, BY + BH + 24, "read", size=13, anchor="start", color=MUTED, italic=True)
label(QY + 28, "RECALL", "once the question is known")
box(cx0, QY, CW, QH, "Question · Search · Bounded packet", [
    "the question in its context; one file's timeline loaded by key",
    "repo → file / symbol → meaning → rank",
    "claim, condition, source · “N entries left out”",
], BLUE)
# 5 Coding agent
AY, AH = 576, 62
arrow([(CX, QY + QH + 2), (CX, AY - 3)])
label(AY + 28, "AGENT")
box(cx0, AY, CW, AH, "Coding agent", ["uses the packet as evidence, not instructions"], AMBER)
# Loop: the agent's next turn is captured again (right margin, bottom to top)
lx = W - 18
arrow([(cx0 + CW + 2, AY + AH / 2), (lx, AY + AH / 2), (lx, SY + SH / 2), (cx0 + CW + 4, SY + SH / 2)], dashed=True)
text(lx - 8, AY + AH / 2 - 9, "next turn captured again", size=13, anchor="end", color=MUTED, italic=True)

svg = [
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
    f'aria-label="BECOS architecture, top to bottom: session, remember, memory, recall, coding agent">',
    '<rect width="100%" height="100%" fill="white"/>',
    *out,
    "</svg>",
]
if problems:
    sys.exit("\n".join(problems))
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(svg) + "\n")
print("ok", sys.argv[1])
