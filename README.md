# Sherpa

Emails me new Summer 2027 CS internships once a day, using listings from
[SimplifyJobs/Summer2027-Internships](https://github.com/SimplifyJobs/Summer2027-Internships).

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

## Run it

Needs Python 3.10+ and no packages.

```sh
python3 sherpa.py --dry-run   # print the email; sends and saves nothing
python3 -m unittest           # run the tests; no network needed
```

If a Mac reports `CERTIFICATE_VERIFY_FAILED`, run
`export SSL_CERT_FILE=/etc/ssl/cert.pem` first.

To send a real email from your computer, copy `.env.example` to `.env`, fill it
in, then run:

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
