# Sherpa

Finds new Summer 2027 CS internships, reads each posting for its visa rules, and
emails me the ones that aren't closed to F-1 students. A local dashboard tracks
applications.

![Searching, filtering by F-1 label and saving a listing in the dashboard](docs/demo.gif)

*Real listings from December 27, 2026. The saved one is just for the demo.*

## Why

Internship lists rarely say whether international students can apply. The answer is
usually one sentence deep in the posting, so you can fill out a whole application
before finding out it was closed to you. Sherpa looks for that sentence and shows it.

On December 27, 2026:

| Step | Listings |
|---|---|
| In the source list | 18,886 |
| Open, right field, location, term and degree | 108 |
| Closed to F-1 students, so hidden | 22 |
| Left to look at | 86 |

## How it works

1. GitHub Actions runs `sherpa.py` every day (off in this copy; see
   [Daily schedule](docs/details.md#daily-schedule)). It downloads the
   [SimplifyJobs list](https://github.com/SimplifyJobs/Summer2027-Internships) and
   keeps the matches.
2. `postings.py` reads each new match's posting and labels it. If it finds a rule,
   it quotes the phrase so you can check it yourself.
3. New matches arrive in one email a day.
4. `dashboard.py` shows every open match, tracks where each application stands and
   flags ones with no reply after 3 weeks.

Built with Python's standard library and plain HTML, CSS and JavaScript, so there are
no packages to install. It has 73 tests, and none need the network.

## Quick start

Needs Python 3.10+.

```sh
git clone https://github.com/bishek10/sherpa-internships.git
cd sherpa-internships
python3 dashboard.py          # opens the dashboard in your browser
python3 sherpa.py --dry-run   # prints the email; sends and saves nothing
python3 -m unittest           # runs the tests
```

If a Mac reports `CERTIFICATE_VERIFY_FAILED`, run
`export SSL_CERT_FILE=/etc/ssl/cert.pem` first.

![Remote listings in the dashboard, with the sponsorship phrase quoted under each label](docs/dashboard.png)

## More

Filter rules, label meanings, email setup and the daily schedule are in
[docs/details.md](docs/details.md).
