#!/usr/bin/env python3
"""Eganchiyu 个人主页生成器（纯标准库）。

抓取 GitHub 公开数据 → 生成 assets/*.svg → 刷新 README.md 中的博客区块。
本地运行：python3 scripts/build.py
CI 运行：GitHub Actions 每日定时执行（带 GITHUB_TOKEN 可避免限流）。
"""
from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import re
import urllib.request
from pathlib import Path

# ───────────────────────── 可自定义区 ─────────────────────────
USER = "Eganchiyu"
BLOG_FEED = "https://eganchiyu.github.io/feed.xml"
TAGLINES = [
    "把想法写成会呼吸的代码",
    "LLM Agent · 长期记忆 · 拟人化交互",
    "也折腾音频、硬件，和一点点逆向",
]
CHIPS = ["LLM Agent", "RAG Memory", "MCP", "Audio DSP", "ESP32", "Linux"]
FEATURED = [
    "Yuki-Chan-Bot",
    "FrostCore",
    "NetPulse",
    "arXiv-Research-MCP-Server",
    "NekoPan",
    "ESP32-LED-Project",
]
BLOG_COUNT = 5
# ─────────────────────────────────────────────────────────────

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
TZ = dt.timezone(dt.timedelta(hours=8))
FONT = "'Segoe UI','PingFang SC','Hiragino Sans GB','Microsoft YaHei','Noto Sans CJK SC',Helvetica,Arial,sans-serif"
MONO = "'JetBrains Mono','Cascadia Code',Consolas,'SFMono-Regular',Menlo,monospace"

# 亮色二次元配色
INK, MUTED, LINE = "#3B3355", "#8A84A3", "#EFE6F6"
PINK, LAV, SKY, MINT, PEACH = "#FF7EB6", "#A78BFA", "#5EC8FA", "#4FD8C4", "#FFB27A"
PALETTE = [PINK, LAV, SKY, MINT, PEACH, "#C9C3DA"]


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def fetch(url: str, accept: str = "application/vnd.github+json") -> str:
    headers = {"User-Agent": f"{USER}-profile-builder", "Accept": accept}
    token = os.environ.get("GITHUB_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read().decode("utf-8")


def text_width(s: str, size: float) -> float:
    """粗略估算文本宽度：CJK 记 1em，其余记 0.56em。"""
    return sum(size if ord(c) > 0x2E80 else size * 0.6 for c in s)


def wrap(s: str, size: float, width: float, lines: int) -> list[str]:
    out, cur = [], ""
    for c in s:
        if text_width(cur + c, size) > width:
            out.append(cur)
            cur = c.lstrip()
            if len(out) == lines:
                break
        else:
            cur += c
    else:
        out.append(cur)
        return out[:lines]
    last = out[-1]
    while last and text_width(last + "…", size) > width:
        last = last[:-1]
    out[-1] = last + "…"
    return out


# ───────────────────────── 数据 ─────────────────────────
def get_repos() -> list[dict]:
    repos = json.loads(fetch(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner"))
    return [r for r in repos if not r.get("fork")]


def get_contributions() -> list[tuple[dt.date, int]]:
    page = fetch(f"https://github.com/users/{USER}/contributions", accept="text/html")
    days = {}
    for td in re.finditer(r"<td[^>]*?data-date=\"([\d-]+)\"[^>]*?id=\"([^\"]+)\"", page):
        days[td.group(2)] = dt.date.fromisoformat(td.group(1))
    counts = {}
    for tip in re.finditer(r"<tool-tip[^>]*?for=\"([^\"]+)\"[^>]*>([^<]*)", page):
        m = re.match(r"\s*(\d+)\s+contribution", tip.group(2))
        if tip.group(1) in days:
            counts[days[tip.group(1)]] = int(m.group(1)) if m else 0
    return sorted(counts.items())


def get_posts() -> list[tuple[str, str, str]]:
    feed = fetch(BLOG_FEED, accept="application/atom+xml")
    posts = []
    for e in re.findall(r"<entry>(.*?)</entry>", feed, re.S):
        title = re.search(r"<title[^>]*>(.*?)</title>", e, re.S)
        link = re.search(r"<link[^>]*href=\"([^\"]+)\"", e)
        date = re.search(r"<published>([\d-]+)", e)
        if title and link and date:
            t = html.unescape(re.sub(r"<!\[CDATA\[|\]\]>", "", title.group(1))).strip()
            posts.append((date.group(1), t, re.sub(r"(?<!:)//+", "/", link.group(1))))
    return posts[:BLOG_COUNT]


def streaks(days: list[tuple[dt.date, int]]) -> tuple[int, int]:
    longest = run = 0
    for _, c in days:
        run = run + 1 if c else 0
        longest = max(longest, run)
    cur, seq = 0, [c for _, c in days]
    if seq and seq[-1] == 0:  # 今天还没提交不算断
        seq = seq[:-1]
    for c in reversed(seq):
        if not c:
            break
        cur += 1
    return cur, longest


# ───────────────────────── SVG 工具 ─────────────────────────
def smooth_path(pts: list[tuple[float, float]]) -> str:
    """Catmull-Rom → 三次贝塞尔。"""
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(len(pts) - 1):
        p0, p1, p2 = pts[max(i - 1, 0)], pts[i], pts[i + 1]
        p3 = pts[min(i + 2, len(pts) - 1)]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        d += f" C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}"
    return d


PETAL = "M0,-7 C4,-7 7,-3 5,2 C4,5 2,7 0,5 C-2,7 -4,5 -5,2 C-7,-3 -4,-7 0,-7Z"


def sparkle(cx, cy, r) -> str:
    k = r * 0.22
    return (f"M{cx},{cy-r} Q{cx+k},{cy-k} {cx+r},{cy} Q{cx+k},{cy+k} {cx},{cy+r} "
            f"Q{cx-k},{cy+k} {cx-r},{cy} Q{cx-k},{cy-k} {cx},{cy-r}Z")


# ───────────────────────── Hero ─────────────────────────
def build_hero() -> str:
    W, H = 1200, 340
    petals = []
    seeds = [(80, 11, 0), (230, 14, 4), (390, 12, 7), (560, 16, 2), (700, 13, 9),
             (850, 15, 5), (980, 12, 1), (1110, 14, 6), (1180, 17, 10)]
    for i, (x, dur, delay) in enumerate(seeds):
        s = 0.8 + (i % 3) * 0.3
        petals.append(
            f'<g transform="translate({x},0) scale({s})"><path class="pt" d="{PETAL}" '
            f'style="animation-duration:{dur}s;animation-delay:-{delay}s" fill="url(#petal)"/></g>')

    tags = []
    for i, t in enumerate(TAGLINES):
        tags.append(f'<text class="tg" style="animation-delay:{i*3.5}s" x="0" y="0">{esc(t)}</text>')

    chips, cx = [], 64
    for i, c in enumerate(CHIPS):
        w = text_width(c, 14) * 1.12 + 34
        col = PALETTE[i % 5]
        chips.append(
            f'<g class="up" style="animation-delay:{0.6+i*0.08:.2f}s"><rect x="{cx:.0f}" y="262" rx="14" width="{w:.0f}" height="28" '
            f'fill="#fff" fill-opacity=".75" stroke="{col}" stroke-opacity=".55"/>'
            f'<circle cx="{cx+13:.0f}" cy="276" r="3.5" fill="{col}"/>'
            f'<text x="{cx+22:.0f}" y="281" font-size="14" fill="{INK}">{esc(c)}</text></g>')
        cx += w + 10

    ox, oy = 985, 170
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0" stop-color="#FFF4FA"/><stop offset=".55" stop-color="#F5F1FF"/><stop offset="1" stop-color="#EAF7FF"/>
  </linearGradient>
  <linearGradient id="name" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="640" y2="0" spreadMethod="repeat">
    <stop offset="0" stop-color="{PINK}"/><stop offset=".35" stop-color="{LAV}"/><stop offset=".7" stop-color="{SKY}"/><stop offset="1" stop-color="{PINK}"/>
    <animateTransform attributeName="gradientTransform" type="translate" from="0 0" to="640 0" dur="9s" repeatCount="indefinite"/>
  </linearGradient>
  <linearGradient id="core" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{PINK}"/><stop offset="1" stop-color="{SKY}"/></linearGradient>
  <radialGradient id="petal"><stop offset="0" stop-color="#FFE3EF"/><stop offset="1" stop-color="#FFA9CC"/></radialGradient>
  <filter id="blur" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="40"/></filter>
  <filter id="glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6"/></filter>
  <pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.2" fill="{LAV}" fill-opacity=".18"/></pattern>
  <clipPath id="card"><rect width="{W}" height="{H}" rx="24"/></clipPath>
</defs>
<style>
  .blob{{animation:drift 18s ease-in-out infinite alternate}}
  @keyframes drift{{to{{transform:translate(60px,-30px)}}}}
  .pt{{animation:fall linear infinite;opacity:.85}}
  @keyframes fall{{0%{{transform:translate(0,-30px) rotate(0)}}100%{{transform:translate(-160px,380px) rotate(340deg)}}}}
  .tg{{font-size:24px;fill:{MUTED};opacity:0;animation:tg 10.5s ease-in-out infinite both}}
  @keyframes tg{{0%{{opacity:0;transform:translateY(10px)}}5%,28%{{opacity:1;transform:none}}33%,100%{{opacity:0;transform:translateY(-10px)}}}}
  .caret{{animation:blink 1.1s steps(1) infinite}}
  @keyframes blink{{50%{{opacity:0}}}}
  .up{{animation:up .9s cubic-bezier(.2,.8,.2,1) both}}
  @keyframes up{{from{{opacity:0;transform:translateY(14px)}}to{{opacity:1;transform:none}}}}
  .spin{{transform-origin:{ox}px {oy}px;animation:spin 40s linear infinite}}
  .spin.r{{animation-duration:26s;animation-direction:reverse}}
  .spin.f{{animation-duration:16s}}
  @keyframes spin{{to{{transform:rotate(360deg)}}}}
  .pulse{{transform-origin:{ox}px {oy}px;animation:pulse 3.2s ease-in-out infinite}}
  @keyframes pulse{{50%{{transform:scale(1.12)}}}}
</style>
<g clip-path="url(#card)">
  <rect width="{W}" height="{H}" fill="url(#bg)"/>
  <rect width="{W}" height="{H}" fill="url(#dots)"/>
  <g filter="url(#blur)" opacity=".55">
    <circle class="blob" cx="180" cy="40" r="130" fill="#FFC6E0"/>
    <circle class="blob" style="animation-delay:-6s" cx="760" cy="330" r="150" fill="#D9CCFF"/>
    <circle class="blob" style="animation-delay:-11s" cx="1080" cy="40" r="140" fill="#BDE8FF"/>
  </g>

  <!-- 轨道徽记 -->
  <g opacity=".9">
    <circle cx="{ox}" cy="{oy}" r="128" fill="none" stroke="{LAV}" stroke-opacity=".28" stroke-dasharray="2 7" stroke-linecap="round"/>
    <circle cx="{ox}" cy="{oy}" r="92" fill="none" stroke="{SKY}" stroke-opacity=".32"/>
    <circle cx="{ox}" cy="{oy}" r="56" fill="none" stroke="{PINK}" stroke-opacity=".3" stroke-dasharray="10 6"/>
    <g class="spin"><circle cx="{ox+128}" cy="{oy}" r="7" fill="{MINT}"/><circle cx="{ox-128}" cy="{oy}" r="4" fill="{PEACH}"/></g>
    <g class="spin r"><circle cx="{ox}" cy="{oy-92}" r="9" fill="{SKY}"/><circle cx="{ox}" cy="{oy-92}" r="15" fill="{SKY}" opacity=".2"/></g>
    <g class="spin f"><circle cx="{ox+56}" cy="{oy}" r="5.5" fill="{PINK}"/></g>
    <g class="pulse">
      <circle cx="{ox}" cy="{oy}" r="30" fill="url(#core)" opacity=".35" filter="url(#glow)"/>
      <path d="{sparkle(ox, oy, 26)}" fill="url(#core)"/>
      <circle cx="{ox}" cy="{oy}" r="4" fill="#fff"/>
    </g>
    <path d="{sparkle(ox+150, oy-110, 7)}" fill="{PINK}" opacity=".7"/>
    <path d="{sparkle(ox-160, oy+105, 5)}" fill="{LAV}" opacity=".7"/>
  </g>

  {''.join(petals)}

  <g class="up" style="animation-delay:.05s">
    <text x="66" y="88" font-family="{MONO}" font-size="15" letter-spacing="4" fill="{LAV}">✦ HELLO, TRAVELER — I'M</text>
  </g>
  <g class="up" style="animation-delay:.18s">
    <text x="60" y="172" font-size="92" font-weight="800" letter-spacing="-1" fill="url(#name)">Eganchiyu</text>
  </g>
  <g transform="translate(66,226)"><g class="up" style="animation-delay:.35s">
    <text x="0" y="0" font-family="{MONO}" font-size="22" fill="{PINK}" class="caret">›</text>
    <g transform="translate(26,0)">{''.join(tags)}</g>
  </g></g>
  {''.join(chips)}
</g>
<rect x=".5" y=".5" width="{W-1}" height="{H-1}" rx="24" fill="none" stroke="{LINE}"/>
</svg>'''


# ───────────────────────── 数据仪表盘 ─────────────────────────
def build_dashboard(days, repos, now) -> str:
    W, H = 1200, 430
    total = sum(c for _, c in days)
    cur, longest = streaks(days)
    stars = sum(r.get("stargazers_count", 0) for r in repos)
    kpis = [
        ("年度贡献", f"{total:,}", "次", PINK),
        ("当前连击", str(cur), "天", LAV),
        ("最长连击", str(longest), "天", SKY),
        ("收获星标", str(stars), f"★ / {len(repos)} 仓库", MINT),
    ]
    kp = []
    for i, (label, val, unit, col) in enumerate(kpis):
        x = 56 + i * 178
        vw = text_width(val, 44)
        kp.append(f'''<g class="up" style="animation-delay:{0.1+i*0.1:.1f}s">
    <rect x="{x}" y="88" width="4" height="62" rx="2" fill="{col}"/>
    <text x="{x+16}" y="108" font-size="14" fill="{MUTED}">{label}</text>
    <text x="{x+14}" y="148" font-size="44" font-weight="800" fill="{INK}">{val}</text>
    <text x="{x+20+vw:.0f}" y="148" font-size="14" fill="{col}" font-weight="600">{esc(unit)}</text>
  </g>''')

    # 周贡献曲线
    weeks: dict[int, int] = {}
    start = days[0][0] if days else now.date()
    for d, c in days:
        weeks[(d - start).days // 7] = weeks.get((d - start).days // 7, 0) + c
    series = [weeks.get(i, 0) for i in range(max(weeks) + 1 if weeks else 1)]
    cx0, cx1, cy0, cy1 = 60, 750, 210, 362
    peak = max(series) or 1
    step = (cx1 - cx0) / max(len(series) - 1, 1)
    pts = [(cx0 + i * step, cy1 - (v / peak) * (cy1 - cy0)) for i, v in enumerate(series)]
    line = smooth_path(pts) if len(pts) > 1 else f"M{cx0},{cy1} L{cx1},{cy1}"
    area = f"{line} L{cx1},{cy1} L{cx0},{cy1}Z"
    pi = series.index(max(series))
    px, py = pts[pi]

    months, seen = [], set()
    for i in range(len(series)):
        d = start + dt.timedelta(days=i * 7)
        if d.month not in seen and d.day <= 7 and 0 < i < len(series) - 2:
            seen.add(d.month)
            months.append(f'<text x="{cx0+i*step:.0f}" y="{cy1+24}" font-size="12" fill="{MUTED}" text-anchor="middle">{d.month}月</text>')
    grid = "".join(
        f'<line x1="{cx0}" x2="{cx1}" y1="{cy0+(cy1-cy0)*k/3:.0f}" y2="{cy0+(cy1-cy0)*k/3:.0f}" stroke="{LINE}" stroke-dasharray="3 5"/>'
        for k in range(4))

    # 语言光谱（按仓库主语言计数）
    langs: dict[str, int] = {}
    for r in repos:
        if r.get("language"):
            langs[r["language"]] = langs.get(r["language"], 0) + 1
    top = sorted(langs.items(), key=lambda kv: -kv[1])
    if len(top) > 5:
        top = top[:5] + [("Others", sum(v for _, v in top[5:]))]
    n = sum(v for _, v in top) or 1
    dcx, dcy, rr = 918, 262, 64
    circ = 2 * math.pi * rr
    arcs, legend, acc = [], [], 0.0
    for i, (name, v) in enumerate(top):
        frac = v / n
        gap = 3 if len(top) > 1 else 0
        seg = max(frac * circ - gap, 0.1)
        arcs.append(
            f'<circle class="arc" style="animation-delay:{0.4+i*0.12:.2f}s;--len:{seg:.1f}" cx="{dcx}" cy="{dcy}" r="{rr}" fill="none" '
            f'stroke="{PALETTE[i]}" stroke-width="16" stroke-linecap="round" stroke-dasharray="{seg:.1f} {circ:.1f}" '
            f'stroke-dashoffset="{-acc:.1f}" transform="rotate(-90 {dcx} {dcy})"/>')
        acc += frac * circ
        ly = 196 + i * 27
        legend.append(f'''<g class="up" style="animation-delay:{0.5+i*0.08:.2f}s">
    <rect x="1020" y="{ly-10}" width="10" height="10" rx="3" fill="{PALETTE[i]}"/>
    <text x="1038" y="{ly}" font-size="14" fill="{INK}">{esc(name)}</text>
    <text x="1150" y="{ly}" font-size="13" fill="{MUTED}" text-anchor="end" font-family="{MONO}">{frac*100:.0f}%</text>
  </g>''')

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs>
  <linearGradient id="ln" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{LAV}"/><stop offset=".6" stop-color="{PINK}"/><stop offset="1" stop-color="{PEACH}"/></linearGradient>
  <linearGradient id="ar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{PINK}" stop-opacity=".28"/><stop offset="1" stop-color="{LAV}" stop-opacity="0"/></linearGradient>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#FBF8FF"/></linearGradient>
  <filter id="glow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4"/></filter>
</defs>
<style>
  .up{{animation:up .9s cubic-bezier(.2,.8,.2,1) both}}
  @keyframes up{{from{{opacity:0;transform:translateY(12px)}}to{{opacity:1;transform:none}}}}
  .draw{{stroke-dasharray:1;stroke-dashoffset:1;animation:draw 2.4s .3s cubic-bezier(.65,0,.35,1) forwards}}
  @keyframes draw{{to{{stroke-dashoffset:0}}}}
  .fade{{opacity:0;animation:fade 1.6s 1.2s ease forwards}}
  @keyframes fade{{to{{opacity:1}}}}
  .arc{{animation:arc 1.4s cubic-bezier(.2,.8,.2,1) both}}
  @keyframes arc{{from{{stroke-dasharray:0 999}}}}
  .ping{{transform-box:fill-box;transform-origin:center;animation:ping 2.4s ease-out infinite}}
  @keyframes ping{{0%{{transform:scale(.6);opacity:.7}}100%{{transform:scale(2.4);opacity:0}}}}
</style>
<rect x=".5" y=".5" width="{W-1}" height="{H-1}" rx="24" fill="url(#bg)" stroke="{LINE}"/>

<text x="56" y="56" font-size="20" font-weight="700" fill="{INK}">Contribution Atlas</text>
<text x="246" y="56" font-size="14" fill="{MUTED}">· 过去一年的轨迹</text>
<text x="1144" y="56" font-size="12" fill="{MUTED}" text-anchor="end" font-family="{MONO}">updated {now:%Y-%m-%d}</text>
{''.join(kp)}

{grid}
<path class="fade" d="{area}" fill="url(#ar)"/>
<path class="draw" pathLength="1" d="{line}" fill="none" stroke="url(#ln)" stroke-width="3" stroke-linecap="round"/>
<g class="fade">
  <circle class="ping" cx="{px:.1f}" cy="{py:.1f}" r="6" fill="{PINK}"/>
  <circle cx="{px:.1f}" cy="{py:.1f}" r="5" fill="#fff" stroke="{PINK}" stroke-width="2.5"/>
  <rect x="{px-38:.0f}" y="{py-36:.0f}" width="76" height="22" rx="11" fill="{INK}"/>
  <text x="{px:.0f}" y="{py-21:.0f}" font-size="12" fill="#fff" text-anchor="middle">峰值 {max(series)}/周</text>
</g>
<circle r="4" fill="{SKY}" filter="url(#glow)" opacity=".9">
  <animateMotion dur="9s" begin="2.6s" repeatCount="indefinite" keyPoints="0;1;1" keyTimes="0;.75;1" calcMode="linear" path="{line}"/>
</circle>
{''.join(months)}

<line x1="800" y1="88" x2="800" y2="380" stroke="{LINE}"/>
<text x="840" y="108" font-size="14" fill="{MUTED}">语言光谱 · 按仓库主语言</text>
<circle cx="{dcx}" cy="{dcy}" r="{rr}" fill="none" stroke="{LINE}" stroke-width="16"/>
{''.join(arcs)}
<text x="{dcx}" y="{dcy+2}" font-size="30" font-weight="800" fill="{INK}" text-anchor="middle">{len(langs)}</text>
<text x="{dcx}" y="{dcy+22}" font-size="12" fill="{MUTED}" text-anchor="middle">languages</text>
{''.join(legend)}
</svg>'''


# ───────────────────────── 项目卡片 ─────────────────────────
def build_card(repo: dict, idx: int) -> str:
    W, H = 580, 150
    col = PALETTE[idx % 5]
    col2 = PALETTE[(idx + 1) % 5]
    desc = wrap(repo.get("description") or "（暂无描述）", 14, 500, 2)
    lines = "".join(f'<text x="40" y="{82+i*22}" font-size="14" fill="{MUTED}">{esc(t)}</text>' for i, t in enumerate(desc))
    lang = repo.get("language") or "—"
    pushed = (repo.get("pushed_at") or "")[:10]
    lw = text_width(lang, 13)
    name = repo["name"]
    if text_width(name, 20) > 420:
        name = wrap(name, 20, 420, 1)[0]
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col}"/><stop offset="1" stop-color="{col2}"/></linearGradient></defs>
<style>.tw{{transform-box:fill-box;transform-origin:center;animation:tw 3.6s ease-in-out infinite}}@keyframes tw{{50%{{opacity:.25;transform:scale(.7) rotate(45deg)}}}}</style>
<rect x=".5" y=".5" width="{W-1}" height="{H-1}" rx="18" fill="#fff" stroke="{LINE}"/>
<rect x="18" y="26" width="5" height="98" rx="2.5" fill="url(#g)"/>
<text x="40" y="50" font-size="20" font-weight="700" fill="{INK}">{esc(name)}</text>
<path class="tw" style="animation-delay:-{idx*0.6:.1f}s" d="{sparkle(548, 32, 7)}" fill="{col}" opacity=".8"/>
{lines}
<circle cx="46" cy="125" r="5" fill="{col}"/>
<text x="58" y="130" font-size="13" fill="{INK}">{esc(lang)}</text>
<text x="{78+lw:.0f}" y="130" font-size="13" fill="{MUTED}">★ {repo.get("stargazers_count", 0)}</text>
<text x="552" y="130" font-size="12" fill="{MUTED}" text-anchor="end" font-family="{MONO}">{pushed}</text>
</svg>'''


# ───────────────────────── 页脚 ─────────────────────────
def build_footer() -> str:
    W, H = 1200, 90
    def wave(amp, ph, y):
        pts = [(x, y + amp * math.sin(x / 1200 * 4 * math.pi + ph)) for x in range(0, 2401, 40)]
        return smooth_path(pts) + f" L2400,{H} L0,{H}Z"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">
<defs><clipPath id="c"><rect width="{W}" height="{H}" rx="20"/></clipPath>
<linearGradient id="a" x1="0" x2="1"><stop offset="0" stop-color="#FFD3E6"/><stop offset="1" stop-color="#D8CCFF"/></linearGradient>
<linearGradient id="b" x1="0" x2="1"><stop offset="0" stop-color="#CDEBFF"/><stop offset="1" stop-color="#FFD9EA"/></linearGradient></defs>
<style>.w{{animation:w 14s linear infinite}}.w2{{animation-duration:20s;animation-direction:reverse}}@keyframes w{{to{{transform:translateX(-1200px)}}}}</style>
<g clip-path="url(#c)">
<path class="w" d="{wave(8, 0, 52)}" fill="url(#a)" opacity=".7"/>
<path class="w w2" d="{wave(6, 1.6, 60)}" fill="url(#b)" opacity=".75"/>
</g>
<text x="600" y="34" font-size="15" fill="{MUTED}" text-anchor="middle" letter-spacing="2">✿ thanks for dropping by ✿</text>
</svg>'''


# ───────────────────────── 主流程 ─────────────────────────
def update_readme(posts):
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8")
    body = "\n".join(f"- `{d}` · [{t}]({u})" for d, t, u in posts) or "- 暂无文章"
    text = re.sub(r"(<!-- BLOG:START -->).*?(<!-- BLOG:END -->)", rf"\1\n{body}\n\2", text, flags=re.S)
    readme.write_text(text, encoding="utf-8")


def main():
    now = dt.datetime.now(TZ)
    ASSETS.mkdir(exist_ok=True)
    repos = get_repos()
    days = get_contributions()
    by_name = {r["name"]: r for r in repos}

    out = {"hero.svg": build_hero(), "dashboard.svg": build_dashboard(days, repos, now), "footer.svg": build_footer()}
    for i, name in enumerate(FEATURED):
        if name in by_name:
            out[f"card-{name}.svg"] = build_card(by_name[name], i)
    for fn, svg in out.items():
        (ASSETS / fn).write_text(svg, encoding="utf-8")

    try:
        update_readme(get_posts())
    except Exception as e:  # 博客挂了不影响其余部分
        print("blog skipped:", e)
    print(f"built {len(out)} svgs · {sum(c for _, c in days)} contributions · {len(repos)} repos")


if __name__ == "__main__":
    main()
