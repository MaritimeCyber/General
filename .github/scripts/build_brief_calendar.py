#!/usr/bin/env python3
"""Builds Asset/data/weekly-briefs.ics, the subscribable calendar of AI Brief and Cyber Brief issues.

Each published issue becomes an all-day event on its publish date, linking to the post.
Readers subscribe to the raw GitHub URL from the home page (Outlook, Google, Apple), so new
issues show up in their calendars after their app refreshes. The file is kept when the blog
looks unreachable, and rewritten only when its contents change (stamps come from the posts,
not the clock, so an unchanged feed gives an identical file).
"""
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request

FEED = "https://www.shippauljobs.com/feeds/posts/summary/-/%s?alt=json&max-results=150"
OUT = pathlib.Path("Asset/data/weekly-briefs.ics")
LABELS = [("AI Brief", "AI Brief"), ("Cyber Brief", "Cyber Brief")]
# One file per brief as well, for the subscribe buttons on /p/ai-brief.html and /p/cyber-brief.html
SPLIT = [
    ("AI Brief", pathlib.Path("Asset/data/weekly-ai-brief.ics"),
     "Every ShipPaulJobs AI Brief issue on its publish date\\, with a link to read it. https://www.shippauljobs.com/p/ai-brief.html"),
    ("Cyber Brief", pathlib.Path("Asset/data/weekly-cyber-brief.ics"),
     "Every ShipPaulJobs Cyber Brief issue on its publish date\\, with a link to read it. https://www.shippauljobs.com/p/cyber-brief.html"),
]
PREFIX = re.compile(r"^ShipPaulJobs Weekly (Cyber|AI) Brief,[^:]*:\s*")
SUFFIX = re.compile(r"\s*\|\s*[^|]*Brief[^|]*$")  # 2026-12-11: titles now end with " | ShipPaulJobs ... Brief, <Month> Week <W>, <YYYY>"
WEEK = re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+Week\s+(\d)[^0-9]*(\d{4})")


def fetch(label):
    url = FEED % urllib.parse.quote(label)
    req = urllib.request.Request(url, headers={"User-Agent": "ShipPaulJobs brief calendar builder"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["feed"].get("entry", [])


def text(value):
    value = str(value or "")
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def fold(line):
    out, raw = [], line.encode("utf-8")
    while len(raw) > 73:
        cut = 73
        while cut > 0 and (raw[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(raw[:cut].decode("utf-8"))
        raw = b" " + raw[cut:]
    out.append(raw.decode("utf-8"))
    return "\r\n".join(out)


def stamp(iso):
    # 2026-11-23T09:12:00.001+09:00 -> 20261123T001200Z
    from datetime import datetime, timezone
    dt = datetime.fromisoformat(re.sub(r"\.\d+", "", iso))
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def events(label, name):
    from datetime import date, timedelta
    rows = []
    for e in fetch(label):
        link = next((l["href"] for l in e.get("link", []) if l.get("rel") == "alternate"), "")
        title = e["title"]["$t"]
        day = date.fromisoformat(e["published"]["$t"][:10])
        m = WEEK.search(title)
        week = "%s %s, Week %s" % (m.group(1), m.group(3), m.group(2)) if m else ""
        post_id = (re.search(r"post-(\d+)", e["id"]["$t"]) or [None, day.strftime("%Y%m%d") + name])[1]
        rows.append((day, [
            "BEGIN:VEVENT",
            "UID:%s@shippauljobs.com" % post_id,
            "DTSTAMP:%s" % stamp(e["updated"]["$t"]),
            "LAST-MODIFIED:%s" % stamp(e["updated"]["$t"]),
            "DTSTART;VALUE=DATE:%s" % day.strftime("%Y%m%d"),
            "DTEND;VALUE=DATE:%s" % (day + timedelta(days=1)).strftime("%Y%m%d"),
            "SUMMARY:%s" % text("[%s] %s" % (name, SUFFIX.sub("", PREFIX.sub("", title)))),
            "DESCRIPTION:%s" % text("%s\n%s\nRead it on ShipPaulJobs: %s" % (title, week, link)),
            "URL:%s" % link,
            "CATEGORIES:%s" % text(name),
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]))
    return rows


def write(path, name, desc, rows):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ShipPaulJobs//Weekly Briefs//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:%s" % name,
        "X-WR-CALDESC:%s" % desc,
        "X-PUBLISHED-TTL:PT6H",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
    ]
    for _, _, ev in sorted(rows, key=lambda r: r[0], reverse=True):
        lines.extend(ev)
    lines.append("END:VCALENDAR")
    body = ("\r\n".join(fold(l) for l in lines) + "\r\n").encode("utf-8")
    if path.exists() and path.read_bytes() == body:
        print("%s: unchanged (%d issues)" % (path.name, len(rows)))
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    print("%s: wrote %d issues" % (path.name, len(rows)))


def main():
    try:
        rows = [(day, name, ev) for label, name in LABELS for day, ev in events(label, name)]
    except Exception as exc:  # blog unreachable: keep the last good files
        print("brief calendar: feed error, keeping old files:", exc)
        return 0
    if not rows:
        print("brief calendar: no issues found, keeping old files")
        return 0
    write(OUT, "ShipPaulJobs Weekly Briefs",
          "Every ShipPaulJobs AI Brief and Cyber Brief issue on its publish date\\, with a link to read it. https://www.shippauljobs.com/", rows)
    for name, path, desc in SPLIT:
        part = [r for r in rows if r[1] == name]
        if part:
            write(path, "ShipPaulJobs " + name, desc, part)
    return 0


if __name__ == "__main__":
    sys.exit(main())
