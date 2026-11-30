"""Rule-based resume parsing: experience, education, certifications, years of experience
from date ranges, and the text masking used by Fair Review.

Everything here is keyword and pattern matching (no trained model), so accuracy depends on
how the resume is written. Entries that cannot be read are skipped instead of guessed.
"""
import logging
import re
from datetime import date

from .models import Certification, Education, Experience

logger = logging.getLogger(__name__)

MAX_DESCRIPTION_CHARS = 600

# --- text clean-up ---------------------------------------------------------------------------

MOJIBAKE = {
    'Ã¢â‚¬Â¢': '•',
    'â€¢': '•',
    'â€“': '-',
    'â€”': '-',
    'â€™': "'",
    'â€˜': "'",
    'â€œ': '"',
    'ï¼\u200b': '-',
    'ï¼': '-',
}
JUNK_RE = re.compile(r'[ÃÂâï][\u0080-\u00bf\u2000-\u20ff\u200b]{1,3}')


def clean_text(text):
    """Fix the broken characters that some PDF generators leave behind (for example 'â€“')."""
    for bad, good in MOJIBAKE.items():
        text = text.replace(bad, good)
    text = JUNK_RE.sub(' ', text)
    # Bullets often come out as control or private-use characters (for example '\x7f' or U+F0B7).
    text = re.sub(r'(?m)(^|\s)[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\uf000-\uf8ff]+[ \t]*', lambda m: m.group(1) + '\u2022 ', text)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
    return text.replace('\u200b', '')


def _flatten_fragments(text):
    """Some PDFs split one visual line into fragments; glue them back together."""
    # A heading on its own line is a real line break, even after a whitespace-only line.
    text = re.sub(rf'\n[ \t]+\n(?=(?:{HEADING_ALTERNATION})[ \t]*:?[ \t]*\n)', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'\n[ \t]+\n', ' ', text)   # whitespace-only line = layout break inside a line
    text = re.sub(r'[ \t]+\n', ' ', text)     # trailing space = the line continues
    return text


def to_lines(text):
    lines = (re.sub(r'\s+', ' ', line).strip() for line in _flatten_fragments(clean_text(text)).splitlines())
    return [line for line in lines if line]


# --- dates ---------------------------------------------------------------------------------------

MONTH_PATTERN = r'\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
YEAR_PATTERN = r'(?:19|20)\d{2}'
DATE_PATTERN = rf'(?:{MONTH_PATTERN}\.?,?\s*{YEAR_PATTERN}|\d{{1,2}}/{YEAR_PATTERN}|{YEAR_PATTERN})'
PRESENT_PATTERN = r'(?:Present|Current|Now|Today|Ongoing)'
RANGE_RE = re.compile(
    rf'(?<![\w/])({DATE_PATTERN})\s*(?:to|[-–—]|until|through)\s*({DATE_PATTERN}|{PRESENT_PATTERN})(?![\w/])',
    re.IGNORECASE,
)
SINGLE_DATE_RE = re.compile(rf'(?<![\w/])(\d{{1,2}}/{YEAR_PATTERN}|{MONTH_PATTERN}\.?,?\s*{YEAR_PATTERN})(?![\w/])', re.IGNORECASE)
ANY_DATE_RE = re.compile(rf'(?<![\w/])({DATE_PATTERN})(?![\w/])', re.IGNORECASE)

MONTH_NUMBERS = {name: number for number, name in enumerate(
    ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], start=1)}


def parse_date(token):
    """'08/2014', 'August 2014' or '2014' -> date; 'Present'/'Current' -> None."""
    token = token.strip()
    if re.fullmatch(PRESENT_PATTERN, token, re.IGNORECASE):
        return None
    slash = re.fullmatch(r'(\d{1,2})/((?:19|20)\d{2})', token)
    if slash:
        month, year = int(slash.group(1)), int(slash.group(2))
        return date(year, month, 1) if 1 <= month <= 12 else date(year, 1, 1)
    named = re.fullmatch(rf'({MONTH_PATTERN})\.?,?\s*({YEAR_PATTERN})', token, re.IGNORECASE)
    if named:
        return date(int(named.group(2)), MONTH_NUMBERS[named.group(1)[:3].lower()], 1)
    year = re.fullmatch(YEAR_PATTERN, token)
    return date(int(token), 1, 1) if year else None


# --- sections ------------------------------------------------------------------------------------

EXPERIENCE_HEADINGS = {
    'experience', 'work experience', 'professional experience', 'work history', 'employment history',
    'employment', 'relevant experience', 'career history', 'professional background',
}
EDUCATION_HEADINGS = {
    'education', 'education and training', 'education & training', 'academic background',
    'educational background', 'academic qualifications',
}
CERTIFICATION_HEADINGS = {
    'certifications', 'certificates', 'licenses', 'licences', 'licenses and certifications',
    'certifications and licenses', 'certifications & licenses', 'licensure',
}
OTHER_HEADINGS = {
    'skills', 'summary', 'professional summary', 'career summary', 'highlights', 'accomplishments',
    'qualifications', 'objective', 'career objective', 'projects', 'references', 'awards', 'languages',
    'interests', 'additional information', 'affiliations', 'publications', 'core qualifications',
    'skills summary', 'volunteer experience', 'personal information', 'profile',
}


_ALL_HEADINGS = EXPERIENCE_HEADINGS | EDUCATION_HEADINGS | CERTIFICATION_HEADINGS | OTHER_HEADINGS
HEADING_ALTERNATION = '|'.join(re.escape(h) for h in sorted(
    _ALL_HEADINGS | {h.replace(' and ', ' & ') for h in _ALL_HEADINGS}, key=len, reverse=True))


def _heading_key(line):
    text = re.sub(r'\s+', ' ', line.strip().rstrip(':').strip().lower().replace('&', ' and '))
    if len(text) > 40:
        return None
    if text in EXPERIENCE_HEADINGS:
        return 'experience'
    if text in EDUCATION_HEADINGS:
        return 'education'
    if text in CERTIFICATION_HEADINGS:
        return 'certifications'
    if text in OTHER_HEADINGS:
        return 'other'
    return None


def split_sections(lines):
    sections = {'header': [], 'experience': [], 'education': [], 'certifications': [], 'other': []}
    current = 'header'
    for line in lines:
        key = _heading_key(line)
        if key:
            current = key
            continue
        sections[current].append(line)
    return sections


# --- experience ----------------------------------------------------------------------------------

LOCATION_END_RE = re.compile(r'\b(?:State|USA)\b')
COMPANY_SPLIT_RE = re.compile(r'\s+[-–—|]\s+|\s{2,}|\bCity\b|,')
SEPARATORS_RE = re.compile(r'^[\s,:;\-–—|•·▪]+|[\s,:;\-–—|•·▪]+$')
BULLET_RE = re.compile(r'^\s*[•·▪▫◦‣*\-–—]\s+')


def _tidy(text, limit=100):
    return SEPARATORS_RE.sub('', text or '')[:limit]


def _company_from(header_part):
    company = COMPANY_SPLIT_RE.split(header_part.strip(), maxsplit=1)[0]
    return _tidy(company) or 'Not stated'


def _split_after_location(text):
    """'Company - City , State for Math 7 ...' -> ('Company - City , State', 'for Math 7 ...')."""
    match = LOCATION_END_RE.search(text)
    if not match:
        return text, ''
    return text[:match.end()], text[match.end():]


def _new_entry(title, company, start, end, rest=''):
    return {
        'title': _tidy(title) or 'Not stated',
        'company': company or 'Not stated',
        'start_date': start,
        'end_date': end,
        'description': _tidy(rest, MAX_DESCRIPTION_CHARS),
    }


def _headers_in_line(line):
    """Entries for the date-range headers found at the start of a line."""
    matches = list(RANGE_RE.finditer(line))
    if not matches or matches[0].start() > 70:
        return []

    entries = []
    pending_title = line[:matches[0].start()]
    for index, match in enumerate(matches):
        start = parse_date(match.group(1))
        end = parse_date(match.group(2))
        following = matches[index + 1].start() if index + 1 < len(matches) else len(line)
        between = line[match.end():following]

        if index + 1 < len(matches):
            # Two headers on one line: the text after the last 'State' belongs to the next title.
            header_part, next_title = _split_after_location(between)
            if not next_title:
                words = between.split()
                header_part, next_title = ' '.join(words[:-3]), ' '.join(words[-3:])
            rest = ''
        else:
            header_part, rest = _split_after_location(between)

        if pending_title.strip():
            title, company = pending_title, _company_from(header_part)
            pipe_parts = [part.strip() for part in pending_title.split('|') if part.strip()]
            if len(pipe_parts) > 1:
                title, company = pipe_parts[0], _company_from(pipe_parts[1])
        else:
            # "2018 - 2020 Software Engineer, Acme": title and company follow the dates
            pieces = re.split(r'\s+[-–—|]\s+|,', between.strip(), maxsplit=2)
            title = pieces[0]
            company = _company_from(pieces[1]) if len(pieces) > 1 else 'Not stated'
            rest = ''

        entries.append(_new_entry(title, company, start, end, rest))
        pending_title = next_title if index + 1 < len(matches) else ''
    return entries


def _single_date_header(line):
    """'Student Teacher , 01/2012 Company Name - City , State' (one date, no range)."""
    match = SINGLE_DATE_RE.search(line)
    if not match or match.start() == 0 or match.start() > 60:
        return None
    title = line[:match.start()]
    if len(title.split()) > 5 or '.' in title or not title.strip()[0].isupper():
        return None
    rest = line[match.end():]
    start = parse_date(match.group(1))
    header_part, tail = _split_after_location(rest)
    if len(header_part) > 80:
        return None
    # A single date is a point in time, so it counts as zero duration, not as "until today".
    return _new_entry(title, _company_from(header_part), start, start, tail)


def _is_header_like(line):
    """A short plain line (no bullet, no full sentence) that could be a job title or a company name."""
    words = line.split()
    is_sentence = line.rstrip().endswith('.') and len(words) > 5   # 'Acme Software Inc.' is a name, not a sentence
    return not BULLET_RE.match(line) and len(line) <= 60 and len(words) <= 8 and not is_sentence \
        and not RANGE_RE.search(line)


def _has_job_word(text):
    return any(word.lower().strip(',.') in JOB_WORDS for word in text.split())


def _borrow_header_lines(bucket):
    """A date range on a line of its own: the title (and company) are the one or two short lines above it."""
    taken = []
    while bucket and len(taken) < 2 and _is_header_like(bucket[-1]):
        taken.insert(0, bucket.pop())
    if len(taken) == 2 and _has_job_word(taken[1]) and not _has_job_word(taken[0]):
        taken.reverse()   # "Acme Corp" above "Senior Developer": the job word marks the title
    title = taken[0] if taken else ''
    company = _company_from(taken[1]) if len(taken) > 1 else 'Not stated'
    return title, company


def parse_experience(lines):
    entries, current, awaiting_company = [], None, False
    orphan_lines = []   # lines seen before the first header
    for line in lines:
        bucket = current['lines'] if current is not None else orphan_lines
        first_range = RANGE_RE.search(line)
        if first_range:
            # Text before the last sentence end belongs to the previous entry's description.
            before = line[:first_range.start()]
            cut = max(before.rfind('. '), before.rfind('; '))
            if cut >= 0:
                bucket.append(line[:cut + 1])
                line = line[cut + 2:]
        found = _headers_in_line(line)
        if not found:
            single = _single_date_header(line)
            found = [single] if single else []
        if found:
            standalone = found[0]['title'] == 'Not stated' and found[0]['company'] == 'Not stated'
            if standalone:
                title, company = _borrow_header_lines(bucket)
                if title:
                    found[0]['title'], found[0]['company'] = _tidy(title) or 'Not stated', company
            for entry in found:
                entry['lines'] = [entry['description']] if entry['description'] else []
            entries.extend(found)
            current = found[-1]
            awaiting_company = current['company'] == 'Not stated' and current['title'] != 'Not stated'
            continue
        if awaiting_company and current is not None:
            awaiting_company = False
            if _is_header_like(line):   # a short line under the header is the company
                current['company'] = _company_from(line)
                continue
        line = BULLET_RE.sub('', re.sub(r'^[lo]\s+(?=[A-Z])', '', line))   # stray bullet characters
        bucket.append(line)

    unique, seen = [], set()
    for entry in entries:
        entry['description'] = _tidy(' '.join(entry.pop('lines')), MAX_DESCRIPTION_CHARS)
        key = (entry['title'].lower(), entry['start_date'], entry['end_date'])
        if key not in seen:
            seen.add(key)
            unique.append(entry)
    return unique


# --- education -----------------------------------------------------------------------------------

DEGREE_RE = re.compile(
    r'^(?P<degree>(?:Bachelor|Master|Associate|Doctor(?:ate)?|Ph\.?\s?D\.?|Diploma|MBA|B\.?S\.?|M\.?S\.?|B\.?A\.?|M\.?A\.?)'
    r'(?:\s+of(?:\s+the)?(?:\s+[A-Za-z]+){1,3}?)?)(?=\s*[:,]|\s+in\s|\s*$|\s+(?:19|20)\d{2})',
)
INSTITUTION_RE = re.compile(
    r"(?:(?:[A-Z][\w'&.-]*\s+){1,4}(?:University|College|Institute|School|Academy|Polytechnic)\b(?:\s+Online)?"
    r"(?:\s+of\s+(?!City\b)[A-Z][\w'-]*(?:\s+(?!City\b)[A-Z][\w'-]*){0,2})?"
    r"|(?:University|College|Institute)\s+of\s+(?:the\s+)?[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*){0,3})"
)


def _education_entry(line):
    degree_match = DEGREE_RE.match(line)
    institution_match = INSTITUTION_RE.search(line)
    if not degree_match and not institution_match:
        return None

    degree = _tidy(degree_match.group('degree')) if degree_match else 'Not stated'
    remainder = line[degree_match.end():] if degree_match else line
    date_match = ANY_DATE_RE.search(remainder)
    end = parse_date(date_match.group(1)) if date_match else None

    institution = ''
    inst_in_remainder = INSTITUTION_RE.search(remainder)
    if inst_in_remainder:
        institution = _tidy(inst_in_remainder.group(0))

    field = ''
    if degree_match:
        stops = [m.start() for m in (date_match, inst_in_remainder) if m]
        field_text = remainder[:min(stops)] if stops else remainder
        field = _tidy(re.sub(r'^\s*(?:in\b|:|,)\s*', '', field_text.strip()))
        if len(field) > 100:
            field = ''
    if not institution and not degree_match:
        return None
    return {
        'institution': institution or 'Not stated',
        'degree': degree,
        'field_of_study': field,
        'start_date': None,
        'end_date': end,
    }


def parse_education(lines):
    entries, seen = [], set()
    for line in lines:
        entry = _education_entry(line)
        if not entry:
            continue
        if entry['degree'] == 'Not stated' and entries and entries[-1]['institution'] == 'Not stated':
            entries[-1]['institution'] = entry['institution']   # school listed on the line below the degree
            entries[-1]['end_date'] = entries[-1]['end_date'] or entry['end_date']
            continue
        key = (entry['degree'].lower(), entry['institution'].lower(), entry['end_date'])
        if key not in seen:
            seen.add(key)
            entries.append(entry)
    return entries


# --- certifications ------------------------------------------------------------------------------

CERT_RE = re.compile(r'\b(?:certifications?|certificates?|certified|licen[sc]es?|licensed)\b', re.IGNORECASE)
CERT_NOUN_FIRST_RE = re.compile(r'^(?:Certifications?|Certificates?|Licen[sc]e)\b', re.IGNORECASE)


def _join_wrapped(lines):
    """Join a line to the one above when it clearly continues it: '(LPT), 2015' under 'Licensed Teacher'."""
    joined = []
    for line in lines:
        continues = joined and (line[0] in '(' or line[0].islower() or re.fullmatch(r'[\d,\s()-]+', line)
                                or joined[-1].rstrip().endswith((',', ' of', ' and', ' in', '-')))
        if continues:
            joined[-1] = f'{joined[-1]} {line}'
        else:
            joined.append(line)
    return joined


def parse_certifications(sections):
    """Certification lines from a Certifications section, or anywhere outside Experience."""
    entries, seen = [], set()
    pool = _join_wrapped(sections['certifications']) + sections['education'] + sections['other'] + sections['header']
    explicit = set(_join_wrapped(sections['certifications']))
    for index, line in enumerate(pool):
        if line in explicit or (CERT_RE.search(line) and len(line) <= 120):
            if len(line) > 120 or len(line.split()) < 2:
                continue
            name = line
            previous = pool[index - 1] if index else ''
            if (CERT_NOUN_FIRST_RE.match(line) and previous and len(previous.split()) <= 4
                    and not _heading_key(previous) and previous[-1] not in '.;:'
                    and not previous.lower().startswith('member') and not any(c.isdigit() for c in previous)):
                name = f'{previous} {line}'
            name = _tidy(re.sub(r"^(?:Earned|Holds?|Valid and Current)\s+", '', name, flags=re.IGNORECASE))
            key = name.lower()
            if name and key not in seen:
                seen.add(key)
                date_match = ANY_DATE_RE.search(name)
                entries.append({
                    'certificate_name': name,
                    'certificate_issuer': '',
                    'date_obtained': parse_date(date_match.group(1)) if date_match else None,
                })
    return entries


# --- saving --------------------------------------------------------------------------------------

def parse_sections(text):
    lines = to_lines(text)
    sections = split_sections(lines)
    return {
        'experience': parse_experience(sections['experience']),
        'education': parse_education(sections['education']),
        'certifications': parse_certifications(sections),
    }


def save_sections(resume):
    """Parse resume.raw_text and replace this resume's experience, education and certifications.

    Safe to run again; a parsing problem never stops the upload.
    """
    try:
        parsed = parse_sections(resume.raw_text)
    except Exception:
        logger.exception('Could not parse sections for resume %s', resume.pk)
        return
    resume.experience_entries.all().delete()
    resume.education_entries.all().delete()
    resume.certifications.all().delete()
    Experience.objects.bulk_create(Experience(resume=resume, **e) for e in parsed['experience'])
    Education.objects.bulk_create(Education(resume=resume, **e) for e in parsed['education'])
    Certification.objects.bulk_create(Certification(resume=resume, **e) for e in parsed['certifications'])


# --- years of experience -------------------------------------------------------------------------

def _mentions(entry, terms):
    text = f'{entry.title} {entry.description}'
    return any(re.search(r'(?<![\w+#])' + re.escape(term) + r'(?![\w+#])', text, re.IGNORECASE) for term in terms)


def years_of_experience(entries, skill_name='', today=None):
    """Years covered by the entries' date ranges (overlaps counted once).

    With skill_name, only entries whose title or description mention it are counted.
    A range with no end date runs until today; a single date counts as zero.
    """
    today = today or date.today()
    terms = [skill_name] if isinstance(skill_name, str) else list(skill_name or [])   # a name, or a name plus synonyms
    terms = [term for term in terms if term]
    spans = []
    for entry in entries:
        if not entry.start_date or (terms and not _mentions(entry, terms)):
            continue
        end = entry.end_date or today
        first = entry.start_date.year * 12 + entry.start_date.month
        last = end.year * 12 + end.month
        if last > first:
            spans.append([first, last])

    merged = []
    for first, last in sorted(spans):
        if merged and first <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], last)
        else:
            merged.append([first, last])
    return round(sum(last - first for first, last in merged) / 12, 1)


# --- Fair Review masking -------------------------------------------------------------------------

EMAIL_RE = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
URL_RE = re.compile(r'(?:https?://|www\.)\S+|\blinkedin\.com/\S+', re.IGNORECASE)
PHONE_RE = re.compile(r'(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{3,4}')
STREET_RE = re.compile(
    r'\b\d{1,5}\s+(?:[A-Z][\w.]*\s+){1,3}(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Way|Court|Ct)\b\.?')
ADDRESS_LINE_RE = re.compile(r'^(\s*(?:Home\s+)?Address\s*:).*$', re.IGNORECASE | re.MULTILINE)
ZIP_RE = re.compile(r'\b\d{5}(?:-\d{4})?\b')
GENDER_RE = re.compile(
    r'\b(?:he|she|him|her|hers|his|himself|herself|mr|mrs|ms|miss|mister|madam|sir|male|female|'
    r'gentleman|lady|husband|wife|mother|father)\b\.?', re.IGNORECASE)
JOB_WORDS = {
    'teacher', 'engineer', 'manager', 'developer', 'assistant', 'analyst', 'officer', 'specialist', 'director',
    'coordinator', 'designer', 'nurse', 'accountant', 'administrator', 'consultant', 'technician', 'supervisor',
    'representative', 'intern', 'professor', 'instructor', 'tutor', 'clerk', 'associate',
}


NOT_NAMES = {'resume', 'curriculum', 'vitae', 'cv', 'profile', 'biodata', 'personal', 'data', 'information', 'summary'}


def _looks_like_name_word(word):
    letters = word.replace("'", '').replace('’', '').replace('-', '')
    return letters.isalpha() and word[0].isupper() and (word[1:].islower() or word.isupper())


def detect_name(text):
    """A likely name from the first few lines (two to four Title Case words), or ''."""
    for line in to_lines(text)[:5]:
        if _heading_key(line):
            continue
        words = line.split()
        if 2 <= len(words) <= 4 and all(_looks_like_name_word(w) for w in words) \
                and not any(w.lower() in JOB_WORDS | NOT_NAMES for w in words):
            return line
    return ''


def _mask_phone(match):
    return '[phone hidden]' if sum(c.isdigit() for c in match.group(0)) >= 9 else match.group(0)


def anonymize_text(text, names=(), schools=()):
    """Hide the details Fair Review promises to hide: name, email, phone, links, address,
    school and gendered words. Qualifications stay readable."""
    masked = EMAIL_RE.sub('[email hidden]', text)
    masked = URL_RE.sub('[link hidden]', masked)
    masked = PHONE_RE.sub(_mask_phone, masked)
    masked = ADDRESS_LINE_RE.sub(r'\1 [address hidden]', masked)
    masked = STREET_RE.sub('[address hidden]', masked)
    masked = ZIP_RE.sub('[address hidden]', masked)

    for school in sorted({s for s in schools if s and s != 'Not stated'}, key=len, reverse=True):
        masked = re.sub(re.escape(school), '[school hidden]', masked, flags=re.IGNORECASE)
    masked = INSTITUTION_RE.sub('[school hidden]', masked)

    tokens = {t for name in names for t in re.split(r'\s+', name or '') if len(t) >= 3 and not t.isdigit()}
    for token in sorted(tokens, key=len, reverse=True):
        masked = re.sub(rf'(?<!\w){re.escape(token)}(?!\w)', '[name hidden]', masked, flags=re.IGNORECASE)

    return GENDER_RE.sub('[hidden]', masked)