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
   [Daily schedule](#daily-schedule)). It downloads the
   [SimplifyJobs list](https://github.com/SimplifyJobs/Summer2027-Internships) and
   keeps the matches.
2. `postings.py` reads each new match's posting and labels it. If it finds a rule,
   it quotes the phrase so you can check it yourself.
3. New matches arrive in one email a day.
4. `dashboard.py` shows every open match and tracks where each application stands.

Built with Python's standard library and plain HTML, CSS and JavaScript, so there are
no packages to install. It has 71 tests, and none need the network.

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

## What it keeps

- Active, visible software, data and AI/ML roles
- In the Atlanta area, remote in the US, or listed only as "United States"
- Open to bachelor's students. Titles with PhD, Master's, MBA or postdoc are
  dropped unless they also mention bachelor's or undergrad
- Not marked as US-citizens-only or no sponsorship in the source list
- Not closed to F-1 students, according to the posting itself (see below)

Labels show what the source leaves unclear:

| Label | Meaning |
|---|---|
| F-1 friendly | The posting says it sponsors or accepts CPT/OPT. The phrase is shown. |
| no sponsorship, ask about CPT | The posting only says it doesn't offer sponsorship. CPT needs none from the employer, so ask if they accept it. The phrase is shown. |
| not stated | The posting doesn't clearly say either way, so check before applying. |
| couldn't read posting | The page couldn't be read, so check it yourself. |
| term not listed | The source doesn't say which term it's for. |
| check degree | The source doesn't list accepted degrees. |
| check location | The source only says "United States", so it may be on-site anywhere. |

These rules are at the top of `sherpa.py`.

## F-1 check

The source list rarely states sponsorship, so Sherpa reads each new match's
posting. It tries the employer's site first, then Simplify's copy.

It drops a listing only if the posting clearly:

- requires US citizenship, permanent residency, permanent work authorization or a
  security clearance
- excludes F-1, CPT or OPT
- won't consider applicants who need sponsorship now or in the future

It keeps unclear wording, such as "must be authorized to work in the US",
"clearance preferred", or "US citizen or otherwise authorized to work". A posting
that accepts CPT/OPT but won't sponsor H-1B counts as F-1 friendly.

Each drop is printed in the run log with the phrase behind it, and saved in
`dropped.json` so it isn't read again. To have one checked again, delete its line.
The rules match wording, so they can be wrong. They are in `postings.py`.

## Send the email from your computer

Copy `.env.example` to `.env`, fill it in, then run:

```sh
set -a; source .env; set +a
python3 sherpa.py
```

The first run sends every current match. Later runs send only new ones, or a short
"nothing new today" email, at most once a day and only if nothing else was sent
that day.

Sherpa saves its progress only after the email sends:

| File | Contents |
|---|---|
| `seen.json` | IDs already emailed. Delete it to start over. |
| `dropped.json` | IDs dropped by the F-1 check, with the phrase |
| `state.json` | New York dates of the last scheduled run and last email |

## Dashboard

```sh
python3 dashboard.py   # opens http://127.0.0.1:8765; Ctrl+C to stop
```

Shows every open match, newest first, and tracks your applications as saved,
applied, interviewing, rejected or skipped. Use "Add application" for ones Sherpa
didn't find. It runs only on your computer and doesn't affect the daily email.

The first start reads every posting for its F-1 label, which takes a few minutes.
Labels appear as they're found and are saved. Postings that couldn't be read are
tried again after a day, or when you click Refresh. Listings closed to F-1 students
are hidden unless you track them or pick "Closed to F-1" in the F-1 filter.

| File | Contents |
|---|---|
| `applications.json` | Tracked listings, kept even after a posting closes |
| `labels.json` | F-1 labels already checked. Delete it to check them all again. |

Git ignores both files, so they aren't pushed to GitHub or backed up there.

## Daily schedule

`.github/workflows/daily.yml` is scheduled hourly from 9:23 to 17:23 UTC and commits
the files above back to the repo. GitHub often starts scheduled runs hours late or
skips them, so the first one to finish sends the day's email and the rest exit.
Manual runs always go through.

1. Turn on 2-Step Verification for your Google account, then create an app
   password at <https://myaccount.google.com/apppasswords>.
2. In the GitHub repo, go to Settings > Secrets and variables > Actions and add
   `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD`. Add `EMAIL_TO` to send to a
   different address.
3. Go to Actions > Daily internship email > Run workflow to test it.
4. Uncomment `schedule` in `.github/workflows/daily.yml`. It is off in this copy.

If a run fails before the email sends, nothing is saved and the next run tries
again. If the email sends but saving to the repo fails, the next run repeats it.
