#!/usr/bin/env python3
"""Sherpa: email new Summer 2027 CS internships once a day."""

import argparse
import html
import json
import os
import re
import smtplib
import ssl
import sys
import time
import urllib.request
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import postings

LISTINGS_URL = (
    "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships"
    "/dev/.github/scripts/listings.json"
)
FOLDER = Path(__file__).resolve().parent
SEEN_FILE = "seen.json"  # IDs already emailed
DROPPED_FILE = "dropped.json"  # IDs an F-1 student can't apply to, and why
STATE_FILE = "state.json"  # dates of the last scheduled run and last email
READING_LIMIT = 300  # seconds to spend on postings in one run
READING_PAUSE = 1  # seconds between postings, to be polite
TIMEZONE = ZoneInfo("America/New_York")

TERM = "Summer 2027"

# The source spells each CS category two ways.
CS_CATEGORIES = {
    "Software",
    "Software Engineering",
    "AI/ML/Data",
    "Data Science, AI & Machine Learning",
}

# Those categories also hold non-CS roles, so the title must look technical too.
CS_TITLE = re.compile(
    r"software|developer|programm|computer|full.?stack|front.?end|back.?end"
    r"|\bweb|cloud|devops|reliability|cyber|security|database|algorithm"
    r"|\bdata\b|analytics|business intelligence|machine learning|deep learning"
    r"|artificial intelligence|\bAI\b|\bML\b|\bLLMs?\b|agentic|robot|automation"
    r"|technology|\btech\b|\bIT\b",
    re.IGNORECASE,
)

ATLANTA_AREA = {
    f"{place}, GA"
    for place in (
        "Alpharetta", "Atlanta", "Brookhaven", "Buford", "Canton",
        "Cartersville", "Chamblee", "College Park", "Conyers", "Covington",
        "Cumming", "Decatur", "Doraville", "Douglasville", "Duluth",
        "Dunwoody", "East Point", "Fayetteville", "Flowery Branch",
        "Gwinnett County", "Hampton", "Johns Creek", "Kennesaw",
        "Lawrenceville", "Lithia Springs", "Mableton", "Marietta",
        "McDonough", "Milton", "Morrow", "Newnan", "Norcross",
        "Peachtree City", "Peachtree Corners", "Roswell", "Sandy Springs",
        "Smyrna", "Stockbridge", "Stone Mountain", "Sugar Hill", "Suwanee",
        "Tucker", "Union City", "Woodstock",
    )
}
US_REMOTE = {"Remote in USA", "Remote in US"}
COUNTRY_ONLY = ["United States"]  # no city given, and not marked remote

BLOCKED_SPONSORSHIP = {
    "Does Not Offer Sponsorship",
    "U.S. Citizenship is Required",
}
ADVANCED_DEGREE_TITLE = re.compile(
    # "Master" alone doesn't count: "Master Data Management" is a CS title.
    r"\bph\.?\s?d\b|\bmaster['’]?s\b|\bmba\b|\bpost-?\s?doc", re.IGNORECASE
)
BACHELORS_TITLE = re.compile(r"\bbachelor|\bundergrad", re.IGNORECASE)


# --- Filters -----------------------------------------------------------------

def is_open(listing):
    return listing["active"] and listing["is_visible"]


def term_ok(listing):
    """Summer 2027, or no term given (labeled later)."""
    return TERM in listing["terms"] or term_unknown(listing)


def term_unknown(listing):
    return all(term == "N/A" for term in listing["terms"])


def is_cs_role(listing):
    return listing["category"] in CS_CATEGORIES and bool(
        CS_TITLE.search(listing["title"])
    )


def location_unknown(listing):
    return listing["locations"] == COUNTRY_ONLY


def matching_locations(listing):
    """Atlanta-area and US-remote locations, or a bare "United States"."""
    if location_unknown(listing):
        return listing["locations"]
    return [
        place for place in listing["locations"]
        if place in ATLANTA_AREA or place in US_REMOTE
    ]


def accepts_bachelors(listing):
    """Bachelor's listed or no degree given, unless the title rules it out."""
    if listing["degrees"] and "Bachelor's" not in listing["degrees"]:
        return False
    title = listing["title"]
    return bool(
        BACHELORS_TITLE.search(title) or not ADVANCED_DEGREE_TITLE.search(title)
    )


def sponsorship_ok(listing):
    return listing["sponsorship"] not in BLOCKED_SPONSORSHIP


def is_match(listing):
    return bool(
        is_open(listing)
        and term_ok(listing)
        and is_cs_role(listing)
        and matching_locations(listing)
        and accepts_bachelors(listing)
        and sponsorship_ok(listing)
    )


def find_matches(listings):
    """Every match, newest first."""
    return sorted(
        filter(is_match, listings),
        key=lambda listing: listing["date_posted"],
        reverse=True,
    )


# --- Formatting --------------------------------------------------------------

def f1_text(listing):
    """The F-1 label, with the phrase behind it if there is one."""
    label, phrase = listing["f1"]
    return f'{label}: "{phrase}"' if phrase else label


def labels(listing):
    result = [f1_text(listing)]
    if term_unknown(listing):
        result.append("term not listed")
    if not listing["degrees"]:
        result.append("check degree")
    if location_unknown(listing):
        result.append("check location")
    return result


def location_text(listing):
    """Matching locations, plus a count of the others."""
    places = matching_locations(listing)
    others = len(listing["locations"]) - len(places)
    return "; ".join(places) + (f" (+{others} more)" if others else "")


def posted_date(listing):
    posted = datetime.fromtimestamp(listing["date_posted"], TIMEZONE)
    return posted.strftime("%b %d, %Y")


def format_text(listings):
    return "\n\n".join(
        f"{item['company_name']} - {item['title']}\n"
        f"  Location: {location_text(item)}\n"
        f"  Posted:   {posted_date(item)}\n"
        f"  Labels:   {', '.join(labels(item))}\n"
        f"  Apply:    {item['url']}"
        for item in listings
    )


def format_html(listings):
    # Listing text comes from outside, so escape all of it.
    cards = []
    for item in listings:
        url = item["url"]
        if url.lower().startswith(("https://", "http://")):
            link = f'<a href="{html.escape(url)}">Apply</a>'
        else:
            link = html.escape(url)
        cards.append(
            f"<p><b>{html.escape(item['company_name'])}</b> - "
            f"{html.escape(item['title'])}<br>"
            f"{html.escape(location_text(item))} | "
            f"Posted {posted_date(item)}<br>"
            f"<i>{html.escape(', '.join(labels(item)))}</i><br>{link}</p>"
        )
    return "<html><body>" + "\n".join(cards) + "</body></html>"


def subject_line(listings):
    noun = "internship" if len(listings) == 1 else "internships"
    return f"Sherpa: {len(listings)} new {TERM} {noun}"


def format_nothing_new(scanned, matched, read, dropped):
    return (
        "Nothing new today.\n\n"
        f"Listings scanned: {scanned:,}\n"
        f"Matching your filters: {matched}\n"
        f"New postings checked: {read}\n"
        f"Dropped as closed to F-1 students: {dropped}"
    )


# --- Checking postings -------------------------------------------------------

def check_posting(listing, read=postings.read_posting):
    """Verdict for one listing. Failing to read it is never a drop."""
    text, note = read(listing)
    if text is None:
        verdict = postings.Verdict(postings.UNREADABLE)
    else:
        verdict = postings.classify(f"{listing['title']}\n{text}")
    if verdict.label in (postings.NOT_STATED, postings.UNREADABLE) \
            and listing["sponsorship"] == "Offers Sponsorship":
        verdict = postings.Verdict(postings.FRIENDLY, "Source list: Offers Sponsorship")
    return verdict, note


def check_all(listings, check=check_posting, pause=READING_PAUSE, clock=time.monotonic):
    """Split listings into (kept, dropped), each carrying its verdict."""
    kept, dropped = [], []
    started = clock()
    for number, listing in enumerate(listings):
        if clock() - started > READING_LIMIT:
            verdict, note = postings.Verdict(postings.UNREADABLE), "out of time"
        else:
            if number:
                time.sleep(pause)
            try:
                verdict, note = check(listing)
            except Exception as error:  # one bad page must never stop the run
                verdict = postings.Verdict(postings.UNREADABLE)
                note = f"{type(error).__name__}: {error}"
        item = listing | {"f1": verdict}
        (dropped if verdict.label == postings.DROP else kept).append(item)
        print(f"Checked: {item['company_name']} - {item['title']}: "
              f"{verdict.label} ({' '.join(note.split())})")
    return kept, dropped


# --- Input, output and state -------------------------------------------------

def fetch_listings():
    with urllib.request.urlopen(LISTINGS_URL, timeout=60) as response:
        listings = json.load(response)
    if not isinstance(listings, list) or not listings:
        raise ValueError("listings.json is empty or is no longer a list")
    return listings


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save(path, data, indent=2):
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=indent, sort_keys=True) + "\n")
    temporary.replace(path)


def today():
    return datetime.now(TIMEZONE).date().isoformat()


def send_email(subject, text, page=None):
    sender = os.environ["GMAIL_ADDRESS"]
    # Google displays app passwords with spaces, which aren't part of them.
    password = "".join(os.environ["GMAIL_APP_PASSWORD"].split())

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = os.environ.get("EMAIL_TO") or sender
    message.set_content(text)
    if page:
        message.add_alternative(page, subtype="html")

    # smtplib only verifies the server's certificate when given a context.
    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(
        "smtp.gmail.com", 465, timeout=60, context=context
    ) as smtp:
        smtp.login(sender, password)
        smtp.send_message(message)


def run(dry_run=False, scheduled=False, folder=FOLDER, fetch=fetch_listings,
        check=check_all, send=send_email, date=None):
    date = date or today()
    state = load(folder / STATE_FILE, {})
    if scheduled and state.get("last_scheduled_run") == date:
        print(f"Today's scheduled run ({date}) already finished. Nothing to do.")
        return

    seen = set(load(folder / SEEN_FILE, []))
    dropped = load(folder / DROPPED_FILE, {})
    listings = fetch()
    matches = find_matches(listings)
    new = [
        item for item in matches
        if item["id"] not in seen and item["id"] not in dropped
    ]
    print(f"{len(matches)} matches, {len(new)} new.")

    kept, closed = check(new)
    for item in closed:
        print(f"Dropped: {item['company_name']} - {item['title']}: "
              f"\"{item['f1'].phrase}\"")
    print(f"Keeping {len(kept)}, dropped {len(closed)}.")

    if kept:
        email = subject_line(kept), format_text(kept), format_html(kept)
    elif state.get("last_email") != date:
        email = "Sherpa: nothing new today", format_nothing_new(
            len(listings), len(matches), len(new), len(closed)
        )
    else:
        email = None
        print("Nothing new, and today's email already went out.")

    if dry_run:
        if email:
            print(f"\nSubject: {email[0]}\n\n{email[1]}")
        print("\nDry run: nothing sent or saved.")
        return

    if email:
        send(*email)
        state["last_email"] = date
        print(f"Emailed: {email[0]}")
    # Reached only if any email was accepted, so a failed run starts over.
    if kept:
        save(folder / SEEN_FILE, sorted(seen | {item["id"] for item in kept}), indent=0)
    if closed:
        dropped |= {item["id"]: item["f1"].phrase for item in closed}
        save(folder / DROPPED_FILE, dropped)
    if scheduled:
        state["last_scheduled_run"] = date
    save(folder / STATE_FILE, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the email without sending it or saving anything",
    )
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="do nothing if today's scheduled run already finished",
    )
    args = parser.parse_args()

    missing = [
        name for name in ("GMAIL_ADDRESS", "GMAIL_APP_PASSWORD")
        if not os.environ.get(name)
    ]
    if missing and not args.dry_run:
        sys.exit(f"Missing environment variables: {', '.join(missing)}")
    run(dry_run=args.dry_run, scheduled=args.scheduled)


if __name__ == "__main__":
    main()
