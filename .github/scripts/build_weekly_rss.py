#!/usr/bin/env python3
"""Builds Asset/data/weekly-briefs.xml, a combined RSS 2.0 feed of every ShipPaulJobs weekly
brief across all six series (AI, Cyber, Regulatory, Market Trend, Maritime Jobs, Orders).

This single feed is what the "Maritime Weekly" newsletter points at: Buttondown's RSS
automation polls this URL and sends a weekly digest to subscribers. Blogger label feeds
can only be queried one label at a time (labels combine as AND, not OR), so we fetch each
label's summary feed and merge them here, newest first.

The file is kept as-is when the blog looks unreachable, and rewritten only when its contents
change (item stamps come from the posts, not the clock, so an unchanged set of posts yields a
byte-identical file and no spurious git churn / no duplicate newsletter send).

Designed to run in GitHub Actions (same runner as build_brief_calendar.py), not on a laptop,
to avoid tripping Google's "unusual traffic" block from repeated feed fetches.
"""
import html
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

FEED = "https://www.shippauljobs.com/feeds/posts/summary/-/%s?alt=json&max-results=150"
OUT = pathlib.Path("Asset/data/weekly-briefs.xml")

# Exact Blogger label strings for the six weekly brief series (verified against the
# Maritime Weekly page). Order here does not matter; items are sorted by publish date.
LABELS = [
    "AI Brief",
    "Cyber Brief",
    "Regulatory Brief",
    "Market Trend Brief",
    "Maritime Jobs Brief",
    "Orders Brief",
]

MAX_ITEMS = 40  # most recent N across all series; one weekly digest never needs more
SITE = "https://www.shippauljobs.com"
WEEKLY_PAGE = SITE + "/p/maritime-weekly.html"
TITLE = "ShipPaulJobs Maritime Weekly"
DESCRIPTION = ("Weekly maritime intelligence briefs from ShipPaulJobs: AI, cybersecurity, "
               "regulatory, market trends, jobs and newbuilding orders.")

TAGS = re.compile(r"<[^>]+>")


def fetch(label):
    url = FEED % urllib.parse.quote(label)
    req = urllib.request.Request(url, headers={"User-Agent": "ShipPaulJobs weekly RSS builder"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["feed"].get("entry", [])


def clean_summary(raw, limit=500):
    """Blogger summary feed returns truncated raw HTML; strip tags to a plain-text snippet."""
    text = raw or ""
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)   # complete HTML comments
    text = re.sub(r"<!--.*$", " ", text, flags=re.S)       # truncated/unclosed comment (feed cut mid-comment)
    text = TAGS.sub(" ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "\u2026"
    return text


def rfc822(iso):
    # 2026-11-23T09:12:00.001+09:00 -> Mon, 23 Nov 2026 00:12:00 +0000
    dt = datetime.fromisoformat(re.sub(r"\.\d+", "", iso))
    return dt.astimezone(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")


def collect():
    items = []
    seen = set()
    for label in LABELS:
        for e in fetch(label):
            link = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), "")
            if not link or link in seen:
                continue
            seen.add(link)
            published = e.get("published", {}).get("$t", "")
            items.append({
                "title": e["title"]["$t"],
                "link": link,
                "published": published,
                "summary": clean_summary(e.get("summary", {}).get("$t", "")),
                "series": label,
                "sortkey": published,
            })
    items.sort(key=lambda it: it["sortkey"], reverse=True)
    return items[:MAX_ITEMS]


def esc(value):
    return html.escape(str(value or ""), quote=True)


def build_xml(items):
    now = datetime.now(timezone.utc).strftime("%a, %d %b %Y %H:%M:%S +0000")
    last_build = rfc822(items[0]["published"]) if items else now
    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">')
    out.append("  <channel>")
    out.append("    <title>%s</title>" % esc(TITLE))
    out.append("    <link>%s</link>" % esc(WEEKLY_PAGE))
    out.append('    <atom:link href="%s" rel="self" type="application/rss+xml"/>'
               % esc(SITE + "/weekly-briefs.xml"))
    out.append("    <description>%s</description>" % esc(DESCRIPTION))
    out.append("    <language>en</language>")
    out.append("    <lastBuildDate>%s</lastBuildDate>" % last_build)
    for it in items:
        out.append("    <item>")
        out.append("      <title>%s</title>" % esc(it["title"]))
        out.append("      <link>%s</link>" % esc(it["link"]))
        out.append('      <guid isPermaLink="true">%s</guid>' % esc(it["link"]))
        out.append("      <category>%s</category>" % esc(it["series"]))
        if it["published"]:
            out.append("      <pubDate>%s</pubDate>" % rfc822(it["published"]))
        out.append("      <description>%s</description>" % esc(it["summary"]))
        out.append("    </item>")
    out.append("  </channel>")
    out.append("</rss>")
    return "\n".join(out) + "\n"


def main():
    try:
        items = collect()
    except Exception as exc:  # network / blog unreachable: keep existing file
        print("weekly RSS: fetch failed (%s); keeping existing file" % exc, file=sys.stderr)
        return 0
    if not items:
        print("weekly RSS: no brief items found; keeping existing file", file=sys.stderr)
        return 0
    xml = build_xml(items)
    if OUT.exists() and OUT.read_text(encoding="utf-8") == xml:
        print("weekly RSS: unchanged (%d items)" % len(items))
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(xml, encoding="utf-8")
    print("weekly RSS: wrote %s (%d items)" % (OUT, len(items)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
