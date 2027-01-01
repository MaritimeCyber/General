#!/usr/bin/env python3
"""Sends the ShipPaulJobs "Maritime Weekly" newsletter via the Brevo API.

Reads the live combined feed (Asset/data/weekly-briefs.xml, built by build_weekly_rss.py),
keeps the items published in the last DAYS days, renders a branded HTML digest, and creates +
sends a Brevo email campaign to the subscriber list that the sidebar signup form feeds.

This is the free, fully-automatic path: Brevo has no turnkey RSS-to-email on the free plan, so
we do programmatically what the free campaign UI allows (create a regular campaign, send to a
list). The template includes an explicit {{ unsubscribe }} link; Brevo resolves it per
recipient and still appends the required sender postal address to campaigns automatically.

Runs in GitHub Actions on a weekly schedule. Secrets/config come from the environment:
  BREVO_API_KEY       (required, secret)   Brevo v3 API key
  BREVO_SENDER_EMAIL  (required, secret)   verified Brevo sender email
  BREVO_SENDER_NAME   (optional)           default "ShipPaulJobs"
  BREVO_LIST_ID       (optional)           default 2
  FEED_URL            (optional)           default the public raw feed URL
  DAYS                (optional)           default 8 (one week + buffer)
  DRY_RUN             (optional)           if "1", create the campaign as a DRAFT and do not
                                           send (review it in Brevo first). Default: send.

The email address and API key are never hard-coded; they arrive via the environment so nothing
sensitive lives in the repo.
"""
import html
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

API = "https://api.brevo.com/v3"
FEED_URL = os.environ.get(
    "FEED_URL",
    "https://raw.githubusercontent.com/MaritimeCyber/General/main/Asset/data/weekly-briefs.xml",
)
SENDER_NAME = os.environ.get("BREVO_SENDER_NAME", "ShipPaulJobs")
LIST_ID = int(os.environ.get("BREVO_LIST_ID", "2"))
DAYS = int(os.environ.get("DAYS", "8"))
DRY_RUN = os.environ.get("DRY_RUN", "") == "1"
HOME = "https://www.shippauljobs.com/"
WEEKLY_PAGE = "https://www.shippauljobs.com/p/maritime-weekly.html"
CREST = "https://raw.githubusercontent.com/MaritimeCyber/General/main/Asset/img/company/shippauljobs_crest.png"
CYBER_HUB = "https://www.shippauljobs.com/p/cyber-threat-trends-intelligence.html"
LINKEDIN_GROUP = "https://www.linkedin.com/groups/21070066"
YT_CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "UCE6ejkdt-zm35leDLHAAzpg")
YT_FEED = "https://www.youtube.com/feeds/videos.xml?channel_id=" + YT_CHANNEL_ID
SHORTS_COUNT = int(os.environ.get("SHORTS_COUNT", "3"))
# Live Blogger feed + the site's own per-post summary/image metadata.
BLOG_FEED = os.environ.get("BLOG_FEED", "https://www.shippauljobs.com/feeds/posts/summary")
POST_META = os.environ.get(
    "POST_META",
    "https://raw.githubusercontent.com/MaritimeCyber/General/main/Asset/data/post-meta.json",
)

# The 7 Maritime Weekly series, in display order. Each is (display label, feed
# category term). The 7th, Paper Review, has no brief label — it is matched by a
# "Paper Review:" title prefix, exactly as the Maritime Weekly page digest does.
SERIES = [
    ("Cyber Brief", "Cyber Brief"),
    ("AI Brief", "AI Brief"),
    ("Regulatory Brief", "Regulatory Brief"),
    ("Market Trend Brief", "Market Trend Brief"),
    ("Maritime Jobs Brief", "Maritime Jobs Brief"),
    ("Orders Brief", "Orders Brief"),
    ("Paper Review", None),
]
SERIES_ORDER = [s for s, _ in SERIES]   # kept for the feed-XML fallback path


_COMMENT = re.compile(r"<!--.*?-->|<!--.*$", re.S)   # complete + truncated HTML comments
_TAG = re.compile(r"<[^>]+>")


def clean_text(s):
    """Strip leaked HTML comments (brief metadata markers) and tags to plain text."""
    s = _COMMENT.sub(" ", s or "")
    s = _TAG.sub(" ", s)
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def clean_title(t):
    """Drop the ' | ShipPaulJobs <Series>, <Month> Week W, YYYY' suffix (series is shown as the label)."""
    return re.sub(r"\s*\|\s*ShipPaulJobs.*$", "", t or "", flags=re.I).strip()


def clean_summary(title, raw, limit=150):
    """Turn a post-meta summary into a short ~2-line preview.

    Drops the leading 'ShipPaulJobs <Series>, <Month> Week W, YYYY' byline, any
    echo of the title, and the brand/author boilerplate tails, then trims to a
    word boundary. Mirrors the Maritime Weekly page's strip() behaviour.
    """
    s = clean_text(raw)
    # post-meta 's' is "<title> | ShipPaulJobs <Series>, <Month> Week W, YYYY <desc>";
    # drop everything up to and including that byline, leaving the descriptive tail.
    s = re.sub(r"^.*?\bShipPaulJobs\b.*?\b20\d\d\b[\s·:;,.–—-]*", "", s, flags=re.S)
    ct = clean_title(title)
    if ct and s.lower().startswith(ct[:30].lower()):
        s = s[len(ct):].lstrip(" :–—-|·")
    s = re.split(r"ShipPaulJobs \| Brief|Maritime 4\.0 ·|Paper review ·|Paper Review ·|\bWeek of\b", s)[0].strip()
    s = s.rstrip("·,.;:—- ")
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0].rstrip(",.;:—-·") + "\u2026"
    return s


def _post_id(entry):
    m = re.search(r"post-(\d+)", (entry.get("id", {}) or {}).get("$t", ""))
    return m.group(1) if m else None


def _entry_link(entry):
    for l in entry.get("link", []):
        if l.get("rel") == "alternate":
            return l.get("href", "")
    return ""


def _upscale_thumb(url, size="s200-c"):
    if not url:
        return ""
    if "/s72-c/" in url:
        return url.replace("/s72-c/", "/" + size + "/")
    # /img/b/... cover URLs (from post-meta 'im') take a '=sNN-c' suffix.
    return url if "=" in url.rsplit("/", 1)[-1] else url + "=" + size


def fetch_cards():
    """Build the 7 Maritime Weekly cards: the latest post of each series, with a
    cover thumbnail and a short preview. One card per series, in SERIES order.

    Selection comes from the live Blogger feed (newest first); the preview text
    and a cover-image fallback come from the site's own post-meta.json. Raises on
    a feed failure so the caller can fall back to the combined RSS.
    """
    feed_url = (BLOG_FEED + "?alt=json&orderby=published&max-results=50"
                "&fields=entry(id,title,link,category,published,media:thumbnail)")
    root = json.loads(fetch_feed(feed_url))
    ents = root.get("feed", {}).get("entry", [])
    try:
        meta = json.loads(fetch_feed(POST_META)).get("posts", {})
    except Exception as exc:
        print("WARNING: could not read post-meta (%s); previews may be blank." % exc, file=sys.stderr)
        meta = {}

    def latest(term):
        for e in ents:
            if term is None:
                if re.match(r"^\s*paper review\s*:", (e.get("title", {}) or {}).get("$t", ""), re.I):
                    return e
            elif term in [c.get("term") for c in e.get("category", [])]:
                return e
        return None

    cards = []
    for label, term in SERIES:
        e = latest(term)
        if not e:
            continue
        pid = _post_id(e)
        m = meta.get(pid, {}) if pid else {}
        th = e.get("media$thumbnail")
        thumb = _upscale_thumb(th["url"]) if isinstance(th, dict) and th.get("url") else _upscale_thumb(m.get("im", ""))
        raw_title = (e.get("title", {}) or {}).get("$t", "")
        pub = (e.get("published", {}) or {}).get("$t", "")
        when = None
        if pub:
            try:
                when = parsedate_to_datetime(pub) if "," in pub else datetime.fromisoformat(pub)
            except Exception:
                when = None
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        wk = re.search(r"([A-Z][a-z]+ Week \d+, 20\d\d)", raw_title)
        cards.append({
            "series": label,
            "link": _entry_link(e),
            "title": clean_title(raw_title),
            "summary": clean_summary(raw_title, m.get("s", "")),
            "thumb": thumb,
            "when": when,
            "wklabel": wk.group(1) if wk else None,
        })
    return cards


def fetch_feed(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ShipPaulJobs newsletter sender"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def fetch_shorts(n):
    """Latest n uploads from the YouTube channel RSS (id, title).

    The channel RSS has no duration field, so it cannot filter Shorts from
    regular uploads; it returns the most recent uploads, which for this channel
    are short explainer clips. Links use the /shorts/ path. Best-effort: any
    failure is caught by the caller so the newsletter still sends without it.
    """
    if n <= 0:
        return []
    req = urllib.request.Request(YT_FEED, headers={"User-Agent": "ShipPaulJobs newsletter sender"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        xml_bytes = resp.read()
    ns = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall("a:entry", ns):
        vid = e.findtext("yt:videoId", default="", namespaces=ns)
        title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
        if vid:
            out.append({"id": vid, "title": title})
        if len(out) >= n:
            break
    return out


def fetch_thumbs(links, size="s200-c"):
    """Map each brief post URL to its Blogger cover thumbnail (best-effort).

    The combined briefs feed carries no images, so thumbnails come from the live
    Blogger summary feed's media:thumbnail (which is each brief's cover image).
    The default /s72-c/ size is upscaled to `size`. Any failure returns {} so the
    newsletter still renders text-only rows.
    """
    links = set(links or [])
    if not links:
        return {}
    url = BLOG_FEED + "?alt=json&max-results=50&fields=entry(link,media:thumbnail)"
    req = urllib.request.Request(url, headers={"User-Agent": "ShipPaulJobs newsletter sender"})
    with urllib.request.urlopen(req, timeout=40) as resp:
        root = json.loads(resp.read())
    out = {}
    for e in root.get("feed", {}).get("entry", []):
        alt = [l.get("href") for l in e.get("link", []) if l.get("rel") == "alternate"]
        th = e.get("media$thumbnail")
        if alt and alt[0] in links and isinstance(th, dict) and th.get("url"):
            out[alt[0]] = th["url"].replace("/s72-c/", "/" + size + "/")
    return out


def recent_items(xml_bytes, days):
    root = ET.fromstring(xml_bytes)
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    items = []
    for it in root.iter("item"):
        pub = it.findtext("pubDate")
        when = None
        if pub:
            try:
                when = parsedate_to_datetime(pub)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
            except Exception:
                when = None
        if when is None or when >= cutoff:
            items.append({
                "title": clean_title(it.findtext("title")),
                "link": (it.findtext("link") or "").strip(),
                "series": (it.findtext("category") or "").strip(),
                "summary": clean_text(it.findtext("description")),
                "when": when,
            })
    return items


def week_label(items):
    dates = [i["when"] for i in items if i["when"]]
    d = max(dates) if dates else datetime.now(timezone.utc)
    week = (d.day - 1) // 7 + 1
    return "%s Week %d, %d" % (d.strftime("%B"), week, d.year)


def esc(s):
    return html.escape(str(s or ""))


def _incident_timeline_block():
    """CTA card linking to the live Cyber Threat Incident Timeline hub."""
    hub = esc(CYBER_HUB)
    return (
        '<div style="border:1px solid #f0d8d2;border-left:4px solid #c0392b;border-radius:10px;'
        'background:#fff8f7;padding:16px 18px;margin:22px 0 0;">'
        '<div style="font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#c0392b;margin:0 0 4px;">Cyber Threat Intelligence</div>'
        '<div style="font-size:15px;font-weight:800;color:#0a2342;margin:0 0 6px;">Cyber Incident Timeline</div>'
        '<div style="font-size:13px;color:#4a6080;line-height:1.6;margin:0 0 12px;">Track the latest maritime cyber incidents and threat trends on our live intelligence timeline.</div>'
        f'<a href="{hub}" style="display:inline-block;background:#c0392b;color:#ffffff;font-size:12.5px;font-weight:700;text-decoration:none;padding:9px 18px;border-radius:8px;">View the Incident Timeline &rarr;</a>'
        '</div>'
    )


def _shorts_block(shorts):
    """One row of YouTube Shorts cards: thumbnail with a centered play button
    and a SHORTS badge, each linking to the video.

    Email clients strip position:absolute (so a true overlay is impossible in
    Gmail), so the thumbnail is a table-cell BACKGROUND image and the play
    button is the cell's centered content via table alignment — no absolute
    positioning needed. Degrades to a dark cell + play button where background
    images are unsupported (e.g. Outlook desktop).
    """
    if not shorts:
        return ""
    w = int(100 / len(shorts))
    cells = []
    for s in shorts:
        vid = esc(s["id"])
        title = esc(s["title"])
        thumb = "https://i.ytimg.com/vi/%s/hqdefault.jpg" % vid
        cells.append(
            f'<td width="{w}%" valign="top" style="padding:0 5px;">'
            f'<a href="https://www.youtube.com/shorts/{vid}" style="text-decoration:none;color:#0a2342;" target="_blank">'
            # thumbnail (cell background) + centered play button
            '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
            f'<tr><td background="{thumb}" bgcolor="#0a2342" valign="middle" align="center" height="150" '
            f'style="background-image:url(\'{thumb}\');background-position:center center;background-size:cover;'
            'height:150px;border-radius:10px;">'
            '<div style="width:46px;height:46px;background:rgba(0,0,0,0.55);border-radius:50%;margin:0 auto;text-align:center;line-height:46px;">'
            '<span style="display:inline-block;width:0;height:0;border-style:solid;border-width:8px 0 8px 14px;border-color:transparent transparent transparent #ffffff;vertical-align:middle;"></span>'
            '</div></td></tr></table>'
            # badge + title
            '<div style="margin:7px 0 0;">'
            '<span style="display:inline-block;background:#0a2342;color:#ffffff;font-size:8.5px;font-weight:800;letter-spacing:.06em;padding:2px 6px;border-radius:3px;vertical-align:middle;">SHORTS</span>'
            f'<span style="font-size:11.5px;line-height:1.4;color:#0a2342;font-weight:600;"> {title}</span>'
            '</div>'
            '</a></td>'
        )
    return (
        '<div style="margin:22px 0 0;">'
        '<div style="font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#1a9e82;margin:0 0 10px;">ShipPaulJobs on YouTube</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
        f'<tr>{"".join(cells)}</tr></table>'
        '</div>'
    )


def _subscribe_block():
    """Forward / subscribe CTA (recipients are already subscribed)."""
    page = esc(WEEKLY_PAGE)
    return (
        '<div style="text-align:center;background:#eef6f3;border-radius:12px;padding:20px 22px;margin:24px 0 0;">'
        '<div style="font-size:15px;font-weight:800;color:#0a2342;margin:0 0 4px;">Know someone who\u2019d find this useful?</div>'
        '<div style="font-size:13px;color:#4a6080;line-height:1.6;margin:0 0 12px;">Forward this email, or send them the free signup page.</div>'
        f'<a href="{page}" style="display:inline-block;background:#1a9e82;color:#ffffff;font-size:13px;font-weight:700;text-decoration:none;padding:10px 22px;border-radius:9px;">Subscribe to Maritime Weekly &rarr;</a>'
        '</div>'
    )


def _linkedin_block():
    """LinkedIn community shortcut — for discussion and article-contribution enquiries."""
    grp = esc(LINKEDIN_GROUP)
    return (
        '<div style="border:1px solid #d6e4f2;border-left:4px solid #0a66c2;border-radius:10px;'
        'background:#f3f8fd;padding:16px 18px;margin:16px 0 0;">'
        '<div style="font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#0a66c2;margin:0 0 4px;">Join the discussion</div>'
        '<div style="font-size:15px;font-weight:800;color:#0a2342;margin:0 0 6px;">ShipPaulJobs LinkedIn Community</div>'
        '<div style="font-size:13px;color:#4a6080;line-height:1.6;margin:0 0 12px;">Discuss this week\u2019s briefs with peers, or ask about contributing an article.</div>'
        f'<a href="{grp}" style="display:inline-block;background:#0a66c2;color:#ffffff;font-size:12.5px;font-weight:700;text-decoration:none;padding:9px 18px;border-radius:8px;">Open the LinkedIn community &rarr;</a>'
        '</div>'
    )


def render_html(items, label, shorts=None):
    order = {s: i for i, s in enumerate(SERIES_ORDER)}
    items = sorted(items, key=lambda it: order.get(it["series"], 99))
    rows = []
    for it in items:
        series, link, title, summary = (
            esc(it["series"]), esc(it["link"]), esc(it["title"]), esc(it["summary"]))
        summary_div = (
            f'<div style="font-size:13px;color:#4a6080;line-height:1.6;margin:6px 0 0;">{summary}</div>'
            if summary else "")
        text_cell = (
            f'<div style="font-size:11px;font-weight:700;letter-spacing:.04em;text-transform:uppercase;color:#1a9e82;margin:0 0 4px;">{series}</div>'
            f'<a href="{link}" style="font-size:16px;font-weight:700;color:#0a2342;text-decoration:none;line-height:1.4;">{title}</a>'
            f'{summary_div}'
        )
        thumb = it.get("thumb")
        if thumb:
            thumb_e = esc(thumb)
            inner = (
                '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;"><tr>'
                '<td width="76" valign="top" style="padding-right:12px;">'
                f'<a href="{link}" style="text-decoration:none;"><img src="{thumb_e}" width="64" height="64" alt="" '
                'style="display:block;width:64px;height:64px;border-radius:8px;border:0;" /></a>'
                '</td>'
                f'<td valign="top">{text_cell}</td>'
                '</tr></table>'
            )
        else:
            inner = text_cell
        rows.append(
            f'<tr><td style="padding:14px 0;border-bottom:1px solid #eef2f7;">{inner}</td></tr>'
        )
    body = "".join(rows)
    label_e, page_e, crest_e, home_e = esc(label), esc(WEEKLY_PAGE), esc(CREST), esc(HOME)
    return (
        '<div style="max-width:620px;margin:0 auto;font-family:\'Segoe UI\',Arial,sans-serif;color:#0a2342;">'
        # ── header: HOME button (top-left) + crest badge + title ──
        '<div style="background:linear-gradient(135deg,#0a2342 0%,#154f7a 55%,#1a9e82 100%);border-radius:14px;padding:18px 24px 22px;margin:0 0 20px;">'
        '<div style="margin:0 0 14px;">'
        f'<a href="{home_e}" style="display:inline-block;background:rgba(255,255,255,0.16);color:#ffffff;font-size:11px;font-weight:700;letter-spacing:.06em;text-decoration:none;padding:6px 14px;border-radius:7px;">HOME &rarr;</a>'
        '</div>'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;"><tr>'
        '<td width="64" valign="middle" style="padding-right:14px;">'
        f'<a href="{home_e}" style="text-decoration:none;"><div style="background:#ffffff;border-radius:11px;width:52px;height:52px;text-align:center;">'
        f'<img src="{crest_e}" width="40" height="40" alt="ShipPaulJobs" style="display:inline-block;width:40px;height:40px;margin:6px 0;border:0;" />'
        '</div></a></td>'
        '<td valign="middle">'
        '<div style="color:#ffffff;font-size:20px;font-weight:800;letter-spacing:-.2px;">ShipPaulJobs Maritime Weekly</div>'
        f'<div style="color:#b8d4ea;font-size:13px;margin:6px 0 0;">{label_e} &middot; AI, cyber, regulatory, market, jobs and newbuilding orders</div>'
        '</td></tr></table>'
        '</div>'
        # ── brief rows ──
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">{body}</table>'
        '<div style="text-align:center;margin:22px 0 0;">'
        f'<a href="{page_e}" style="display:inline-block;background:#1a9e82;color:#ffffff;font-size:13px;font-weight:700;text-decoration:none;padding:10px 22px;border-radius:9px;">See the full Maritime Weekly &rarr;</a>'
        '</div>'
        # ── incident timeline + shorts + subscribe ──
        + _incident_timeline_block()
        + _shorts_block(shorts or [])
        + _subscribe_block()
        + _linkedin_block()
        # Explicit, on-brand unsubscribe link. Brevo replaces {{ unsubscribe }}
        # with the per-recipient unsubscribe URL at send time; it still appends
        # the legally required sender postal address below this.
        + '<div style="font-size:11px;color:#8aa0b5;text-align:center;line-height:1.6;margin:20px 0 0;">'
          'You are receiving this because you subscribed on shippauljobs.com.<br>'
          '<a href="{{ unsubscribe }}" style="color:#8aa0b5;text-decoration:underline;">Unsubscribe</a>'
          ' &nbsp;&middot;&nbsp; '
          '<a href="' + esc(WEEKLY_PAGE) + '" style="color:#8aa0b5;text-decoration:underline;">Manage on the website</a>'
          '</div>'
        '</div>'
    )


def api(method, path, key, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "api-key": key, "content-type": "application/json", "accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def main():
    key = os.environ.get("BREVO_API_KEY", "").strip()
    sender_email = os.environ.get("BREVO_SENDER_EMAIL", "").strip()
    if not key or not sender_email:
        print("ERROR: BREVO_API_KEY and BREVO_SENDER_EMAIL must be set", file=sys.stderr)
        return 1
    # Primary: the 7 Maritime Weekly series (latest of each) from the live feed.
    try:
        items = fetch_cards()
    except Exception as exc:
        print("WARNING: could not build cards from live feed (%s); falling back to combined RSS." % exc, file=sys.stderr)
        items = []
    # Fallback: the combined weekly RSS (last DAYS days) with best-effort thumbnails.
    if not items:
        try:
            items = recent_items(fetch_feed(FEED_URL), DAYS)
        except Exception as exc:
            print("ERROR: could not read feed: %s" % exc, file=sys.stderr)
            return 1
        try:
            thumbs = fetch_thumbs([it["link"] for it in items])
            for it in items:
                it["thumb"] = thumbs.get(it["link"], "")
        except Exception as exc:
            print("WARNING: could not fetch brief thumbnails (%s); rows stay text-only." % exc, file=sys.stderr)
    if not items:
        print("No briefs found; nothing to send.")
        return 0
    # Prefer the week label the briefs themselves carry (e.g. "December Week 4,
    # 2026"), taken from the newest card; fall back to a date-derived label.
    dated = sorted((c for c in items if c.get("when")), key=lambda c: c["when"], reverse=True)
    label = next((c["wklabel"] for c in dated if c.get("wklabel")), None) or week_label(items)
    subject = "ShipPaulJobs Maritime Weekly \u2014 %s" % label
    try:
        shorts = fetch_shorts(SHORTS_COUNT)
    except Exception as exc:
        print("WARNING: could not fetch YouTube shorts (%s); skipping that row." % exc, file=sys.stderr)
        shorts = []
    html_content = render_html(items, label, shorts)
    campaign = {
        "name": "Maritime Weekly \u2014 %s" % label,
        "subject": subject,
        "sender": {"name": SENDER_NAME, "email": sender_email},
        "htmlContent": html_content,
        "recipients": {"listIds": [LIST_ID]},
    }
    try:
        created = api("POST", "/emailCampaigns", key, campaign)
        cid = created.get("id")
        print("Created campaign id=%s (%d items)" % (cid, len(items)))
        if DRY_RUN:
            print("DRY_RUN: left as draft. Review in Brevo, then send.")
            return 0
        api("POST", "/emailCampaigns/%s/sendNow" % cid, key)
        print("Sent campaign id=%s to list %d" % (cid, LIST_ID))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        # Brevo puts new accounts "under validation" and blocks campaign
        # creation/sending with HTTP 402 (code "account_under_validation").
        # That is an account-status hold to clear in the Brevo dashboard, not a
        # bug here. Treat it as a soft skip so the weekly run does not fail (and
        # email a failure alert) every week while validation is pending. Sending
        # resumes automatically once Brevo validates the account.
        if exc.code == 402 and "account_under_validation" in body:
            print("WARNING: Brevo account is under validation; campaign not sent. "
                  "Clear it in the Brevo dashboard. Skipping this run. (%s)" % body,
                  file=sys.stderr)
            return 0
        print("ERROR: Brevo API %s: %s" % (exc.code, body), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
