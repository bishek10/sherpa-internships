#!/usr/bin/env python3
"""Sherpa dashboard: browse matching internships and track applications locally."""

import argparse
import json
import os
import ssl
import threading
import time
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import postings
import sherpa

PAGE = Path(__file__).resolve().parent / "dashboard.html"
APPLICATIONS_FILE = "applications.json"  # tracked listings, by ID
LABELS_FILE = "labels.json"  # F-1 verdicts already checked, by ID
STATUSES = ("saved", "applied", "interviewing", "rejected", "skipped")
NO_REPLY_DAYS = 21  # an application still "applied" after this long gets flagged
NOT_CHECKED = "not checked"
MANUAL_LABELS = (NOT_CHECKED, postings.FRIENDLY, postings.NO_SPONSOR, postings.NOT_STATED)
REFRESH_AFTER = 60 * 60  # seconds before the source list is fetched again
RETRY_AFTER = 24 * 60 * 60  # seconds before an unreadable posting is retried
MAX_BODY = 100_000
MAC_CERTIFICATES = "/etc/ssl/cert.pem"


class BadRequest(Exception):
    """A problem to show to the user."""


class Dashboard:
    def __init__(self, folder=sherpa.FOLDER, fetch=sherpa.fetch_listings,
                 check=sherpa.check_posting, pause=sherpa.READING_PAUSE):
        self.folder = folder
        self.fetch = fetch
        self.check = check
        self.pause = pause
        self.lock = threading.RLock()  # guards everything below and both files
        self.matches = {}
        self.open_ids = None  # None until the source list has loaded
        self.last_attempt = None
        self.refreshing = False
        self.left_to_check = 0
        self.error = ""
        # Fail at startup, not halfway through, if a file is damaged.
        self.applications()
        self.labels()

    def applications(self):
        return sherpa.load(self.folder / APPLICATIONS_FILE, {})

    def labels(self):
        return sherpa.load(self.folder / LABELS_FILE, {})

    # --- Refreshing ---

    def start_refresh(self, retry=False):
        """Refresh in the background, unless that's already happening."""
        with self.lock:
            if self.refreshing:
                return
            self.refreshing = True
            self.last_attempt = time.monotonic()
        threading.Thread(target=self._refresh, args=(retry,), daemon=True).start()

    def refresh_if_stale(self):
        if self.last_attempt is None \
                or time.monotonic() - self.last_attempt > REFRESH_AFTER:
            self.start_refresh()

    def _refresh(self, retry):
        try:
            self.refresh(retry)
        except Exception as error:
            with self.lock:
                self.error = f"Couldn't refresh: {type(error).__name__}: {error}"
        finally:
            with self.lock:
                self.refreshing = False
                self.left_to_check = 0

    def refresh(self, retry=False):
        """Fetch the source list, then check postings that have no saved label."""
        listings = self.fetch()
        matches = {item["id"]: item for item in sherpa.find_matches(listings)}
        with self.lock:
            self.matches = matches
            self.open_ids = {item["id"] for item in listings if sherpa.is_open(item)}
            self.error = ""
            saved = self.labels()
            dropped = sherpa.load(self.folder / sherpa.DROPPED_FILE, {})
            todo = [
                item for item in matches.values()
                if item["id"] not in dropped and self._needs_check(
                    saved.get(item["id"]), retry)
            ]
            self.left_to_check = len(todo)
        for number, item in enumerate(todo):
            if number:
                time.sleep(self.pause)
            try:
                verdict, _ = self.check(item)
            except Exception:  # one bad page must never stop the rest
                verdict = postings.Verdict(postings.UNREADABLE)
            with self.lock:
                saved = self.labels()
                saved[item["id"]] = {
                    "label": verdict.label, "phrase": verdict.phrase,
                    "checked": int(time.time()),
                }
                sherpa.save(self.folder / LABELS_FILE, saved)
                self.left_to_check -= 1

    @staticmethod
    def _needs_check(entry, retry):
        if entry is None:
            return True
        return entry["label"] == postings.UNREADABLE and (
            retry or time.time() - entry["checked"] > RETRY_AFTER
        )

    # --- Reading ---

    def snapshot(self):
        """Everything the page shows, newest first."""
        with self.lock:
            applications = self.applications()
            saved = self.labels()
            dropped = sherpa.load(self.folder / sherpa.DROPPED_FILE, {})
            rows = []
            for id_ in self.matches.keys() | applications.keys():
                tracked = applications.get(id_, {})
                if id_ in self.matches:
                    row = self._details(self.matches[id_])
                else:
                    row = {name: tracked[name] for name in
                           ("company", "title", "location", "url", "date_posted", "notes")}
                manual = tracked.get("manual", False)
                if manual:
                    verdict = {"label": tracked["f1"], "phrase": ""}
                elif id_ in dropped:
                    verdict = {"label": postings.DROP, "phrase": dropped[id_]}
                else:
                    verdict = saved.get(id_, {"label": NOT_CHECKED, "phrase": ""})
                posted = row["date_posted"]
                rows.append(row | {
                    "id": id_,
                    "posted": sherpa.posted_date(row) if posted is not None else "",
                    "sort": posted if posted is not None else tracked["added"],
                    "f1": verdict["label"],
                    "phrase": verdict["phrase"],
                    "status": tracked.get("status", ""),
                    "no_reply": self._no_reply(tracked),
                    "manual": manual,
                    "availability": self._availability(id_, manual),
                })
            rows.sort(key=lambda row: (row["sort"], row["id"]), reverse=True)
            return {
                "listings": rows,
                "refreshing": self.refreshing,
                "left_to_check": self.left_to_check,
                "loaded": self.open_ids is not None,
                "error": self.error,
            }

    @staticmethod
    def _details(listing):
        return {
            "company": listing["company_name"],
            "title": listing["title"],
            "location": sherpa.location_text(listing),
            "url": listing["url"],
            "date_posted": listing["date_posted"],
            # Everything after the F-1 label, such as "check degree".
            "notes": sherpa.labels(listing | {"f1": postings.Verdict("")})[1:],
        }

    @staticmethod
    def _no_reply(tracked):
        """Days since applying, or 0 if it's too early to flag or not waiting."""
        if tracked.get("status") != "applied":
            return 0
        # Entries saved before "applied" existed only have the day they were added.
        days = int(time.time() - tracked.get("applied", tracked["added"])) // 86400
        return days if days >= NO_REPLY_DAYS else 0

    def _availability(self, id_, manual):
        if manual or id_ in self.matches:
            return ""
        if self.open_ids is None:  # don't guess before the list has loaded
            return ""
        return "no longer matches" if id_ in self.open_ids else "closed"

    # --- Tracking ---

    def set_status(self, id_, status):
        """Track a listing, or stop tracking it if the status is empty."""
        if status and status not in STATUSES:
            raise BadRequest("Unknown status.")
        with self.lock:
            applications = self.applications()
            entry = applications.get(id_)
            if not status:
                applications.pop(id_, None)
            elif entry:
                if status == "applied" != entry["status"]:
                    entry["applied"] = int(time.time())
                entry["status"] = status
            elif id_ in self.matches:
                # Keep the details, because the source may delete the listing.
                applications[id_] = self._details(self.matches[id_]) | {
                    "status": status, "added": int(time.time()), "manual": False,
                }
            else:
                raise BadRequest("That listing is gone. Reload the page.")
            sherpa.save(self.folder / APPLICATIONS_FILE, applications)

    def add(self, form):
        """Track an application Sherpa didn't find."""
        fields = {name: str(form.get(name) or "").strip() for name in
                  ("company", "title", "location", "url", "posted", "status", "f1")}
        if not fields["company"] or not fields["title"]:
            raise BadRequest("Company and role are required.")
        if fields["url"] and not fields["url"].lower().startswith(("https://", "http://")):
            raise BadRequest("The link must start with https:// or http://.")
        if fields["status"] not in STATUSES:
            raise BadRequest("Unknown status.")
        if fields["f1"] not in MANUAL_LABELS:
            raise BadRequest("Unknown F-1 label.")
        posted = None
        if fields["posted"]:
            try:
                day = datetime.strptime(fields["posted"], "%Y-%m-%d")
                posted = int(day.replace(hour=12, tzinfo=sherpa.TIMEZONE).timestamp())
            except (ValueError, OverflowError):
                raise BadRequest("The date isn't valid.") from None
        with self.lock:
            applications = self.applications()
            applications[f"manual-{uuid.uuid4()}"] = {
                "company": fields["company"], "title": fields["title"],
                "location": fields["location"], "url": fields["url"],
                "date_posted": posted, "notes": [], "status": fields["status"],
                "f1": fields["f1"], "added": int(time.time()), "manual": True,
            }
            sherpa.save(self.folder / APPLICATIONS_FILE, applications)


# --- Web server --------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if not self._from_this_computer():
            return
        if self.path == "/":
            self._reply(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/listings":
            self.server.dashboard.refresh_if_stale()
            self._json(200, self.server.dashboard.snapshot())
        else:
            self._json(404, {"error": "Not found."})

    def do_POST(self):
        if not self._from_this_computer():
            return
        # Browsers don't let other sites send this type without permission.
        if self.headers.get_content_type() != "application/json":
            self._json(415, {"error": "Send JSON."})
            return
        dashboard = self.server.dashboard
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 <= length <= MAX_BODY:
                raise BadRequest("Too much data.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise BadRequest("Send a JSON object.")
            if self.path == "/api/status":
                dashboard.set_status(str(data.get("id")), data.get("status"))
            elif self.path == "/api/add":
                dashboard.add(data)
            elif self.path == "/api/refresh":
                dashboard.start_refresh(retry=True)
            else:
                self._json(404, {"error": "Not found."})
                return
        except BadRequest as error:
            self._json(400, {"error": str(error)})
        except ValueError:
            self._json(400, {"error": "Couldn't read that request or a saved file."})
        else:
            self._json(200, dashboard.snapshot())

    def _from_this_computer(self):
        """Refuse other host names, so a website can't point its own at this server."""
        port = self.server.server_port
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._json(403, {"error": "Forbidden."})
        return False

    def _json(self, status, data):
        self._reply(status, json.dumps(data).encode(), "application/json")

    def _reply(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def make_server(dashboard, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.dashboard = dashboard
    return server


def use_mac_certificates():
    """Python from python.org has no certificates until its installer script runs."""
    if not ssl.get_default_verify_paths().cafile and os.path.exists(MAC_CERTIFICATES):
        os.environ.setdefault("SSL_CERT_FILE", MAC_CERTIFICATES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true",
                        help="don't open the page automatically")
    args = parser.parse_args()

    use_mac_certificates()
    try:
        dashboard = Dashboard()
    except ValueError as error:
        parser.exit(1, f"{APPLICATIONS_FILE} or {LABELS_FILE} is damaged: {error}\n")
    try:
        server = make_server(dashboard, args.port)
    except OSError as error:
        parser.exit(1, f"Can't use port {args.port} ({error}). Try --port 8766.\n")
    dashboard.start_refresh()
    url = f"http://127.0.0.1:{args.port}"
    print(f"Sherpa dashboard: {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
