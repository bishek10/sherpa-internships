import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import dashboard
import sherpa
from postings import DROP, FRIENDLY, NOT_STATED, UNREADABLE, Verdict
from test_sherpa import listing

FORM = {"company": "Other Co", "title": "Web Intern", "status": "applied",
        "f1": "not checked"}


class DashboardCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.source = [listing(id="a"), listing(id="b", date_posted=1797948078)]
        self.verdicts = {}
        self.checked = []
        self.board = self.start()

    def start(self):
        """A dashboard with nothing in memory, as after a restart."""
        return dashboard.Dashboard(
            self.folder, fetch=lambda: self.source, check=self.check, pause=0)

    def check(self, item):
        self.checked.append(item["id"])
        return self.verdicts.get(item["id"], Verdict(NOT_STATED)), "ok"

    def rows(self, board=None):
        return {row["id"]: row for row in (board or self.board).snapshot()["listings"]}


class ListingTests(DashboardCase):
    def test_shows_only_matches_newest_first(self):
        self.source.append(listing(id="c", active=False))
        self.board.refresh()
        rows = self.board.snapshot()["listings"]
        self.assertEqual([row["id"] for row in rows], ["b", "a"])
        self.assertEqual(
            (rows[0]["company"], rows[0]["title"], rows[0]["location"],
             rows[0]["posted"], rows[0]["url"], rows[0]["f1"]),
            ("Acme", "Software Engineer Intern", "Atlanta, GA", "Dec 22, 2026",
             "https://example.com/apply", NOT_STATED))

    def test_labels_are_saved_and_not_checked_again(self):
        self.verdicts["a"] = Verdict(FRIENDLY, "We accept CPT.")
        self.board.refresh()
        self.assertEqual(self.checked, ["b", "a"])
        restarted = self.start()
        restarted.refresh()
        self.assertEqual(self.checked, ["b", "a"])
        row = self.rows(restarted)["a"]
        self.assertEqual((row["f1"], row["phrase"]), (FRIENDLY, "We accept CPT."))

    def test_unreadable_postings_are_retried_later_or_on_request(self):
        self.source = [listing(id="a")]
        self.verdicts["a"] = Verdict(UNREADABLE)
        self.board.refresh()
        self.board.refresh()
        self.assertEqual(len(self.checked), 1)
        self.board.refresh(retry=True)
        self.assertEqual(len(self.checked), 2)
        with mock.patch("dashboard.RETRY_AFTER", -1):
            self.board.refresh()
        self.assertEqual(len(self.checked), 3)

    def test_a_crashing_check_does_not_stop_the_rest(self):
        self.board.check = mock.Mock(side_effect=[RuntimeError, (Verdict(FRIENDLY), "")])
        self.board.refresh()
        self.assertEqual((self.rows()["b"]["f1"], self.rows()["a"]["f1"]),
                         (UNREADABLE, FRIENDLY))

    def test_uses_the_daily_run_drops_without_changing_its_files(self):
        sherpa.save(self.folder / "dropped.json", {"a": "US citizens only"})
        before = (self.folder / "dropped.json").read_text()
        self.verdicts["b"] = Verdict(DROP, "No F-1.")
        self.board.refresh()
        self.board.set_status("b", "saved")
        self.assertEqual(self.checked, ["b"])
        self.assertEqual((self.rows()["a"]["f1"], self.rows()["a"]["phrase"]),
                         (DROP, "US citizens only"))
        self.assertEqual((self.folder / "dropped.json").read_text(), before)
        self.assertEqual({path.name for path in self.folder.iterdir()},
                         {"dropped.json", "labels.json", "applications.json"})

    def test_failed_refresh_keeps_listings_and_reports(self):
        self.board.refresh()
        self.board.fetch = mock.Mock(side_effect=OSError("offline"))
        self.board._refresh(False)
        result = self.board.snapshot()
        self.assertEqual(len(result["listings"]), 2)
        self.assertIn("offline", result["error"])
        self.assertFalse(result["refreshing"])


class TrackerTests(DashboardCase):
    def test_status_survives_restart_and_closing(self):
        self.board.refresh()
        self.board.set_status("a", "applied")
        self.board.set_status("a", "interviewing")
        self.source = [listing(id="b")]  # "a" is gone from the source

        restarted = self.start()
        row = self.rows(restarted)["a"]
        self.assertEqual((row["status"], row["availability"]), ("interviewing", ""))
        restarted.refresh()
        row = self.rows(restarted)["a"]
        self.assertEqual((row["company"], row["status"], row["availability"], row["f1"]),
                         ("Acme", "interviewing", "closed", NOT_STATED))

    def test_open_listing_that_stops_matching_is_not_called_closed(self):
        self.board.refresh()
        self.board.set_status("a", "saved")
        self.source = [listing(id="a", locations=["NYC"])]
        self.board.refresh()
        self.assertEqual(self.rows()["a"]["availability"], "no longer matches")

    def test_clearing_a_status_stops_tracking(self):
        self.board.refresh()
        self.board.set_status("a", "saved")
        self.board.set_status("a", "")
        self.assertEqual(self.rows()["a"]["status"], "")
        self.assertEqual(self.board.applications(), {})

    def test_flags_applications_with_no_reply(self):
        self.board.refresh()
        day = 86400
        with mock.patch("dashboard.time.time", return_value=0):
            self.board.set_status("a", "saved")
        with mock.patch("dashboard.time.time", return_value=10 * day):
            self.board.set_status("a", "applied")  # the wait starts here
        for now, status, expected in ((30, "applied", 0), (31, "applied", 21),
                                      (40, "applied", 30), (40, "interviewing", 0),
                                      (40, "applied", 0)):
            with self.subTest(now=now, status=status), \
                    mock.patch("dashboard.time.time", return_value=now * day):
                self.board.set_status("a", status)
                self.assertEqual(self.rows()["a"]["no_reply"], expected)

    def test_no_reply_counts_from_added_for_older_entries(self):
        with mock.patch("dashboard.time.time", return_value=0):
            self.board.add(FORM)
        with mock.patch("dashboard.time.time", return_value=25 * 86400):
            self.assertEqual([row["no_reply"] for row in self.rows().values()], [25])

    def test_bad_status_or_listing(self):
        self.board.refresh()
        for id_, status in (("a", "hired"), ("missing", "saved")):
            with self.subTest(id=id_), self.assertRaises(dashboard.BadRequest):
                self.board.set_status(id_, status)

    def test_add_and_delete_by_hand(self):
        self.board.add(FORM | {"posted": "2027-01-05", "url": "https://other.example"})
        self.board.add(FORM | {"company": "No Date"})
        rows = {row["company"]: row for row in self.rows(self.start()).values()}
        row = rows["Other Co"]
        self.assertEqual((row["posted"], row["status"], row["manual"], row["availability"]),
                         ("Jan 05, 2027", "applied", True, ""))
        self.assertEqual(rows["No Date"]["posted"], "")
        self.board.set_status(row["id"], "")
        self.assertNotIn(row["id"], self.rows())

    def test_add_rejects_bad_input(self):
        for change in ({"company": " "}, {"title": ""}, {"url": "javascript:alert(1)"},
                       {"status": ""}, {"f1": "maybe"}, {"posted": "soon"}):
            with self.subTest(change=change), self.assertRaises(dashboard.BadRequest):
                self.board.add(FORM | change)
        self.assertEqual(self.board.applications(), {})

    def test_damaged_file_is_not_overwritten(self):
        (self.folder / "applications.json").write_text("{oops")
        with self.assertRaises(ValueError):
            self.start()
        self.assertEqual((self.folder / "applications.json").read_text(), "{oops")


class ServerTests(DashboardCase):
    def setUp(self):
        super().setUp()
        self.board.refresh()
        self.board.last_attempt = dashboard.time.monotonic()
        self.server = dashboard.make_server(self.board, 0)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        return response.status, response.read()

    def test_page_and_listings(self):
        self.assertIn(b"<title>Sherpa</title>", self.request("GET", "/")[1])
        status, body = self.request("GET", "/api/listings")
        self.assertEqual((status, len(json.loads(body)["listings"])), (200, 2))
        self.assertEqual(self.request("GET", "/applications.json")[0], 404)

    def test_saves_a_status(self):
        body = json.dumps({"id": "a", "status": "applied"})
        status, _ = self.request("POST", "/api/status", body,
                                 **{"Content-Type": "application/json"})
        self.assertEqual((status, self.rows()["a"]["status"]), (200, "applied"))

    def test_refuses_other_sites(self):
        body = json.dumps({"id": "a", "status": "applied"})
        self.assertEqual(self.request("GET", "/api/listings", Host="evil.example")[0], 403)
        self.assertEqual(self.request("POST", "/api/status", body,
                                      **{"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.board.applications(), {})

    def test_bad_requests(self):
        for body in ("nope", "[]", json.dumps({"id": "a", "status": "hired"})):
            with self.subTest(body=body):
                status, _ = self.request("POST", "/api/status", body,
                                         **{"Content-Type": "application/json"})
                self.assertEqual(status, 400)


if __name__ == "__main__":
    unittest.main()
