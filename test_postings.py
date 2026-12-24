import gzip
import json
import unittest
from unittest import mock

import postings
from postings import DROP, FRIENDLY, NO_SPONSOR, NOT_STATED

FILLER = "You will build software with a friendly team and learn a lot. " * 25


def listing(url):
    return {"id": "id-1", "title": "Software Engineer Intern", "url": url}


class ClassifyTests(unittest.TestCase):
    def check(self, expected, samples):
        for text in samples:
            with self.subTest(text=text):
                self.assertEqual(postings.classify(text).label, expected)

    def test_requires_citizenship_or_permanent_residency(self):
        self.check(DROP, [
            "Must be a U.S. Citizen",
            "US citizenship required",
            "U.S. citizenship is required.",
            "Applicants must be United States citizens.",
            "Candidates must be a U.S. citizen or permanent resident.",
            "Must be either a US citizen or a green card holder.",
            "This role requires U.S. citizenship due to a federal contract.",
            "Open only to US citizens.",
            "Only U.S. citizens will be considered.",
            "Must have permanent residency in the US.",
            "Software Intern (U.S. Person Required)",
            "Must be a “U.S. person” as defined by ITAR.",
            "Applicants must be permanently authorized to work in the US.",
            "Permanent US work authorization required.",
            "Preferred Qualifications\nPython\nMust be a US citizen",
            "U.S. Citizenship: Required",
            "Must be a citizen of the United States.",
            "Must be a US Citizen, US National, or Green Card holder",
        ])

    def test_requires_clearance(self):
        self.check(DROP, [
            "Ability to obtain and maintain a Secret clearance",
            "Must be able to obtain a DoD security clearance.",
            "Active TS/SCI clearance",
            "Security clearance required",
            "Candidate must be eligible for a Top Secret clearance.",
            "Minimum Clearance Required to Start: TS/SCI with Polygraph",
        ])

    def test_only_says_it_does_not_sponsor(self):
        self.check(NO_SPONSOR, [
            "Acme does not sponsor applicants for U.S. work authorization.",
            "This role is not eligible for relocation or visa sponsorship.",
            "This internship is offered without visa sponsorship.",
            "Must be authorized to work in the US. No visa sponsorship.",
            "No visa sponsorship. Security clearance preferred.",
            "This position is not eligible for visa sponsorship.",
            "We do not sponsor visas for this position.",
            "We don't offer visa sponsorship.",
            "The company will not provide immigration sponsorship.",
            "Sponsorship will not be considered for this specific role.",
            "Visa sponsorship is not available.",
            "No visa sponsorship.",
            "Sponsorship: No",
            "This role is not open to visa sponsorship.",
            "Unfortunately, we aren't able to support visa sponsorship for interns.",
            "We are unable to sponsor applicants for work visas.",
        ])

    def test_applicants_must_not_need_sponsorship(self):
        self.check(DROP, [
            "Must be authorized to work in the U.S. without the need for "
            "employer sponsorship, now and in the future.",
            "You must be able to work in the U.S. without sponsorship.",
            "We are currently unable to consider applicants who would require "
            "current or future sponsorship for employment authorization.",
            "Applicants who need sponsorship now or in the future will not be "
            "considered.",
            "If you require sponsorship, we cannot consider your application.",
            "Applicants must have work authorization that does not now or in the "
            "future require sponsorship of a visa.",
            "We do not offer visa sponsorship. Must not require sponsorship now "
            "or in the future.",
            "We accept CPT, but candidates must not require sponsorship in the "
            "future.",
            "Candidates must not require sponsorship now or in the future.",
            "Does not require our assistance, now or in the future, through "
            "sponsorship or otherwise, to obtain employment authorization "
            "(including H-1B, STEM OPT/CPT, or TN status).",
        ])

    def test_excludes_students(self):
        self.check(DROP, [
            "We cannot accept candidates on CPT or OPT.",
            "F-1 students are not eligible for this role.",
            "OPT and CPT candidates will not be considered.",
        ])

    def test_friendly(self):
        self.check(FRIENDLY, [
            "We accept CPT and OPT students.",
            "F-1 visa holders are welcome to apply.",
            "This internship is eligible for CPT/OPT.",
            "We sponsor H-1B visas.",
            "We offer visa sponsorship.",
            "Visa sponsorship is available for this role.",
            "International students on F-1 visas with CPT are eligible.",
            "Must be authorized to work in the US (CPT/OPT accepted).",
            "OPT is accepted, but we do not sponsor H-1B visas.",
            "We do not sponsor H-1B visas, but we accept CPT and OPT.",
            "We are unable to sponsor visas. CPT and OPT students are welcome.",
        ])

    def test_unclear_wording_is_kept(self):
        self.check(NOT_STATED, [
            "Must be authorized to work in the US.",
            "Must be legally authorized to work in the United States on a "
            "full-time basis for the duration of the internship.",
            "Security clearance preferred.",
            "An active Secret clearance is a plus.",
            "A security clearance is not required.",
            "Security Clearance Required: None",
            "Clearance eligibility may be required by some government programs.",
            "Preferred Qualifications:\nPython\nActive Secret clearance",
            "US citizenship preferred.",
            "Some roles may require US citizenship.",
            "This role does not require U.S. citizenship.",
            "Must be a U.S. Citizen or National of the U.S., an alien lawfully "
            "admitted for permanent residence, or an alien authorized to work "
            "in the U.S. for this employer.",
            "Must be a U.S. person, or have the ability to obtain an export "
            "authorization.",
            "Must either be a “U.S. person” as defined by 22 C.F.R. § 120.62 or "
            "otherwise eligible for deemed export licensing.",
            "Future sponsorship is not generally supported for internships, but "
            "may be considered in limited circumstances.",
            "Visa sponsorship may be available case by case.",
            "Must be a U.S. citizen, permanent resident, or otherwise authorized "
            "to work in the U.S.",
            "Proof of U.S. citizenship or work authorization is required upon hire.",
            "We consider applicants with or without need for visa sponsorship.",
            "Candidates who require sponsorship should say so when applying.",
            "If you do not require sponsorship, skip the next question.",
        ])

    def test_equal_opportunity_text_is_kept(self):
        self.check(NOT_STATED, [
            "All applicants are considered without regard to race, national "
            "origin, citizenship status, or disability.",
            "We do not discriminate on the basis of citizenship or immigration "
            "status, as required by law.",
            "Equal opportunity employer regardless of citizenship.",
        ])

    def test_unrelated_words_are_kept(self):
        self.check(NOT_STATED, [
            "Metrics such as precision, recall, F1 score and ROC-AUC.",
            "You may opt out of texts. We support your choice to opt in.",
            "Must maintain inventory of clearance merchandise.",
            "Work with the executive sponsor of each project.",
            "Experience with security tools; clearance of tickets required.",
            "Customs clearance required",
            "Not limited to: sponsor meetings and events.",
            "Will you now or in the future require visa sponsorship?",
            "Are you a U.S. citizen?",
        ])

    def test_no_sponsorship_does_not_hide_a_real_bar(self):
        for bar in ("Must be a US citizen.", "Secret clearance required.",
                    "Permanent US work authorization required.",
                    "We do not accept CPT or OPT."):
            with self.subTest(bar=bar):
                self.assertEqual(
                    postings.classify(f"No visa sponsorship. {bar}"), (DROP, bar)
                )

    def test_no_sponsorship_keeps_its_phrase(self):
        self.assertEqual(
            postings.classify("Fun job. We do not sponsor visas for this role."),
            (NO_SPONSOR, "We do not sponsor visas for this role."),
        )

    def test_phrase_is_the_sentence(self):
        text = "Join us in the U.S. Applicants must be U.S. citizens. Apply now."
        self.assertEqual(
            postings.classify(text).phrase, "Applicants must be U.S. citizens."
        )

    def test_long_phrase_is_shortened_around_the_match(self):
        text = "word " * 100 + "and US citizenship required " + "word " * 100
        phrase = postings.classify(text).phrase
        self.assertIn("US citizenship required", phrase)
        self.assertLess(len(phrase), 320)

    def test_whole_posting(self):
        text = postings.html_to_text(
            "<h2>About</h2><p>We build\nrobots.</p><ul><li>Python</li>"
            "<li>Must be a <b>U.S.</b> citizen</li></ul>"
            "<p>All applicants considered without regard to citizenship.</p>"
        )
        verdict = postings.classify(text)
        self.assertEqual(verdict, (DROP, "Must be a U.S. citizen"))


class ReadTests(unittest.TestCase):
    """Saved sample responses. Nothing here uses the network."""

    def read(self, url, pages):
        def get(address):
            if address not in pages:
                raise OSError(f"HTTP Error 404 for {address}")
            return pages[address]
        return postings.read_posting(listing(url), get)

    def test_json_endpoints(self):
        body = f"<p>{FILLER}</p>"
        cases = {
            "https://acme.wd1.myworkdayjobs.com/en-US/Jobs/job/Atlanta/Intern_R1": (
                "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Jobs/job/Atlanta/Intern_R1",
                {"jobPostingInfo": {"title": "Intern", "jobDescription": body}},
            ),
            "https://x.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/42": (
                "https://x.oraclecloud.com/hcmRestApi/resources/latest/"
                "recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                "&finder=ById;Id=%2242%22,siteNumber=CX_1",
                {"items": [{"Title": "Intern", "ExternalDescriptionStr": body}]},
            ),
            "https://boards.greenhouse.io/acme/jobs/7": (
                "https://boards-api.greenhouse.io/v1/boards/acme/jobs/7",
                {"title": "Intern", "content": body.replace("<", "&lt;")},
            ),
            "https://jobs.lever.co/acme/abc/apply": (
                "https://api.lever.co/v0/postings/acme/abc",
                {"text": "Intern", "description": body, "lists": []},
            ),
            "https://apply.workable.com/acme/j/ABC/apply": (
                "https://apply.workable.com/api/v2/accounts/acme/jobs/ABC",
                {"title": "Intern", "description": body, "requirements": None},
            ),
        }
        for url, (endpoint, data) in cases.items():
            with self.subTest(url=url):
                text, note = self.read(url, {endpoint: json.dumps(data)})
                self.assertIn("friendly team", text)
                self.assertNotIn("<p>", text)
                self.assertEqual(note, "employer's site")

    def test_page_with_structured_data(self):
        data = {"@type": "JobPosting", "description": f"<p>{FILLER}</p>"}
        page = f'<script type="application/ld+json">{json.dumps(data)}</script>Menu'
        text, _ = self.read("https://acme.com/1", {"https://acme.com/1": page})
        self.assertIn("friendly team", text)
        self.assertNotIn("Menu", text)

    def test_plain_page(self):
        page = f"<h1>Software Engineer Intern</h1><p>{FILLER}</p><script>x()</script>"
        text, _ = self.read("https://acme.com/1", {"https://acme.com/1": page})
        self.assertIn("friendly team", text)
        self.assertNotIn("x()", text)

    def test_falls_back_to_simplify(self):
        data = {"props": {"pageProps": {"jobPosting": {
            "title": "Intern", "description": f"<p>{FILLER}</p>"}}}}
        copy = f'<script id="__NEXT_DATA__" type="a">{json.dumps(data)}</script>'
        bad_pages = {
            "blocked": {},
            "needs JavaScript": {"https://acme.com/1": "Please enable JavaScript"},
            "job closed": {"https://acme.com/1": "See our other openings. " * 80},
        }
        for name, pages in bad_pages.items():
            with self.subTest(name):
                text, note = self.read(
                    "https://acme.com/1",
                    pages | {"https://simplify.jobs/p/id-1": copy},
                )
                self.assertIn("friendly team", text)
                self.assertIn("Simplify", note)

    def test_unreadable(self):
        for url in ("https://acme.com/1", "https://x.myworkdayjobs.com/",
                    "https://x.oraclecloud.com/odd", "not a url"):
            with self.subTest(url=url):
                text, note = self.read(url, {})
                self.assertIsNone(text)
                self.assertTrue(note)

    def test_download_uses_a_timeout_and_unzips(self):
        with mock.patch("postings.urllib.request.urlopen") as urlopen:
            response = urlopen.return_value.__enter__.return_value
            response.read.return_value = gzip.compress(b"hello")
            self.assertEqual(postings.download("https://acme.com"), "hello")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], postings.TIMEOUT)

    def test_download_refuses_local_files(self):
        with self.assertRaises(ValueError):
            postings.download("file:///etc/passwd")


if __name__ == "__main__":
    unittest.main()
