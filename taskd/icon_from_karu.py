"""Karu's face as the phone app's icon: the head of the dashboard's bear (karu.js, at rest: eyes open, mouth shut, no
blush), turned into an Android vector drawable, so the icon is the same Karu at every size, from his own drawing.

    cd ~/karu/taskd && ~/karu/venv/bin/python icon_from_karu.py     # -> android/.../res/drawable/ic_karu_face.xml

Run again after Karu's look changes in karu.js. Handles what the head uses: path, ellipse, circle, rect; fill, stroke,
width, caps, joins, opacity, the "o" outline class and clip-paths. Leaves out what's hidden at rest
(.k-mouth, .k-blush, .k-ec, .k-eh) and the eyelids (they only move over the eyes in a blink).
"""
import os, re

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "android", "app", "src", "main", "res", "drawable", "ic_karu_face.xml")
HIDDEN = ("k-mouth", "k-blush", "k-ec", "k-eh", "k-lid")
OUTLINE = {"stroke": "${K}", "stroke-width": "2.6", "stroke-linejoin": "round", "stroke-linecap": "round"}   # .karu .o
# the head spans about x 38-137, y 1-119 in karu.js; the icon's safe zone is the middle 66 of 108 dp
VIEW = 192           # viewport: the head (~118 tall) fills ~61% of it
SHIFT = (8, 36)      # head centre (88, 60) -> (96, 96)


def colours(src):
    """karu.js's const F="#7189ad",... -> {"F": "#7189ad", ...}"""
    m = re.search(r'const F="#[0-9a-f]+".*?;', src, re.S)
    return dict(re.findall(r'(\w+)="(#[0-9a-fA-F]{6})"', m.group(0)))


def head(src):
    """The <g class="k-head"> ... </g> of the SVG, and the eyes' clip paths."""
    svg = re.search(r"const SVG=`(.*?)`;", src, re.S).group(1)
    start = svg.index('<g class="k-head">')
    depth, i = 0, start
    for m in re.finditer(r"<g\b[^>]*>|</g>", svg[start:]):
        depth += 1 if m.group(0).startswith("<g") else -1
        if depth == 0:
            clips = {}
            for cid, inner in re.findall(r'<clipPath id="(\w+)">(.*?)</clipPath>', svg, re.S):   # (a path, or ellipses: the pupils)
                parts = [d for d in re.findall(r'<path d="([^"]+)"', inner)]
                parts += [ell(*e) for e in re.findall(r'<ellipse cx="([\d.]+)" cy="([\d.]+)" rx="([\d.]+)" ry="([\d.]+)"', inner)]
                clips[cid] = " ".join(parts)
            return svg[start:start + m.end()], clips
    raise ValueError("no k-head")


def ell(cx, cy, rx, ry):
    cx, cy, rx, ry = map(float, (cx, cy, rx, ry))
    return f"M{cx - rx:g},{cy:g}a{rx:g},{ry:g} 0 1,0 {2 * rx:g},0a{rx:g},{ry:g} 0 1,0 {-2 * rx:g},0z"


def rect(x, y, w, h, rx="0"):
    x, y, w, h, r = map(float, (x, y, w, h, rx))
    if not r: return f"M{x:g},{y:g}h{w:g}v{h:g}h{-w:g}z"
    return (f"M{x + r:g},{y:g}h{w - 2 * r:g}a{r:g},{r:g} 0 0 1 {r:g},{r:g}v{h - 2 * r:g}a{r:g},{r:g} 0 0 1 {-r:g},{r:g}"
            f"h{-(w - 2 * r):g}a{r:g},{r:g} 0 0 1 {-r:g},{-r:g}v{-(h - 2 * r):g}a{r:g},{r:g} 0 0 1 {r:g},{-r:g}z")


def convert(src):
    C = colours(src)
    def col(v):
        v = (v or "").strip()
        if not v or v == "none": return None
        m = re.fullmatch(r"\$\{(\w+)\}", v)
        return C[m.group(1)] if m else v
    body, clips = head(src)
    out, stack = [], [{}]   # inherited attributes per <g>
    for tag in re.finditer(r"<(/?)(\w+)([^>]*?)(/?)>", body):
        close, name, attrs, selfclose = tag.groups()
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', attrs))
        cls = a.get("class", "").split()
        if name == "g":
            if close:
                stack.pop()
                out.append("</group>")
                continue
            inh = dict(stack[-1])
            if any(c in HIDDEN for c in cls): inh["hidden"] = True
            for k in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin"):
                if k in a: inh[k] = a[k]
            stack.append(inh)
            out.append("<group>")
            m = re.fullmatch(r"url\(#(\w+)\)", a.get("clip-path", ""))
            if m and not inh.get("hidden"): out.append(f'<clip-path android:pathData="{clips[m.group(1)]}"/>')
            continue
        if close or name not in ("path", "ellipse", "circle", "rect"): continue
        inh = stack[-1]
        if inh.get("hidden") or any(c in HIDDEN for c in cls): continue
        st = {k: inh[k] for k in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin") if k in inh}
        st.update({k: v for k, v in a.items() if k in ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "opacity")})
        if "o" in cls:   # the outline class wins over the attributes, as CSS does
            st.update(OUTLINE)
            if "o-thin" in cls: st["stroke-width"] = "1.6"
        if name == "path": d = a["d"]
        elif name == "ellipse": d = ell(a["cx"], a["cy"], a["rx"], a["ry"])
        elif name == "circle": d = ell(a["cx"], a["cy"], a["r"], a["r"])
        else: d = rect(a["x"], a["y"], a["width"], a["height"], a.get("rx", "0"))
        fill = col(st.get("fill", "#000000"))
        stroke = col(st.get("stroke"))
        attrs = [f'android:pathData="{d}"']
        if fill: attrs.append(f'android:fillColor="{fill}"')
        if stroke:
            attrs += [f'android:strokeColor="{stroke}"', f'android:strokeWidth="{st.get("stroke-width", "1")}"']
            if st.get("stroke-linecap"): attrs.append(f'android:strokeLineCap="{st["stroke-linecap"]}"')
            if st.get("stroke-linejoin"): attrs.append(f'android:strokeLineJoin="{st["stroke-linejoin"]}"')
        if "opacity" in st:
            attrs.append(f'android:fillAlpha="{st["opacity"]}"')
            if stroke: attrs.append(f'android:strokeAlpha="{st["opacity"]}"')
        out.append("<path " + " ".join(attrs) + "/>")
    inner = "\n        ".join(out)
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!-- Karu\'s face, made by taskd/icon_from_karu.py from karu.js: edit that, not this -->\n'
            f'<vector xmlns:android="http://schemas.android.com/apk/res/android"\n'
            f'    android:width="108dp" android:height="108dp" android:viewportWidth="{VIEW}" android:viewportHeight="{VIEW}">\n'
            f'    <group android:translateX="{SHIFT[0]}" android:translateY="{SHIFT[1]}">\n        {inner}\n    </group>\n</vector>\n')


if __name__ == "__main__":
    xml = convert(open(os.path.join(HERE, "karu.js"), encoding="utf-8").read())
    with open(OUT, "w") as f: f.write(xml)
    print(f"{OUT}: {xml.count('<path ')} paths")
