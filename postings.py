"""Read a job posting and decide whether an F-1 student can apply."""

import gzip
import json
import re
import urllib.request
from html import unescape
from html.parser import HTMLParser
from typing import NamedTuple
from urllib.parse import urlsplit

TIMEOUT = 15  # seconds per connection or read
MAX_BYTES = 5_000_000
MIN_TEXT = 300  # shorter than this isn't a real job description
MIN_PAGE_TEXT = 1000  # plain pages also carry menus and footers

FRIENDLY = "F-1 friendly"
NO_SPONSOR = "no sponsorship, ask about CPT"
NOT_STATED = "not stated"
UNREADABLE = "couldn't read posting"
DROP = "drop"


class Verdict(NamedTuple):
    label: str
    phrase: str = ""


# --- Reading -----------------------------------------------------------------

class _TextExtractor(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "svg"}
    INLINE = {"a", "abbr", "b", "em", "font", "i", "mark", "small", "span",
              "strong", "sub", "sup", "u"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.structured = []  # JSON-LD blocks
        self.hidden = 0
        self.in_structured = False

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
            if dict(attrs).get("type") == "application/ld+json":
                self.in_structured = True
                self.structured.append("")
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
            self.in_structured = False
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_structured:
            self.structured[-1] += data
        elif not self.hidden:
            # Only tags start new lines; line breaks in the source don't.
            self.parts.append(re.sub(r"\s+", " ", data))


def _extract(markup):
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    lines = "".join(parser.parts).split("\n")
    text = "\n".join(filter(None, (" ".join(line.split()) for line in lines)))
    return text, parser.structured


def html_to_text(markup):
    return _extract(markup)[0]


def _strings(value):
    """Every string inside nested JSON, as separate HTML blocks."""
    if isinstance(value, str):
        return f"<div>{value}</div>"
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        return "".join(map(_strings, value))
    return ""


def page_text(markup):
    """Description from a page's JobPosting data, or else its visible text."""
    text, blocks = _extract(markup)
    for block in blocks:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        if isinstance(data, dict):
            data = data.get("@graph", [data])
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                fields = ("title", "description", "qualifications",
                          "responsibilities", "experienceRequirements")
                found = html_to_text(
                    unescape(_strings([item.get(name) for name in fields]))
                )
                if len(found) >= MIN_TEXT:
                    return found, True
    return text, False


def simplify_text(markup):
    """Description from Simplify's copy of a posting."""
    data = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', markup, re.DOTALL
    )
    posting = json.loads(data[1])["props"]["pageProps"]["jobPosting"]
    return html_to_text(_strings([posting.get("title"), posting["description"]]))


def download(url):
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("not a web address")
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 (compatible; job-reader)"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        body = response.read(MAX_BYTES)
    if body.startswith(b"\x1f\x8b"):  # some sites compress without being asked
        body = gzip.decompress(body)
    return body.decode("utf-8", "replace")


def _looks_like(title, text):
    """False for "job closed" and "enable JavaScript" pages."""
    words = {word for word in re.findall(r"[a-z]{4,}", title.lower())}
    found = sum(word in text.lower() for word in words)
    return len(text) >= MIN_PAGE_TEXT and found * 2 >= len(words)


def employer_text(listing, get=download):
    """Text from the employer's site, using its JSON endpoint if it has one."""
    url = listing["url"]
    parts = urlsplit(url)
    host = parts.netloc.lower()
    path = [piece for piece in parts.path.split("/") if piece]

    if host.endswith(".myworkdayjobs.com"):
        if re.fullmatch(r"[a-z]{2}-[A-Z]{2}", path[0]):  # language prefix
            path = path[1:]
        tenant = host.split(".")[0]
        data = json.loads(get(
            f"https://{host}/wday/cxs/{tenant}/{path[0]}/{'/'.join(path[1:])}"
        ))["jobPostingInfo"]
        content = [data.get("title"), data["jobDescription"]]
    elif host.endswith(".oraclecloud.com"):
        site = path[path.index("sites") + 1]
        job = path[path.index("job") + 1]
        data = json.loads(get(
            f"https://{host}/hcmRestApi/resources/latest/"
            "recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
            f"&finder=ById;Id=%22{job}%22,siteNumber={site}"
        ))["items"][0]
        content = [
            value for name, value in data.items()
            if name == "Title" or name.endswith("Str")
        ]
    elif host in ("boards.greenhouse.io", "job-boards.greenhouse.io"):
        data = json.loads(get(
            f"https://boards-api.greenhouse.io/v1/boards/{path[0]}/jobs/{path[2]}"
        ))
        content = [data.get("title"), unescape(data["content"])]
    elif host == "jobs.lever.co":
        data = json.loads(get(
            f"https://api.lever.co/v0/postings/{path[0]}/{path[1]}"
        ))
        content = [data.get(name) for name in
                   ("text", "description", "lists", "additional")]
    elif host == "apply.workable.com":
        data = json.loads(get(
            f"https://apply.workable.com/api/v2/accounts/{path[0]}/jobs/{path[2]}"
        ))
        content = [data.get(name) for name in
                   ("title", "description", "requirements", "benefits")]
    else:
        text, structured = page_text(get(url))
        if structured or _looks_like(listing["title"], text):
            return text
        raise ValueError("page has no job description")

    text = html_to_text(_strings(content))
    if len(text) < MIN_TEXT:
        raise ValueError("job description is too short")
    return text


def read_posting(listing, get=download):
    """(text, note). Text is None if neither copy could be read."""
    try:
        return employer_text(listing, get), "employer's site"
    except Exception as error:  # one bad page must never stop the run
        problem = f"{type(error).__name__}: {error}"
    try:
        text = simplify_text(get(f"https://simplify.jobs/p/{listing['id']}"))
        if len(text) >= MIN_TEXT:
            return text, f"Simplify's copy, employer's site failed ({problem})"
    except Exception as error:
        problem += f"; Simplify: {type(error).__name__}: {error}"
    return None, problem


# --- F-1 rules ---------------------------------------------------------------
# Every rule looks at one sentence, and unclear wording is never a drop.

US = r"(?:\bu\.?\s?s\.?(?:a\.?)?|\bunited states|\bamerican)"
STATUS = (
    rf"(?:{US}[\s-]*(?:citizen(?:ship|s)?|persons?|nationals?|permanent residen\w+)"
    rf"|citizens?(?:hip)? (?:of|in) (?:the )?{US}"
    r"|(?:lawful |legal )?permanent residen\w+|green card)"
)
NOT = (
    r"(?:\bnot|n['’]t|\bunable to|\bcannot|\bnever|\bneither|\bnor)"
)


def _any(*patterns):
    return re.compile("|".join(patterns), re.IGNORECASE)


REQUIRES_STATUS = _any(
    rf"\b(?:must|(?:need|has|have|required) to)\s+(?:\w+\s+){{0,2}}?"
    rf"(?:be|have|hold|possess)\s+(?:(?:an?|either|currently|the)\s+)*[\"“(]*{STATUS}",
    rf"{STATUS}[\"”):]*\s+(?:status\s+)?(?:(?:is|are)\s+)?(?:strictly\s+)?"
    r"(?:required|mandatory|necessary|only)\b",
    rf"\brequires?\s+(?:\w+\s+){{0,3}}?{STATUS}",
    rf"\b(?:only|limited to|restricted to)\s+(?:(?:open )?to\s+)?{STATUS}",
    # Permission that doesn't expire, which a student visa can't give.
    rf"\bpermanent(?:ly)?\s+(?:{US}\s+)?(?:work\s+)?authoriz(?:ed|ation)\b",
)
# "...or an alien authorized to work", "...or able to get an export license"
OTHER_WAY_IN = _any(
    r"\bor\b(?:\W+(?!permanent|resident|green)\w+){0,4}?\W+"
    r"(?:authorized to work|(?:work|employment) authorization|work visa)",
    r"\bor\b[^.;]{0,60}\bexport\b[^.;]{0,20}(?:authoriz|licen)",
    r"\bor\b[^.;]{0,60}\bF-?1\b",
)
STATUS_OPTIONAL = _any(
    r"(?:citizen|person|residen)\w*[^.;,]{0,25}"
    r"(?:prefer|a plus|desir|not required|not necessary)",
    r"(?:prefer\w*|not require|may require|might require)[^.;,]{0,40}"
    r"(?:citizen|person|residen)",
)
EQUAL_OPPORTUNITY = _any(
    r"without regard", r"regardless of", r"discriminat", r"equal[\s-]opportunity"
)

SECURITY_CLEARANCE = _any(
    r"\b(?:security|secret|sci|dod|government|federal|public trust)[\s/-]+"
    r"(?:\w+\s+)?clearance",
    r"\bclearance\b.*(?:\bsecret\b|\bsci\b|polygraph)",
)
REQUIRES_CLEARANCE = _any(
    r"\b(?:must|requires?|required|needs?|able to|ability to|eligib\w+|obtain|"
    r"maintain|possess|hold|active|current|minimum)\b[^.;]{0,70}\bclearance",
    r"\bclearance\b[^.;]{0,50}\b(?:required|necessary|mandatory|must)\b",
)
CLEARANCE_OPTIONAL = _any(
    r"clearance[^.;]{0,50}(?:prefer|a plus|desir|bonus|nice to have|not required"
    r"|not necessary|may be required|might be required|:\s*(?:no\b|none|n/?a\b|not\b))",
    r"(?:prefer\w*|nice to have|bonus|not require|may require|no|desired)\b[^.;,]{0,50}clearance",
)

# The employer doesn't offer sponsorship. CPT needs none, so this is only a label.
NO_SPONSORSHIP = _any(
    rf"{NOT}\s+(?:\w+\s+){{0,3}}?(?:offer|provide|sponsor|support|consider|extend|"
    r"accept|hire)\b[^.;]{0,90}(?:\bsponsor|\bvisa)",
    rf"{NOT}\s+(?:\w+\s+){{0,2}}?sponsor\b[^.;]{{0,60}}"
    r"(?:visa|authoriz|immigra|applicant|candidate|h-?1b|employment|intern)",
    rf"{NOT}\s+(?:be\s+)?(?:eligible\s+(?:for|to receive)|open to)\b[^.;]{{0,60}}"
    r"(?:sponsorship|\bvisa)",
    r"\bineligible for\b[^.;]{0,40}sponsorship",
    rf"\bsponsorship\b[^.;,]{{0,40}}{NOT}\s+(?:(?:be|being|currently|an?)\s+)*"
    r"(?:available|offered|provided|considered|supported|possible|option)",
    r"\bsponsorship\s*(?:is\s+)?(?:unavailable|:\s*no(?:ne)?\b)",
    r"\bno\s+(?!need)(?:\w+\s+){0,3}?sponsorship",
    r"(?<!with or )\bwithout\b[^.;]{0,70}\bsponsor",
)
# The applicant can't need sponsorship, which rules out an F-1 student.
MUST_NOT_NEED_SPONSORSHIP = _any(
    # "must not require sponsorship"
    rf"{NOT}\s+(?:\w+\s+){{0,7}}?(?:requir(?:e|ing)|need)\b[^.;]{{0,110}}\bsponsor",
    # "unable to consider applicants who would require sponsorship"
    rf"{NOT}\s+(?:\w+\s+){{0,3}}?(?:consider|accept|hire|interview|employ)\b"
    r"[^.;]{0,60}\b(?:requir|need)\w*[^.;]{0,60}\bsponsor",
    # "applicants who need sponsorship will not be considered"
    rf"\b(?:requir|need)\w*[^.;]{{0,60}}\bsponsor\w*[^.;]{{0,60}}{NOT}\s+(?:be\s+)?"
    r"(?:considered|eligible|accepted|hired|consider|accept|hire)",
    # "authorized to work without sponsorship"
    r"\b(?:authoriz\w+|eligible|able|right|legally|ability)\b[^.;]{0,80}"
    r"(?<!with or )\bwithout\b[^.;]{0,70}\bsponsor",
)
# "not generally supported, but may be considered" isn't a clear no.
HEDGED = _any(
    rf"{NOT}\s+(?:generally|typically|usually|normally|always|guarantee)",
    r"\bcase[\s-]by[\s-]case", r"\bmay be (?:considered|available|offered|provided)",
)

# Case matters: "OPT" is a work permit and "opt" isn't. "F1 score" is a metric.
STUDENT = r"(?:\bF-1\b|\bF1(?=\s+(?:visa|student|status|OPT|CPT))|\bOPT\b|\bCPT\b)"
EXCLUDES_STUDENTS = re.compile(
    rf"(?i:{NOT}|\bno\b|\bineligible\b|\bexclud\w+)(?!\s+limited)[^.;,]{{0,60}}{STUDENT}"
    rf"|{STUDENT}[^.;,]{{0,50}}(?i:(?:{NOT}\s+(?:\w+\s+){{0,2}}?"
    r"(?:eligible|accept|consider|support|hire|permit|allow)|ineligible|excluded))"
)
ACCEPTS_STUDENTS = re.compile(
    rf"(?i:accept|welcom|eligib|consider|support|encourag|open to|allow|hire)"
    rf"\w*[^.;]{{0,60}}{STUDENT}"
    rf"|{STUDENT}[^.;]{{0,60}}(?i:accept|welcom|eligib|consider|support|encourag|"
    r"allow|may apply|can apply)"
)
SPONSORS = _any(
    r"\b(?:offer|provide|support)s?\s+(?:\w+\s+){0,2}?"
    r"(?:visa|immigration|h-?1b)\s+sponsorship",
    r"\b(?:we|will|can|do|does|to|company)\s+sponsors?\s+(?:\w+\s+){0,3}?"
    r"(?:visas?|h-?1b|work authorization)",
    r"\b(?:visa|immigration|h-?1b|work authorization)\s+sponsorship\s+"
    r"(?:(?:is|will be)\s+)?(?:available|offered|provided|possible)",
    r"\beligible for\s+(?:\w+\s+){0,2}?(?:visa|immigration|h-?1b)\s+sponsorship",
)
NEGATIVE = _any(NOT, r"\b(?:no|without|ineligible|if|may|might)\b")

OPTIONAL_HEADING = _any(
    r"prefer", r"nice to have", r"\bbonus", r"desired", r"\bpluses\b", r"a plus"
)
HEADING = _any(
    r"qualif", r"require", r"responsib", r"skills", r"\babout", r"benefit",
    r"what you", r"who you", r"education", r"compensation", r"\bpay\b",
)
STRONG = _any(r"\bmust\b", r"\brequire[sd]?\b")

SENTENCE_BREAK = re.compile(
    r"\n|\s*[•▪●]\s*"
    r"|(?:(?<=[.!?])(?<!U\.S\.)"
    r"|(?<=U\.S\.)(?!\s+(?i:person|citizen|permanent|national|government|export"
    r"|clearance|department|work|security)))\s+(?=[A-Z(“\"])"
)
CLAUSE_BREAK = re.compile(r";|\bbut\b|\bhowever\b|\balthough\b", re.IGNORECASE)


def _undotted(sentence):
    """ "U.S." as "US", same length, so its dots don't look like sentence ends."""
    return re.sub(
        r"\bU\.\s?S\.(?:A\.)?", lambda match: "US".ljust(len(match[0])),
        sentence, flags=re.IGNORECASE,
    )


def _clauses(sentence):
    """Clauses, padded so match positions still fit the whole sentence."""
    start = 0
    for gap in CLAUSE_BREAK.finditer(sentence):
        yield " " * start + sentence[start:gap.start()]
        start = gap.end()
    yield " " * start + sentence[start:]


def _sentences(text):
    """(sentence, optional) pairs. Optional: listed under "Preferred" or similar."""
    optional = False
    for line in SENTENCE_BREAK.split(text):
        line = " ".join(line.split())
        if not line:
            continue
        if len(line.split()) <= 8 and not STRONG.search(line):
            if OPTIONAL_HEADING.search(line):
                optional = True
            elif HEADING.search(line):
                optional = False
        elif len(line.split()) <= 4 and re.search(r"(?i)^(?:\w+ )?requirements?:?$", line):
            optional = False
        if not line.endswith("?"):  # application-form questions
            yield line, optional and not STRONG.search(line)


def _quote(sentence, match):
    """The sentence, or the part around the match if it's long."""
    if len(sentence) <= 220:
        return sentence
    start = max(0, min(match.start() - 60, len(sentence) - 220))
    end = max(start + 220, min(match.end(), start + 300))
    return (
        ("..." if start else "") + sentence[start:end].strip()
        + ("..." if end < len(sentence) else "")
    )


def _drop_match(sentence):
    """A clear bar other than sponsorship: citizenship, clearance or no F-1."""
    if (
        (match := REQUIRES_STATUS.search(sentence))
        and not OTHER_WAY_IN.search(sentence)
        and not STATUS_OPTIONAL.search(sentence)
        and not EQUAL_OPPORTUNITY.search(sentence)
    ):
        return match
    if (
        SECURITY_CLEARANCE.search(sentence)
        and (match := REQUIRES_CLEARANCE.search(sentence))
        and not CLEARANCE_OPTIONAL.search(sentence)
    ):
        return match
    for clause in _clauses(sentence):
        if match := EXCLUDES_STUDENTS.search(clause):
            return match
    return None


def _must_not_need_match(sentence):
    match = MUST_NOT_NEED_SPONSORSHIP.search(sentence)
    if not match or HEDGED.search(sentence):
        return None
    # "If you do not require sponsorship, ..." sets no rule.
    if re.search(rf"\bif\b[^.;,]*{NOT}[^.;,]*sponsor", sentence, re.IGNORECASE):
        return None
    return match


def classify(text):
    """Judge a posting's text, quoting the phrase behind the decision."""
    accepts = sponsors = no_offer = None
    for sentence, optional in _sentences(text):
        plain = _undotted(sentence)
        if not optional and (match := _drop_match(plain)):
            return Verdict(DROP, _quote(sentence, match))
        if match := _must_not_need_match(plain):
            return Verdict(DROP, _quote(sentence, match))
        if not no_offer and not HEDGED.search(plain) \
                and (match := NO_SPONSORSHIP.search(plain)):
            no_offer = _quote(sentence, match)
        for clause in _clauses(plain):
            if NEGATIVE.search(clause):
                continue
            if match := ACCEPTS_STUDENTS.search(clause):
                accepts = accepts or _quote(sentence, match)
            elif match := SPONSORS.search(clause):
                sponsors = sponsors or _quote(sentence, match)
    # Accepting CPT/OPT outweighs not offering sponsorship.
    if accepts:
        return Verdict(FRIENDLY, accepts)
    if no_offer:
        return Verdict(NO_SPONSOR, no_offer)
    if sponsors:
        return Verdict(FRIENDLY, sponsors)
    return Verdict(NOT_STATED)
