#!/usr/bin/env python3
"""Builds Asset/data/search-index.json (ShipJobs bot) and Asset/data/post-meta.json (theme).

The blog's site feed is set to "Short", so it carries no post bodies. This script lists
posts from the summary feed and reads each post's public page instead, only when the post
is new or its "updated" stamp changed (earlier results are reused otherwise).

post-meta.json holds, per post id, only what the theme used to take from the full feed:
  a  = the author's member <img> tag (Asset/img/member/...)
  im = the first other image URL (list thumbnails)
  yt = the first YouTube video id
  d  = the post's data lines (<!--RW|...-->, <!--MT|...-->, <!--TI|...-->)
  s  = a short plain-text preview
  up = the post's "updated" stamp (cache key)
Files are kept when the blog looks unreachable, and rewritten only when they change.
"""
import html
import json
import pathlib
import re
import sys
import time
import urllib.request

FEED = "https://www.shippauljobs.com/feeds/posts/summary?alt=json&max-results=150&start-index=%d"
INDEX = pathlib.Path("Asset/data/search-index.json")
META = pathlib.Path("Asset/data/post-meta.json")
SOURCES = pathlib.Path(".github/search-sources.json")
UA = {"User-Agent": "ShipPaulJobs post data builder"}
MIN_POSTS = 100
CHUNK_CHARS = 700
MAX_POST_CHARS = 15000
PREVIEW_CHARS = 400
DOC_TYPES = {".pdf", ".docx", ".doc", ".pptx", ".xlsx"}
DATA_LINE = re.compile(r"<!--(?:RW|MT|TI)\|[\s\S]*?-->")
MEMBER_IMG = re.compile(r"<img\s[^>]*Asset/img/member/[^>]*>", re.I)
IMG_SRC = re.compile(r"<img\s[^>]*src=[\"']([^\"']+)[\"']", re.I)
YT = re.compile(r"(?:youtube\.com/embed/|youtu\.be/)([a-zA-Z0-9_-]{11})")
TOKEN = re.compile(r"<!--[\s\S]*?-->|<script\b[\s\S]*?</script>|<style\b[\s\S]*?</style>|<(/?)div\b[^>]*>", re.I)


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as resp:
        return resp.read().decode("utf-8", "replace")


def list_posts():
    posts, start = [], 1
    while True:
        entries = json.loads(get(FEED % start))["feed"].get("entry", [])
        if not entries:
            return posts
        posts.extend(entries)
        start += len(entries)
        time.sleep(0.5)


def post_body(page, pid):
    """Inner HTML of <div ... id='post-body-PID'>, found by matching its closing </div>."""
    m = re.search(r"<div[^>]*id=['\"]post-body-%s['\"][^>]*>" % pid, page)
    if not m:
        return None
    depth, pos = 1, m.end()
    for t in TOKEN.finditer(page, pos):
        if t.group(1) is None and not t.group(0).lower().startswith("<div"):
            continue
        depth += -1 if t.group(1) == "/" else 1
        if depth == 0:
            return page[m.end():t.start()]
    return None


def to_text(markup):
    markup = re.sub(r"(?is)<(style|script)\b.*?</\1>|<!--.*?-->", " ", markup)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", markup))).strip()


def chunks(text):
    out, cur = [], ""
    for part in re.split(r"(?<=[.!?。])\s+", text[:MAX_POST_CHARS]):
        if cur and len(cur) + len(part) > CHUNK_CHARS:
            out.append(cur)
            cur = ""
        cur = (cur + " " + part).strip()
    if cur:
        out.append(cur)
    return [c[:CHUNK_CHARS * 2] for c in out]


NUM_ENTITY = re.compile(r"&#(x[0-9a-fA-F]+|\d+);")


def as_feed(markup):
    """The rendered page differs from the feed's raw HTML in three small ways; undo them."""
    markup = markup.replace(' loading="lazy"', "")
    markup = re.sub(r"(/(?:s\d+|w\d+-h\d+)[^/]*?)-rw/", r"\1/", markup)
    return NUM_ENTITY.sub(lambda m: chr(int(m.group(1)[1:], 16) if m.group(1)[0] == "x" else int(m.group(1))), markup)


def meta_of(body, updated):
    body = as_feed(body)
    m = {"up": updated}
    member = MEMBER_IMG.search(body)
    if member:
        m["a"] = member.group(0)
    for src in IMG_SRC.findall(body):
        if "Asset/img/member/" not in src:
            m["im"] = src
            break
    yt = YT.search(body)
    if yt:
        m["yt"] = yt.group(1)
    lines = DATA_LINE.findall(body)
    if lines:
        m["d"] = "\n".join(lines)
    text = to_text(body)
    if text:
        m["s"] = text[:PREVIEW_CHARS]
    return m, chunks(text)


def catalog():
    config = json.loads(SOURCES.read_text(encoding="utf-8"))
    rows = []
    for entry in config["catalog"]:
        for path in sorted(pathlib.Path(entry["folder"]).rglob("*")):
            if path.suffix.lower() not in DOC_TYPES or any(x in str(path) for x in entry["exclude"]):
                continue
            rows.append({"t": re.sub(r"[_]+", " ", path.stem).strip(), "u": entry["link"], "s": entry["source"]})
    return rows


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save(path, data, compare):
    old = load(path)
    if old and all(old.get(k) == data.get(k) for k in compare):
        print("%s: unchanged" % path.name)
        return
    data["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("%s: written" % path.name)


def main():
    try:
        entries = list_posts()
    except Exception as exc:
        print("post data: feed error, keeping old files:", exc, file=sys.stderr)
        return 0
    if len(entries) < MIN_POSTS:
        print("Only %d posts listed; keeping the existing files." % len(entries), file=sys.stderr)
        return 0
    old_meta = load(META).get("posts", {})
    old_chunks = {p["u"]: p.get("c", []) for p in load(INDEX).get("posts", [])}
    meta, posts, fetched, failed = {}, [], 0, 0
    for e in entries:
        pid = e["id"]["$t"].split("post-")[-1]
        link = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), "")
        if not link:
            continue
        updated = e["updated"]["$t"]
        prev = old_meta.get(pid)
        if prev and prev.get("up") == updated and link in old_chunks:
            meta[pid], c = prev, old_chunks[link]
        else:
            body = None
            try:
                body = post_body(get(link), pid)
                fetched += 1
                time.sleep(0.3)
            except Exception as exc:
                print("page error %s: %s" % (link, exc), file=sys.stderr)
            if body is None:
                failed += 1
                if prev:
                    meta[pid], c = prev, old_chunks.get(link, [])
                else:
                    c = []
            else:
                meta[pid], c = meta_of(body, updated)
        posts.append({
            "t": html.unescape(e["title"]["$t"]).strip(),
            "u": link,
            "d": e["published"]["$t"][:10],
            "l": [x["term"] for x in e.get("category", [])],
            "c": c,
        })
    print("%d posts listed, %d pages read, %d unreadable" % (len(entries), fetched, failed))
    posts.sort(key=lambda p: p["d"], reverse=True)
    save(INDEX, {"posts": posts, "docs": catalog()}, ("posts", "docs"))
    save(META, {"posts": meta}, ("posts",))
    return 0


if __name__ == "__main__":
    sys.exit(main())
