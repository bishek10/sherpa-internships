import contextlib
import io
import os
import smtplib
import ssl
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import sherpa
from postings import DROP, FRIENDLY, NO_SPONSOR, UNREADABLE, Verdict


def listing(**changes):
    """A listing that passes every filter, with optional changes."""
    base = {
        "id": "id-1",
        "company_name": "Acme",
        "title": "Software Engineer Intern",
        "category": "Software",
        "active": True,
        "is_visible": True,
        "terms": ["Summer 2027"],
        "locations": ["Atlanta, GA"],
        "degrees": ["Bachelor's"],
        "sponsorship": "Other",
        "date_posted": 1797948077,
        "url": "https://example.com/apply",
        "f1": Verdict("not stated"),
    }
    return base | changes


class FilterTests(unittest.TestCase):
    def check(self, field, passing, failing):
        for expected, values in ((True, passing), (False, failing)):
            for value in values:
                with self.subTest(field=field, value=value):
                    result = sherpa.is_match(listing(**{field: value}))
                    self.assertEqual(result, expected)

    def test_open(self):
        self.check("active", [True], [False])
        self.check("is_visible", [True], [False])

    def test_term(self):
        self.check(
            "terms",
            [["Summer 2027"], ["Fall 2026", "Summer 2027"], ["N/A"]],
            [["Summer 2026"], ["Fall 2027"], ["Summer 2028", "N/A"]],
        )

    def test_category(self):
        self.check(
            "category",
            ["Software", "Software Engineering", "AI/ML/Data",
             "Data Science, AI & Machine Learning"],
            ["Hardware", "Product", "Product Management", "Quant"],
        )

    def test_title(self):
        self.check(
            "title",
            ["Data Science Intern", "AI Intern", "Machine Learning Engineer Intern",
             "Front-End Engineer Intern", "Full Stack Engineer Intern", "Tech Intern"],
            ["Solar Intern", "Finance Operations Associate", "Compliance Intern",
             "Retail Intern", "Maintenance Intern"],
        )

    def test_location(self):
        self.check(
            "locations",
            [["Atlanta, GA"], ["Alpharetta, GA"], ["Remote in USA"],
             ["Remote in US"], ["NYC", "Duluth, GA"], ["United States"]],
            [["NYC"], ["Savannah, GA"], ["Augusta, GA"], ["Remote in Canada"],
             ["United States", "NYC"], ["Georgia"], ["Duluth, MN"], []],
        )

    def test_degree(self):
        self.check(
            "degrees",
            [["Bachelor's"], ["Bachelor's", "PhD"], []],
            [["Master's"], ["Master's", "PhD"], ["Associate's"]],
        )

    def test_advanced_degree_title(self):
        cases = {
            "PhD Data Science Intern": False,
            "Data Science Intern, Ph.D.": False,
            "Master's Software Intern": False,
            "Masters Software Intern": False,
            "MBA Data Intern": False,
            "Postdoctoral Data Fellow": False,
            "Post-Doc Data Fellow": False,
            "Software Intern - Bachelor's/Master's": True,
            "Data Science Intern (Undergrad or PhD)": True,
            "Undergraduate/MBA Data Intern": True,
            "Master Data Management Intern": True,
        }
        for title, expected in cases.items():
            for degrees in ([], ["Bachelor's", "PhD"]):
                with self.subTest(title=title, degrees=degrees):
                    result = sherpa.is_match(listing(degrees=degrees, title=title))
                    self.assertEqual(result, expected)

    def test_title_does_not_override_listed_degrees(self):
        item = listing(degrees=["PhD"], title="Undergraduate Data Intern")
        self.assertFalse(sherpa.is_match(item))

    def test_sponsorship(self):
        self.check(
            "sponsorship",
            ["Other", "Offers Sponsorship"],
            ["Does Not Offer Sponsorship", "U.S. Citizenship is Required"],
        )


class FormatTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(sherpa.labels(listing()), ["not stated"])
        self.assertEqual(
            sherpa.labels(listing(f1=Verdict(FRIENDLY, "We accept CPT."))),
            ['F-1 friendly: "We accept CPT."'],
        )
        self.assertEqual(
            sherpa.labels(listing(terms=["N/A"], degrees=[])),
            ["not stated", "term not listed", "check degree"],
        )
        self.assertEqual(
            sherpa.labels(listing(locations=["United States"])),
            ["not stated", "check location"],
        )

    def test_no_sponsorship_label_shows_its_phrase(self):
        item = listing(f1=Verdict(NO_SPONSOR, "No visa sponsorship."))
        expected = 'no sponsorship, ask about CPT: "No visa sponsorship."'
        self.assertIn(expected, sherpa.format_text([item]))
        self.assertIn("ask about CPT", sherpa.format_html([item]))

    def test_text_has_every_field(self):
        text = sherpa.format_text([listing(locations=["Atlanta, GA", "NYC"])])
        for part in ("Acme", "Software Engineer Intern", "Atlanta, GA (+1 more)",
                     "Dec 22, 2026", "not stated", "https://example.com/apply"):
            self.assertIn(part, text)

    def test_html_is_escaped(self):
        page = sherpa.format_html(
            [listing(company_name="<script>", url="javascript:alert(1)",
                     f1=Verdict(FRIENDLY, "<script>"))]
        )
        self.assertNotIn("<script>", page)
        self.assertNotIn("href", page)


class CheckTests(unittest.TestCase):
    def check_all(self, listings, **options):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = sherpa.check_all(listings, pause=0, **options)
        return *result, output.getvalue()

    def test_failed_fetch_is_kept_and_labeled(self):
        verdict, note = sherpa.check_posting(listing(), lambda _: (None, "HTTP 500"))
        self.assertEqual((verdict.label, note), (UNREADABLE, "HTTP 500"))

    def test_posting_text_is_judged(self):
        read = lambda _: ("Must be a US citizen.", "employer's site")
        verdict, _ = sherpa.check_posting(listing(), read)
        self.assertEqual(verdict, (DROP, "Must be a US citizen."))

    def test_source_saying_it_sponsors_counts_when_posting_is_silent(self):
        item = listing(sponsorship="Offers Sponsorship")
        for text, expected in ((None, FRIENDLY), ("Fun job.", FRIENDLY),
                               ("US citizenship required.", DROP)):
            with self.subTest(text=text):
                verdict, _ = sherpa.check_posting(item, lambda _: (text, ""))
                self.assertEqual(verdict.label, expected)

    def test_one_crash_does_not_stop_the_rest(self):
        def check(item):
            if item["id"] == "bad":
                raise RuntimeError("boom")
            return Verdict(DROP, "US citizens only"), "ok"

        kept, dropped, output = self.check_all(
            [listing(id="bad"), listing(id="next")], check=check
        )
        self.assertEqual(kept[0]["f1"].label, UNREADABLE)
        self.assertEqual(dropped[0]["id"], "next")
        self.assertIn("boom", output)

    def test_stops_reading_when_out_of_time(self):
        times = iter([0, 1, sherpa.READING_LIMIT + 1])
        kept, _, _ = self.check_all(
            [listing(id="a"), listing(id="b")],
            check=lambda _: (Verdict("not stated"), "ok"),
            clock=lambda: next(times),
        )
        self.assertEqual([item["f1"].label for item in kept],
                         ["not stated", UNREADABLE])


class RunTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.sent = []  # (subject, text, page)
        self.checked = []

    def check(self, listings):
        """Stands in for reading postings. IDs starting with "x" are dropped."""
        self.checked.append([item["id"] for item in listings])
        kept, dropped = [], []
        for item in listings:
            if item["id"].startswith("x"):
                item = item | {"f1": Verdict(DROP, "US citizens only")}
                dropped.append(item)
            else:
                kept.append(item)
        return kept, dropped

    def send(self, subject, text, page=None):
        self.sent.append((subject, text, page))

    def run_sherpa(self, listings, date="2027-01-05", **options):
        options = {"send": self.send, "check": self.check} | options
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            sherpa.run(folder=self.folder, fetch=lambda: listings, date=date, **options)
        return output.getvalue()

    def saved(self, name):
        return sherpa.load(self.folder / name, None)

    def files(self):
        return {path.name: path.read_text() for path in self.folder.iterdir()}

    @staticmethod
    def many(count):
        return [
            listing(id=f"id-{n}", company_name=f"Company{n}.", date_posted=1797948077 + n)
            for n in range(count)
        ]

    def test_first_run_sends_and_marks_all_newest_first(self):
        self.run_sherpa(self.many(25))
        subject, text, _ = self.sent[0]
        self.assertEqual(subject, "Sherpa: 25 new Summer 2027 internships")
        self.assertLess(text.index("Company24."), text.index("Company0."))
        self.assertEqual(len(self.saved("seen.json")), 25)

    def test_later_run_checks_and_sends_only_new(self):
        self.run_sherpa(self.many(25))
        self.run_sherpa(self.many(27))
        self.assertEqual(self.checked[1], ["id-26", "id-25"])
        self.assertEqual(self.sent[1][0], "Sherpa: 2 new Summer 2027 internships")

    def test_reads_the_original_seen_file(self):
        (self.folder / "seen.json").write_text('[\n"id-0",\n"id-1"\n]\n')
        self.run_sherpa(self.many(3))
        self.assertEqual(self.checked, [["id-2"]])
        self.assertEqual(self.saved("seen.json"), ["id-0", "id-1", "id-2"])

    def test_dropped_listing_is_logged_remembered_and_not_emailed(self):
        listings = [listing(id="x-1", company_name="SecretCo"), listing(id="id-1")]
        output = self.run_sherpa(listings)
        self.assertIn('Dropped: SecretCo - Software Engineer Intern: "US citizens only"',
                      output)
        self.assertNotIn("SecretCo", self.sent[0][1])
        self.assertEqual(self.saved("dropped.json"), {"x-1": "US citizens only"})
        self.assertEqual(self.saved("seen.json"), ["id-1"])
        self.run_sherpa(listings)
        self.assertEqual(self.checked[1], [])

    def test_nothing_new_email(self):
        self.run_sherpa([listing(id="x-1"), listing(id="x-2"), listing(active=False)])
        subject, text, _ = self.sent[0]
        self.assertEqual(subject, "Sherpa: nothing new today")
        for line in ("Listings scanned: 3", "Matching your filters: 2",
                     "New postings checked: 2", "Dropped as closed to F-1 students: 2"):
            self.assertIn(line, text)

    def test_nothing_new_email_at_most_once_a_day(self):
        self.run_sherpa([], date="2027-01-05")
        self.run_sherpa([], date="2027-01-05")
        self.assertEqual(len(self.sent), 1)
        self.run_sherpa([], date="2027-01-06")
        self.assertEqual(len(self.sent), 2)

    def test_no_nothing_new_email_after_a_real_one(self):
        self.run_sherpa(self.many(1))
        self.run_sherpa(self.many(1))
        self.assertEqual(len(self.sent), 1)

    def test_new_matches_are_sent_after_a_nothing_new_email(self):
        self.run_sherpa([])
        self.run_sherpa(self.many(1))
        self.assertEqual(len(self.sent), 2)

    def test_backup_skips_after_a_finished_scheduled_run(self):
        self.run_sherpa(self.many(1), scheduled=True)
        output = self.run_sherpa(self.many(5), scheduled=True)
        self.assertIn("already finished", output)
        self.assertEqual((len(self.sent), len(self.checked)), (1, 1))

        self.run_sherpa(self.many(5), scheduled=True, date="2027-01-06")
        self.assertEqual(len(self.sent), 2)

    def test_backup_runs_if_the_first_run_failed(self):
        def fail(*_):
            raise smtplib.SMTPException("no")

        with self.assertRaises(smtplib.SMTPException):
            self.run_sherpa(self.many(1), scheduled=True, send=fail)
        self.run_sherpa(self.many(1), scheduled=True)
        self.assertEqual(len(self.sent), 1)

    def test_manual_run_always_runs_and_does_not_block_the_schedule(self):
        self.run_sherpa(self.many(1))
        self.run_sherpa(self.many(2), scheduled=True)
        self.run_sherpa(self.many(3))
        self.assertEqual(len(self.sent), 3)

    def test_failed_send_saves_nothing(self):
        def fail(*_):
            raise smtplib.SMTPException("no")

        self.run_sherpa(self.many(3))
        before = self.files()
        listings = [*self.many(5), listing(id="x-1")]
        with self.assertRaises(smtplib.SMTPException):
            self.run_sherpa(listings, send=fail, scheduled=True)
        self.assertEqual(self.files(), before)

    def test_dry_run_prints_without_sending_or_saving(self):
        output = self.run_sherpa(self.many(3), dry_run=True)
        self.assertIn("Company2.", output)
        output = self.run_sherpa([], dry_run=True)
        self.assertIn("Nothing new today.", output)
        self.assertEqual((self.sent, self.files()), ([], {}))

    def test_today_is_the_new_york_date(self):
        # 03:00 UTC on Jan 6 is still the evening of Jan 5 in New York.
        moment = datetime(2027, 1, 6, 3, tzinfo=timezone.utc)
        with mock.patch("sherpa.datetime") as clock:
            clock.now.side_effect = moment.astimezone
            self.assertEqual(sherpa.today(), "2027-01-05")

    def test_email_contents(self):
        settings = {"GMAIL_ADDRESS": "me@example.com", "GMAIL_APP_PASSWORD": "ab cd"}
        with mock.patch.dict(os.environ, settings, clear=True), \
                mock.patch("sherpa.smtplib.SMTP_SSL") as smtp_class:
            sherpa.send_email("Hello", "text", "<p>page</p>")
        context = smtp_class.call_args.kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        smtp = smtp_class.return_value.__enter__.return_value
        smtp.login.assert_called_once_with("me@example.com", "abcd")
        message = smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], "me@example.com")
        self.assertEqual(message["Subject"], "Hello")


if __name__ == "__main__":
    unittest.main()
