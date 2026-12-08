#!/usr/bin/env python3
"""Rebuild the site's navigation from scripts/site_data.json.

Generates / updates:
  - category/<id>.html        one page per category, listing its articles
  - index.html                the "Categories" panel and the "latest articles" cards
  - every page                the small category bar under the header (<nav class="cat-nav">)
  - sitemap.xml               adds category pages

Run after adding an article or changing a category:
  python3 scripts/build_site.py
"""
import json
import os
import re
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://hclab16k.github.io/health-affiliate-site/"


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def write(path, text):
    if path.endswith(".html"):
        # link the home page by its canonical URL (directory), not index.html (indexing audit 2026-11-17)
        text = text.replace('href="index.html"', 'href="./"').replace('href="../index.html"', 'href="../"').replace('href=".././"', 'href="../"')
    full = os.path.join(ROOT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)


data = json.loads(read("scripts/site_data.json"))
cats = data["categories"]
# 同じ日付の記事は site_data で後に足したものを先に（新しい順）
arts = sorted(reversed(data["articles"]), key=lambda a: a["date"], reverse=True)
by_cat = {c["id"]: [a for a in arts if a.get("category") == c["id"]] for c in cats}  # an article with "category": null is a cross-category guide


def fmt_date(d):
    return d.replace("-", ".")


def cat_nav(prefix, current=None):
    links = "".join(
        f'<a href="{prefix}category/{c["id"]}.html"' + (' aria-current="page"' if c["id"] == current else "") + f'>{c["name"]}</a>'
        for c in cats)
    return f'<nav class="cat-nav" aria-label="カテゴリ"><div class="inner">{links}</div></nav>'


def card(a, prefix, hx="h3"):
    return (
        f'        <a class="card" href="{prefix}articles/{a["slug"]}.html">\n'
        f'          <div class="thumb"><img src="{prefix}images/thumbs/{a["slug"]}.svg" alt="" width="400" height="300" loading="lazy"><span class="tag">{a["tag"]}</span></div>\n'
        f'          <span class="date">公開 {fmt_date(a["date"])}' + (f' / 更新 {fmt_date(a["updated"])}' if a.get("updated") else '') + '</span>\n'
        f'          <{hx}>{a["title"]}</{hx}>\n'
        f'          <p>{a["desc"]}</p>\n'
        f'          <span class="more">+ 記事を読む</span>\n'
        f'        </a>\n'
    )


# ---------- index.html ----------
index = read("index.html")
panel = (
    '      <div class="panel">\n'
    '        <h2 id="topics-title"><span>Categories</span></h2>\n'
    '        <ul>\n'
    + "".join(
        f'          <li><a href="category/{c["id"]}.html">{c["name"]}<span class="count">{len(by_cat[c["id"]])}</span></a></li>\n'
        for c in cats
    )
    + '        </ul>\n'
    '      </div>\n'
)
index, n = re.subn(r'      <div class="panel">\n.*?      </div>\n(?=    </div>\n  </section>)', panel, index, count=1, flags=re.S)
assert n == 1, "panel not found"
latest = (
    '  <section class="articles">\n'
    '    <div class="wrap">\n'
    '      <h2 class="section-title"><span>比較・選び方のページ</span></h2>\n'
    '      <div class="category-grid">\n'
    + "".join(card(a, "") for c in data.get("compare_slugs", []) for a in arts if a["slug"] == c)
    + '      </div>\n'
    '      <h2 class="section-title"><span>最新記事</span></h2>\n'
    '      <div class="category-grid">\n'
    + "".join(card(a, "") for a in [b for b in arts if b["slug"] not in data.get("compare_slugs", [])][: data["latest_count"]])
    + '      </div>\n'
    '      <p class="all-cats">カテゴリから探す：'
    + " / ".join(f'<a href="category/{c["id"]}.html">{c["name"]}</a>' for c in cats)
    + '</p>\n'
    '    </div>\n'
    '  </section>\n'
)
index, n = re.subn(r'  <section class="articles">\n.*?  </section>\n', latest, index, count=1, flags=re.S)
assert n == 1, "articles section not found"
write("index.html", index)

# ---------- category pages ----------
head_src = read("about.html")
head = head_src[: head_src.index("<body>")]
head = re.sub(r'(href|src)="(?!https?:|//|#)([^"]+)"', r'\1="../\2"', head)
header = head_src[head_src.index("<header"): head_src.index("</header>") + len("</header>")]
header = re.sub(r'href="(?!https?:|//|#)([^"]+)"', r'href="../\1"', header)
footer = head_src[head_src.index("<footer"): head_src.index("</footer>") + len("</footer>")]
footer = re.sub(r'href="(?!https?:|//|#)([^"]+)"', r'href="../\1"', footer)

for c in cats:
    h = re.sub(r"<title>.*?</title>", f"<title>{c['name']}の記事一覧（{len(by_cat[c['id']])}本・出典つき） | 男の養生帖</title>", head)
    h = h.replace('<meta name="viewport"', f'<meta name="description" content="{c["lead"]}">\n<meta name="viewport"', 1)
    items = "".join(card(a, "../", "h2") for a in by_cat[c["id"]])
    page = (
        h + "<body>\n\n" + header + "\n\n"
        '<main class="category-page">\n'
        '  <div class="wrap">\n'
        f'    <span class="eyebrow">{c["label"]}</span>\n'
        f'    <h1>{c["name"]}</h1>\n'
        f'    <p class="lead">{c["lead"]}</p>\n'
        '    <div class="category-grid">\n'
        + items +
        '    </div>\n'
        '  </div>\n'
        '</main>\n\n' + footer + "\n\n</body>\n</html>\n"
    )
    write(f"category/{c['id']}.html", page)

# ---------- SEO head block (canonical, Open Graph, Twitter card, JSON-LD) ----------
import html as _html
import json as _json

STATIC_DESC = {
    "about.html": "「男の養生帖」の運営者情報。記事の作り方（一次情報の確認、AIの利用、監修なし）、広告の扱い、お問い合わせ先。",
    "disclosure.html": "「男の養生帖」の広告表記・掲載基準・免責事項。アフィリエイト広告の利用、記事内の表示、掲載の基準。",
    "privacy.html": "「男の養生帖」のプライバシーポリシー。個人情報、アクセス解析（Google アナリティクス）、Web フォント、アフィリエイトプログラムの扱い。",
}
ART = {a["slug"]: a for a in data["articles"]}
CATN = {c["id"]: c["name"] for c in cats}
PUBLISHER = {"@type": "Organization", "name": "男の養生帖", "logo": {"@type": "ImageObject", "url": SITE + "icon-512.png"}}


def page_url(f):
    return SITE if f == "index.html" else SITE + f


def seo_block(f, s):
    title = re.search(r"<title>(.*?)</title>", s, re.S).group(1).strip()
    m = re.search(r'<meta name="description" content="(.*?)"', s, re.S)
    desc = m.group(1) if m else _html.escape(STATIC_DESC[f], quote=True)
    url = page_url(f)
    is_article = f.startswith("articles/")
    lines = ["<!-- seo:start -->"]
    if not m:
        lines.append(f'<meta name="description" content="{desc}">')
    lines += [
        f'<link rel="canonical" href="{url}">',
        '<meta property="og:site_name" content="男の養生帖">',
        '<meta property="og:locale" content="ja_JP">',
        f'<meta property="og:type" content="{"article" if is_article else "website"}">',
        f'<meta property="og:title" content="{title}">',
        f'<meta property="og:description" content="{desc}">',
        f'<meta property="og:url" content="{url}">',
        f'<meta property="og:image" content="{SITE}images/og.png">',
        '<meta name="twitter:card" content="summary_large_image">',
    ]
    ld = None
    if is_article:
        a = ART[f[len("articles/"):-len(".html")]]
        ld = [{
            "@context": "https://schema.org", "@type": "Article", "headline": _html.unescape(title),
            "description": _html.unescape(desc), "inLanguage": "ja", "mainEntityOfPage": url,
            "datePublished": a["date"], "dateModified": a.get("updated") or a["date"],
            "author": {"@type": "Organization", "name": "男の養生帖 編集部"}, "publisher": PUBLISHER,
            "image": SITE + "images/og.png",
        }, {
            "@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "男の養生帖", "item": SITE},
            ] + ([{"@type": "ListItem", "position": 2, "name": CATN[a["category"]], "item": f"{SITE}category/{a['category']}.html"}] if a.get("category") else []) + [
                {"@type": "ListItem", "position": 3 if a.get("category") else 2, "name": _html.unescape(title), "item": url},
            ]}]
    elif f == "index.html":
        ld = [{"@context": "https://schema.org", "@type": "WebSite", "name": "男の養生帖", "url": SITE, "inLanguage": "ja"}]
    if ld:
        for obj in ld:
            lines.append('<script type="application/ld+json">' + _json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "</script>")
    lines.append("<!-- seo:end -->")
    return "\n".join(lines)


# ---------- article page parts: breadcrumb, byline, table of contents, same-category links ----------
import sys as _sys
_sys.path.insert(0, os.path.join(ROOT, "scripts"))
from x_post import article_has_ad_links  # noqa: E402

NO_AUTO_LINKS = {"aga-selfcare-vs-clinic"}  # clinic page: links to/from it are placed by hand after review (0025 ⑨, backlog #33)


def strip_tags(t):
    return re.sub(r"<[^>]+>", "", t).strip()


def plain_slugs():
    out = set()
    for a in data["articles"]:
        path = f"articles/{a['slug']}.html"
        if a["slug"] in NO_AUTO_LINKS or not os.path.exists(os.path.join(ROOT, path)):
            continue
        if not article_has_ad_links(os.path.join(ROOT, path)):
            out.add(a["slug"])
    return out


PLAIN = plain_slugs()


def article_parts(f, s):
    slug = f[len("articles/"):-len(".html")]
    a = ART[slug]
    s = re.sub(r"<!-- (crumbs|toc|samecat):start -->.*?<!-- \1:end -->\n[ \t]*", "", s, flags=re.S)
    s = re.sub(r"\n[ \t]*<!-- byline:start -->.*?<!-- byline:end -->", "", s, flags=re.S)
    # breadcrumb (visible; JSON-LD already in the seo block)
    crumbs = '<a href="../index.html">男の養生帖</a>'
    if a.get("category"):
        crumbs += f' &rsaquo; <a href="../category/{a["category"]}.html">{CATN[a["category"]]}</a>'
    crumbs += f' &rsaquo; <span>{a["title"]}</span>'
    s = s.replace("  <article>", f'  <!-- crumbs:start --><nav class="crumbs" aria-label="パンくずリスト">{crumbs}</nav><!-- crumbs:end -->\n  <article>', 1)
    # byline right after the h1
    by = f'公開 {fmt_date(a["date"])}' + (f'（更新 {fmt_date(a["updated"])}）' if a.get("updated") and a["updated"] != a["date"] else "")
    by += ' ・ <a href="../about.html">男の養生帖 編集部</a>（記事の作り方）'
    s = re.sub(r"(<h1[^>]*>.*?</h1>)", lambda m: m.group(1) + f'\n    <!-- byline:start --><p class="byline">{by}</p><!-- byline:end -->', s, count=1, flags=re.S)
    # ids for h2 without one, then a table of contents before the first h2
    n = [0]
    def add_id(m):
        n[0] += 1
        return f'<h2 id="sec-{n[0]}"' + m.group(1)
    s = re.sub(r"<h2(?![^>]*\bid=)([^>]*>)", add_id, s)
    heads = [(i, strip_tags(t)) for i, t in re.findall(r'<h2[^>]*\bid="([^"]+)"[^>]*>(.*?)</h2>', s, flags=re.S)]
    if len(heads) >= 3:
        lis = "".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in heads)
        toc = f'<!-- toc:start --><nav class="toc" aria-label="目次"><p class="toc-title">目次</p><ol>{lis}</ol></nav><!-- toc:end -->\n    '
        # after the "先に要点" summary if the article starts with one (style guide 6章), else before the first h2
        skip = 1 if heads and heads[0][1].startswith("先に要点") else 0
        lis = "".join(f'<li><a href="#{i}">{t}</a></li>' for i, t in heads[skip:])
        toc = f'<!-- toc:start --><nav class="toc" aria-label="目次"><p class="toc-title">目次</p><ol>{lis}</ol></nav><!-- toc:end -->\n    '
        cnt = [0]
        def put(m):
            cnt[0] += 1
            return m.group(1) + toc + m.group(2) if cnt[0] == skip + 1 else m.group(0)
        s = re.sub(r"(\n\s*)(<h2[^>]*\bid=)", put, s)
    # same-category links (only between articles without ad links; never on/to the clinic page)
    if slug in PLAIN and a.get("category"):
        same = [b for b in arts if b.get("category") == a["category"] and b["slug"] != slug and b["slug"] in PLAIN]
        if same:
            lis = "".join(f'<li><a href="{b["slug"]}.html">{b["title"]}</a></li>' for b in same)
            block = f'<!-- samecat:start --><section class="samecat"><h2 class="samecat-title">{CATN[a["category"]]}の記事</h2><ul>{lis}</ul></section><!-- samecat:end -->\n    '
            s = s.replace('<div class="disclaimer">', block + '<div class="disclaimer">', 1)
    return s


# ---------- category bar on every page ----------
files = [f for f in subprocess.check_output(["git", "ls-files", "*.html"], cwd=ROOT).decode().split() if not f.startswith("org/")]  # org/ is internal (not served)
files = sorted(set(files) | {f"category/{c['id']}.html" for c in cats})
for f in files:
    if f.startswith("google"):
        continue
    s = read(f)
    prefix = "../" if "/" in f else ""
    current = f[len("category/"):-len(".html")] if f.startswith("category/") else None
    nav = cat_nav(prefix, current)
    s = re.sub(r'\n?<nav class="cat-nav".*?</nav>', "", s, flags=re.S)
    s = s.replace("</header>", "</header>\n" + nav, 1)
    if f.startswith("articles/"):
        s = article_parts(f, s)
    s = re.sub(r"\n?<!-- seo:start -->.*?<!-- seo:end -->", "", s, flags=re.S)
    s = s.replace("</head>", seo_block(f, s) + "\n</head>", 1)
    write(f, s)

# ---------- sitemap ----------
urls = [(SITE, max(a.get("updated") or a["date"] for a in data["articles"])), (SITE + "about.html", None), (SITE + "disclosure.html", None), (SITE + "privacy.html", None)]
urls += [(SITE + p["file"], p.get("updated")) for p in data.get("pages", [])]
urls += [(f"{SITE}category/{c['id']}.html", max([a.get("updated") or a["date"] for a in by_cat[c["id"]]] or [None])) for c in cats]
urls += [(f"{SITE}articles/{a['slug']}.html", a.get("updated") or a["date"]) for a in sorted(data["articles"], key=lambda a: a["date"])]
sm = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
for loc, lm in urls:
    sm += f"  <url><loc>{loc}</loc>" + (f"<lastmod>{lm}</lastmod>" if lm else "") + "</url>\n"
sm += "</urlset>\n"
write("sitemap.xml", sm)
print("categories:", {c["id"]: len(by_cat[c["id"]]) for c in cats}, "latest:", [a["slug"] for a in arts[: data["latest_count"]]])
