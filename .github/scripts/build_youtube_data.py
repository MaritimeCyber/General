#!/usr/bin/env python3
"""Builds Asset/data/youtube.json, the video list of the home page's B2 panel.

Browsers cannot read the channel's RSS feed directly (CORS), and the free relays
answer with outdated lists or slowly. Shorts are included. When YouTube cannot be
read the existing file is kept and the run still succeeds, so the other feeds are
committed as usual. The file is rewritten only when the videos change.
"""
import json
import pathlib
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET

FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=UCE6ejkdt-zm35leDLHAAzpg"
OUT = pathlib.Path("Asset/data/youtube.json")
NS = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}


def fetch():
    for attempt in range(3):
        try:
            req = urllib.request.Request(FEED, headers={"User-Agent": "Mozilla/5.0 (ShipPaulJobs feed builder)"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                return ET.fromstring(resp.read())
        except Exception as err:
            print("FAILED youtube (try %d): %s" % (attempt + 1, err), file=sys.stderr)
            if attempt < 2:
                time.sleep(5)
    return None


def rows(root):
    out = []
    for entry in root.findall("a:entry", NS):
        link = entry.find("a:link", NS)
        title = " ".join((entry.findtext("a:title", "", NS)).split())
        if link is None or not link.get("href") or not title:
            continue
        out.append({
            "title": title,
            "link": link.get("href"),
            "pubDate": entry.findtext("a:published", "", NS),
            "description": " ".join(entry.findtext("m:group/m:description", "", NS).split())[:300],
        })
    return sorted(out, key=lambda row: row["pubDate"], reverse=True)


def main():
    root = fetch()
    items = rows(root) if root is not None else []
    if not items:
        print("::warning::youtube.json: nothing fetched; keeping the existing file.")
        return 0
    if OUT.exists() and json.loads(OUT.read_text(encoding="utf-8")).get("items") == items:
        print("youtube.json: no change.")
        return 0
    updated = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    OUT.write_text(json.dumps({"updated": updated, "items": items}, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    print("youtube.json: %d videos" % len(items))
    return 0


if __name__ == "__main__":
    sys.exit(main())
