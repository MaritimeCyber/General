#!/usr/bin/env python3
"""Builds Asset/data/regulatory-market-watch.ics, the subscribable calendar behind the home
Regulatory Watch | Market Trend calendar.

Regulatory Watch items come from the RW lines of "Regulatory Brief" posts
(<!--RW|date|org|group|topics|type|id|title|download-->, read via post-meta.json) and become all-day events on
their date. Market Trend events come from the MT lines of "Market Trend Brief" posts
(<!--MT|start|end|org|group|topics|format|mode|place||id|title|url-->) and span their
start to end dates, so upcoming events reach subscribers ahead of time.
The file is kept when the blog looks unreachable, and rewritten only when it changes.
"""
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

FEED = "https://www.shippauljobs.com/feeds/posts/summary/-/%s?alt=json&max-results=150"
# The site feed is "Short" (no post bodies); the data lines come from post-meta.json,
# which build_post_data.py builds from the post pages earlier in the same run.
META = pathlib.Path("Asset/data/post-meta.json")
OUT = pathlib.Path("Asset/data/regulatory-market-watch.ics")
TOPICS = {"cyber": "Cyber", "mass": "MASS", "smart": "Smart ship"}
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def fetch(label):
    req = urllib.request.Request(FEED % urllib.parse.quote(label), headers={"User-Agent": "ShipPaulJobs watch calendar builder"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        entries = json.load(resp)["feed"].get("entry", [])
    meta = json.loads(META.read_text(encoding="utf-8")).get("posts", {})
    for e in entries:
        e["content"] = {"$t": meta.get(e["id"]["$t"].split("post-")[-1], {}).get("d", "")}
    return entries


def text(value):
    value = str(value or "")
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def fold(line):
    out, raw = [], line.encode("utf-8")
    while len(raw) > 73:
        cut = 73
        while cut > 0 and (raw[cut] & 0xC0) == 0x80:
            cut -= 1
        out.append(raw[:cut].decode("utf-8"))
        raw = b" " + raw[cut:]
    out.append(raw.decode("utf-8"))
    return "\r\n".join(out)


def stamp(iso):
    return datetime.fromisoformat(re.sub(r"\.\d+", "", iso)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def lines_of(entry, tag):
    body = entry.get("content", {}).get("$t", "")
    link = next((l["href"] for l in entry.get("link", []) if l.get("rel") == "alternate"), "")
    return link, stamp(entry["updated"]["$t"]), re.findall(r"<!--%s\|(.*?)-->" % tag, body, re.S)


def topics(raw):
    return ", ".join(TOPICS.get(t.strip(), t.strip()) for t in raw.split(",") if t.strip())


def event(uid, dts, start, end, summary, desc, url, cats, location=""):
    rows = [
        "BEGIN:VEVENT",
        "UID:%s@shippauljobs.com" % uid,
        "DTSTAMP:%s" % dts,
        "LAST-MODIFIED:%s" % dts,
        "DTSTART;VALUE=DATE:%s" % start.strftime("%Y%m%d"),
        "DTEND;VALUE=DATE:%s" % (end + timedelta(days=1)).strftime("%Y%m%d"),
        "SUMMARY:%s" % text(summary),
        "DESCRIPTION:%s" % text(desc),
        "URL:%s" % url,
        "CATEGORIES:%s" % text(cats),
    ]
    if location:
        rows.append("LOCATION:%s" % text(location))
    rows += ["TRANSP:TRANSPARENT", "END:VEVENT"]
    return start, rows


def regulatory():
    out, seen = [], set()
    for e in fetch("Regulatory Brief"):
        link, dts, found = lines_of(e, "RW")
        for raw in found:
            f = raw.split("|")
            if len(f) < 7 or not DAY.match(f[0]) or f[5] in seen:
                continue
            seen.add(f[5])
            day = date.fromisoformat(f[0])
            page = "%s#rw-%s" % (link, f[5])
            desc = "%s \u00b7 %s \u00b7 %s\n%s\n%sRead it on ShipPaulJobs: %s" % (
                f[1], f[4], topics(f[3]), f[6], ("Source: %s\n" % f[7]) if len(f) > 7 and f[7] else "", page)
            out.append(event("rw-" + f[5], dts, day, day, "[Regulatory] %s: %s" % (f[1], f[6]), desc, page, "Regulatory Watch"))
    return out


def market():
    out, seen = [], set()
    for e in fetch("Market Trend Brief"):
        link, dts, found = lines_of(e, "MT")
        for raw in found:
            f = raw.split("|")
            if len(f) < 11 or not DAY.match(f[0]) or f[9] in seen:
                continue
            seen.add(f[9])
            start = date.fromisoformat(f[0])
            end = date.fromisoformat(f[1]) if DAY.match(f[1] or "") and f[1] >= f[0] else start
            page = "%s#mt-%s" % (link, f[9])
            where = " \u00b7 ".join(x for x in (f[6], f[7]) if x)
            desc = "%s \u00b7 %s \u00b7 %s%s\n%s\n%sMore on ShipPaulJobs: %s" % (
                f[2], f[5], topics(f[4]), (" \u00b7 " + where) if where else "", f[10],
                ("Event page: %s\n" % f[11]) if len(f) > 11 and f[11] else "", page)
            out.append(event("mt-" + f[9], dts, start, end, "[Market] %s: %s" % (f[2], f[10]), desc,
                             f[11] if len(f) > 11 and f[11] else page, "Market Trend", f[7]))
    return out


def write(path, name, desc, rows):
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ShipPaulJobs//Regulatory and Market Watch//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:%s" % name,
        "X-WR-CALDESC:%s" % desc,
        "X-PUBLISHED-TTL:PT6H",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H",
    ]
    for _, ev in sorted(rows, key=lambda r: r[0], reverse=True):
        lines.extend(ev)
    lines.append("END:VCALENDAR")
    body = ("\r\n".join(fold(l) for l in lines) + "\r\n").encode("utf-8")
    if path.exists() and path.read_bytes() == body:
        print("%s: unchanged (%d items)" % (path.name, len(rows)))
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    print("%s: wrote %d items" % (path.name, len(rows)))


def main():
    try:
        rw, mt = regulatory(), market()
    except Exception as exc:
        print("watch calendar: feed error, keeping old files:", exc)
        return 0
    if not rw and not mt:
        print("watch calendar: no items found, keeping old files")
        return 0
    write(OUT, "ShipPaulJobs Regulatory & Market Watch",
          "Maritime cyber\\, MASS and smart-ship rule changes (Regulatory Watch) and industry events (Market Trend) from ShipPaulJobs. https://www.shippauljobs.com/", rw + mt)
    # One file per section as well, for the subscribe bars on the compliance and insights pages
    if rw:
        write(pathlib.Path("Asset/data/regulatory-watch.ics"), "ShipPaulJobs Regulatory Watch",
              "New and revised maritime cyber\\, MASS and smart-ship rules on their dates. https://www.shippauljobs.com/p/maritime-compliance.html#regulatory-watch", rw)
    if mt:
        write(pathlib.Path("Asset/data/market-trend.ics"), "ShipPaulJobs Market Trend",
              "Maritime cyber\\, smart-ship and MASS seminars\\, webinars and conferences\\, upcoming ones included. https://www.shippauljobs.com/p/maritime-industry-insights.html#market-trend", mt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
