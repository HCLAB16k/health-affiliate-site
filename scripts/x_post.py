#!/usr/bin/env python3
"""Post today's queued announcements to X (formerly Twitter).

Reads org/social/queue/*.json and posts every item whose "date" equals today's
date in Japan time and whose "kind" matches --kind. Two kinds:
  link (default): an article announcement that contains the article URL.
  fact: a short fact from a published article, with no URL (cheaper on the
        X API and usually more engaging). "article" names the source article. Stateless by design: it runs once a day from GitHub
Actions (see .github/workflows/x-post.yml, decision D0010).

Credentials come only from environment variables (GitHub Actions secrets):
X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET.

Usage:
  python3 scripts/x_post.py              # post today's items
  python3 scripts/x_post.py --dry-run    # print what would be posted
  python3 scripts/x_post.py --date 2026-10-05 --dry-run
  python3 scripts/x_post.py --kind fact --dry-run
"""
import argparse
import base64
import datetime
import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

QUEUE_GLOB = "org/social/queue/*.json"
ENDPOINT = "https://api.x.com/2/tweets"
SITE_PREFIX = "https://hclab16k.github.io/health-affiliate-site/"
JST = datetime.timezone(datetime.timedelta(hours=9))
URL_RE = re.compile(r"https?://\S+")


def weighted_length(text):
    """Approximate X's weighted length: URLs count 23, CJK and other
    non-Latin characters count 2, everything else 1."""
    length = 0
    for m in URL_RE.finditer(text):
        length += 23
    rest = URL_RE.sub("", text)
    for ch in rest:
        cp = ord(ch)
        if cp <= 0x10FF or 0x2000 <= cp <= 0x200D or 0x2010 <= cp <= 0x201F or 0x2032 <= cp <= 0x2037:
            length += 1
        else:
            length += 2
    return length


def load_items(date, kind="link"):
    items, upcoming = [], []
    for path in sorted(glob.glob(QUEUE_GLOB)):
        with open(path, encoding="utf-8") as f:
            item = json.load(f)
        if item.get("date", "") < date:
            continue  # already posted; past items are not re-validated
        problems = validate(item)
        if problems:
            raise SystemExit(f"{path}: " + "; ".join(problems))
        if item["date"] == date and item.get("kind", "link") == kind:
            items.append((path, item))
        upcoming.append(item)
    for w in rotation_warnings(upcoming):
        print("WARNING (style guide v2 rotation):", w)
    return items


def _first_line(item):
    return item["text"].removeprefix("#PR ").split("\n")[0].strip()


def _is_question(item):
    """R2: type Q or I always counts; otherwise a first line ending in ？ counts."""
    return item.get("type") in ("Q", "I") or _first_line(item).endswith("？")


def _first_char_class(item):
    """R5: class of the first character of the first line (style guide 3章)."""
    line = _first_line(item)
    if not line:
        return None
    c = line[0]
    if c.isdigit():
        return "digit"
    if c in "「":
        return "kagi"
    if c in "【":
        return "sumitsuki"
    if c.isascii() and c.isalpha():
        return "latin"
    if "\u30a0" <= c <= "\u30ff":
        return "katakana"
    if "\u3040" <= c <= "\u309f":
        return "hiragana"
    if "\u4e00" <= c <= "\u9fff":
        return "kanji"
    return None


def rotation_warnings(upcoming):
    """Style guide v2 (0053): vary the post type and the first line.
    Warnings only, so a rotation slip never blocks posting; --check makes them fatal."""
    seq = sorted(upcoming, key=lambda i: (i["date"], i.get("kind", "link") == "link"))
    out = []
    for a, b in zip(seq, seq[1:]):
        if a.get("type") and a.get("type") == b.get("type"):
            out.append(f'{a["date"]} and {b["date"]} both use type {a["type"]}')
    for i in range(len(seq)):
        last5 = seq[max(0, i - 4): i + 1]
        if len(last5) == 5 and sum(_is_question(x) for x in last5) > 2:
            out.append(f'more than 2 question posts (type Q/I or first line ending in ？) in the 5 posts up to {seq[i]["date"]}')
    for a, b in zip(seq, seq[1:]):
        ca, cb = _first_char_class(a), _first_char_class(b)
        if ca and ca == cb:
            out.append(f'{a["date"]} and {b["date"]} both start with {ca} (R5)')
    for x in seq:
        if x["date"] >= "2026-10-30" and not x.get("type"):
            out.append(f'{x["date"]} {x["article"]} has no "type"')
    return out


def validate(item):
    problems = []
    for key in ("date", "article", "text"):
        if not isinstance(item.get(key), str) or not item[key].strip():
            problems.append(f"missing {key}")
    if problems:
        return problems
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["date"]):
        problems.append("date must be YYYY-MM-DD")
    kind = item.get("kind", "link")
    if kind not in ("link", "fact"):
        problems.append('kind must be "link" or "fact"')
    elif kind == "link" and SITE_PREFIX not in item["text"]:
        problems.append("text must contain the article URL")
    elif kind == "fact":
        if URL_RE.search(item["text"]):
            problems.append("a fact post must not contain a URL")
        if "#PR" in item["text"] or article_has_ad_links(item["article"]):
            problems.append("a fact post must come from an article without affiliate links")
        if not os.path.exists(item["article"]):
            problems.append(f"source article {item['article']} not found")
    if weighted_length(item["text"]) > 280:
        problems.append(f"text too long ({weighted_length(item['text'])} > 280)")
    if kind == "link" and article_has_ad_links(item["article"]) and "#PR" not in item["text"]:
        problems.append(f"{item['article']} renders affiliate links but the text has no #PR")
    return problems


AD_DOMAINS = ("a8.net", "amazon.co.jp", "amzn.to", "amzn.asia", "afi-b.com",
              "moshimo.com", "rakuten.co.jp", "valuecommerce.com")


def article_has_ad_links(article):
    """True if the article renders a CTA, a rel="sponsored" link, or a link to
    an ASP/shop domain outside HTML comments (checked at posting time, so a
    restored affiliate-box is caught). Plain source links to public bodies do
    not count."""
    if not os.path.exists(article):
        raise SystemExit(f"article not found: {article}")
    with open(article, encoding="utf-8") as f:
        html = re.sub(r"<!--.*?-->", "", f.read(), flags=re.S)
    if 'class="cta-btn"' in html:
        return True
    for tag in re.findall(r"<a\s[^>]*>", html):
        if re.search(r'rel="[^"]*sponsored', tag):
            return True
        m = re.search(r'href="(?:https?:)?//([^/"]+)', tag)
        if m and any(m.group(1) == d or m.group(1).endswith("." + d) for d in AD_DOMAINS):
            return True
    return False


def pct(s):
    return urllib.parse.quote(s, safe="~")


def oauth_header(method, url, key, key_secret, token, token_secret):
    params = {
        "oauth_consumer_key": key,
        "oauth_nonce": secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": str(int(time.time())),
        "oauth_token": token,
        "oauth_version": "1.0",
    }
    # JSON body is not part of the signature base string.
    param_str = "&".join(f"{pct(k)}={pct(v)}" for k, v in sorted(params.items()))
    base = "&".join([method.upper(), pct(url), pct(param_str)])
    signing_key = f"{pct(key_secret)}&{pct(token_secret)}"
    digest = hmac.new(signing_key.encode(), base.encode(), hashlib.sha1).digest()
    params["oauth_signature"] = base64.b64encode(digest).decode()
    return "OAuth " + ", ".join(f'{pct(k)}="{pct(v)}"' for k, v in sorted(params.items()))


def post(text, creds):
    body = json.dumps({"text": text}).encode("utf-8")
    req = urllib.request.Request(ENDPOINT, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", oauth_header("POST", ENDPOINT, *creds))
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--date", help="override date (YYYY-MM-DD, Japan time)")
    ap.add_argument("--kind", choices=("link", "fact"), default="link")
    ap.add_argument("--check", action="store_true", help="validate the queue and fail on rotation warnings")
    ap.add_argument("--window", help="post only if the Japan-time hour is within START-END (e.g. 19-23)")
    args = ap.parse_args()

    if args.window and not args.date:
        start, end = (int(x) for x in args.window.split("-"))
        hour = datetime.datetime.now(JST).hour
        if not start <= hour <= end:
            print(f"outside posting window {args.window} JST (now {hour}h); skipping")
            return 0

    date = args.date or datetime.datetime.now(JST).date().isoformat()
    if args.check:
        load_items(date, args.kind)
        upcoming = []
        for path in sorted(glob.glob(QUEUE_GLOB)):
            with open(path, encoding="utf-8") as f:
                item = json.load(f)
            if item.get("date", "") >= date:
                upcoming.append(item)
        bad = rotation_warnings(upcoming)
        print("queue OK" if not bad else f"{len(bad)} rotation problem(s)")
        return 1 if bad else 0
    items = load_items(date, args.kind)
    print(f"date={date} kind={args.kind} items={len(items)}")
    if not items:
        return 0

    names = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")
    creds = tuple(os.environ.get(n, "") for n in names)
    if args.dry_run or not all(creds):
        if not args.dry_run:
            print("credentials not set; skipping (dry run)")
        for path, item in items:
            print(f"--- {path} ({weighted_length(item['text'])}/280)\n{item['text']}")
        return 0

    failed = 0
    for path, item in items:
        status, text = post(item["text"], creds)
        print(f"{path}: HTTP {status}")
        if status == 201:
            continue
        if status == 403 and "duplicate" in text.lower():
            print("  already posted (duplicate); skipping")
            continue
        print(f"  error: {text[:500]}")
        failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
