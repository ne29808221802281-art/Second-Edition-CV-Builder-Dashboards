#!/usr/bin/env python3
"""
SADAT CV builder: turns a student's form answers into an ATS-friendly CV (PDF + DOCX) and checks the result.

How the website uses it
  1. Build the form from FORM_SPEC (every field, whether it is required, the allowed values).
  2. Send the answers as a dict `cv` (see sample_cv()) to  build_cv(cv, out_dir, job_skills=[...])
     -> validates, writes the files, runs the ATS checker on every file, returns paths + report.
  3. Show the report to the student (errors must be fixed, warnings are advice) and offer the download.

Optional photo
  cv["options"]["include_photo"] = True  and  cv["personal"]["photo_path"] = "<uploaded image>"
  -> TWO versions are written: <name>_<template>_with_photo.* and <name>_<template>_ATS_no_photo.*  (the safe twin is always provided).
Custom sections
  cv["custom_sections"] = [{"title": "Hackathons", "entries": [{"heading": ..., "subheading": ..., "date": ..., "bullets": [...]}]}]
Section order
  cv["options"]["template"] = "classic" | "modern" | "europass" | "elegant" (look); cv["options"]["layout"] = "graduate" | "experienced"; or cv["options"]["section_order"] = ["summary", "education", "custom:Hackathons", ...]

Truthfulness: the checker reports which of the target job's skills the CV mentions; suggest_skills() proposes ONLY
skills the student has evidence for (from the matching engine's results). It never adds a skill the student lacks.

Command line
  python cv_builder.py --sample > sample_cv.json
  python cv_builder.py --spec   > cv_form_spec.json
  python cv_builder.py sample_cv.json --out cv_out --job-skills "SQL,Python,Power BI"
Needs: reportlab, python-docx, pypdf, Pillow  (pip install reportlab python-docx pypdf pillow)
"""
import argparse
import io
import json
import os
import re
import sys
from xml.sax.saxutils import escape

# ============================================================================== form spec (one source of truth)
def _f(key, label, type_="text", required=False, **kw):
    return {"key": key, "label": label, "type": type_, "required": required, **kw}

CEFR = ["A1", "A2", "B1", "B2", "C1", "C2"]
CEFR_HELP = "A1-A2 basic user, B1-B2 independent user, C1-C2 proficient user (CEFR)"
TEMPLATE_NAMES = ["classic", "modern", "europass", "elegant"]
LAYOUTS = ["graduate", "experienced"]
URL_HELP = "Paste the full address. It is shown as a clickable name, not as a long address."

FORM_SPEC = {
    "personal": {"label": "Personal details", "repeat": False, "fields": [
        _f("full_name", "Full name (in English)", required=True),
        _f("email", "Email", "email", True),
        _f("phone", "Phone, with country code", "phone", True, example="+20 100 000 0000"),
        _f("city", "City", required=True), _f("country", "Country", required=True),
        _f("linkedin", "LinkedIn profile URL", "url", help="Shown as your LinkedIn user name with a clickable link."),
        _f("github", "GitHub profile URL", "url", help="Shown as your GitHub user name with a clickable link."),
        _f("portfolio", "Portfolio or website", "url"),
        _f("nationality", "Nationality (optional)"),
        _f("date_of_birth", "Date of birth, YYYY-MM-DD (optional)", "date",
           help="Optional. Most employers do not need it; include it only if your target employer expects it."),
        _f("photo_path", "Photo (optional; see options.include_photo)", "image",
           help="Square, face clearly visible. A photo can reduce ATS compatibility, so an ATS-safe copy without it is also made."),
    ]},
    "headline": {"label": "Target role / headline", "repeat": False, "fields": [
        _f("headline", "Headline, e.g. 'Junior Data Analyst'", help="Use the title of the job you apply for.")]},
    "summary": {"label": "Summary (2-3 sentences)", "repeat": False, "fields": [
        _f("summary", "Summary", "textarea", help="Who you are, what you do best, what you want. Max 450 characters.")]},
    "education": {"label": "Education", "repeat": True, "min": 1, "fields": [
        _f("institution", "University / institute", required=True), _f("degree", "Degree, e.g. BSc", required=True),
        _f("field", "Field of study"), _f("location", "City, country"),
        _f("start", "Start (YYYY-MM)", "month"), _f("end", "End or expected end (YYYY-MM)", "month", True),
        _f("expected", "Not graduated yet (show 'Expected')", "bool"), _f("gpa", "GPA, e.g. 3.4/4.0"),
        _f("details", "Highlights (optional bullets)", "list")]},
    "experience": {"label": "Work experience and internships", "repeat": True, "min": 0, "fields": [
        _f("title", "Job title", required=True), _f("company", "Company", required=True), _f("location", "City, country"),
        _f("type", "Type", "select", options=["Full-time", "Part-time", "Internship", "Freelance", "Contract", "Volunteer"]),
        _f("start", "Start (YYYY-MM)", "month", True), _f("end", "End (YYYY-MM)", "month"),
        _f("current", "I still work here", "bool"),
        _f("bullets", "What you did (1-6 bullets; action + tool + result)", "list", True)]},
    "projects": {"label": "Projects (include your graduation project)", "repeat": True, "min": 0, "fields": [
        _f("name", "Project name", required=True), _f("role", "Your role"), _f("start", "Start (YYYY-MM)", "month"),
        _f("end", "End (YYYY-MM)", "month"),
        _f("link", "Project link (GitHub / demo)", "url", help="The project name becomes the clickable link. " + URL_HELP),
        _f("technologies", "Technologies", "list"), _f("bullets", "What you built and the result (1-4 bullets)", "list", True)]},
    "skills": {"label": "Skills (group them)", "repeat": True, "min": 1, "fields": [
        _f("group", "Group, e.g. Programming, Data, Cloud, Tools", required=True),
        _f("items", "Skills in this group", "list", True)]},
    "certifications": {"label": "Certifications", "repeat": True, "min": 0, "fields": [
        _f("name", "Certification", required=True), _f("issuer", "Issuer"), _f("date", "Date (YYYY-MM)", "month"),
        _f("link", "Certificate / verification link", "url", help="The certificate name becomes the clickable link. " + URL_HELP),
        _f("credential", "Credential ID")]},
    "mother_tongue": {"label": "Mother tongue", "repeat": False, "fields": [
        _f("mother_tongue", "Mother tongue(s), e.g. Arabic")]},
    "languages": {"label": "Foreign languages", "repeat": True, "min": 0, "help": CEFR_HELP, "fields": [
        _f("language", "Language", required=True),
        _f("overall", "Overall level", "select", options=CEFR),
        _f("listening", "Listening", "select", options=CEFR), _f("reading", "Reading", "select", options=CEFR),
        _f("speaking", "Speaking", "select", options=CEFR), _f("writing", "Writing", "select", options=CEFR),
        _f("certificate", "Language certificate, e.g. IELTS Academic (optional)"),
        _f("certificate_score", "Certificate score, e.g. 7.5 or C1"), _f("certificate_date", "Certificate date (YYYY-MM)", "month"),
        _f("certificate_link", "Certificate link", "url", help="The certificate name becomes the clickable link.")]},
    "awards": {"label": "Awards and honors", "repeat": True, "min": 0, "fields": [
        _f("title", "Award", required=True), _f("issuer", "Awarded by"), _f("date", "Date (YYYY-MM)", "month"),
        _f("details", "Details (optional bullets)", "list")]},
    "volunteering": {"label": "Volunteering and activities", "repeat": True, "min": 0, "fields": [
        _f("role", "Role", required=True), _f("organization", "Organization", required=True),
        _f("start", "Start (YYYY-MM)", "month"), _f("end", "End (YYYY-MM)", "month"), _f("current", "Still active", "bool"),
        _f("bullets", "What you did", "list")]},
    "courses": {"label": "Courses and training", "repeat": True, "min": 0, "fields": [
        _f("name", "Course", required=True), _f("provider", "Provider"), _f("date", "Date (YYYY-MM)", "month"),
        _f("link", "Course / certificate link", "url")]},
    "publications": {"label": "Publications", "repeat": True, "min": 0, "fields": [
        _f("title", "Title", required=True), _f("venue", "Journal / conference"), _f("date", "Date (YYYY-MM)", "month"),
        _f("link", "Link", "url")]},
    "custom_sections": {"label": "Add your own section", "repeat": True, "min": 0, "fields": [
        _f("title", "Section title (max 40 characters, letters and numbers only)", required=True),
        _f("entries", "Entries", "repeat", True, fields=[
            _f("heading", "Heading"), _f("subheading", "Sub-heading"), _f("date", "Date (YYYY-MM or text like '2025')"),
            _f("link", "Link", "url"), _f("bullets", "Bullets", "list")])]},
    "options": {"label": "Options", "repeat": False, "fields": [
        _f("template", "Design", "select", options=TEMPLATE_NAMES),
        _f("layout", "Section order", "select", options=LAYOUTS,
           help="graduate: education and projects first; experienced: experience first"),
        _f("include_photo", "Include my photo (an ATS-safe copy without it is also created)", "bool"),
        _f("show_link_urls", "Also print the full web address after each link", "bool",
           help="Some ATS ignore the address behind a link. Turn this on if you want the address in the text too."),
        _f("section_order", "Custom section order (advanced)", "list")]},
}

SECTION_TITLES = {"summary": "Summary", "education": "Education", "experience": "Experience", "projects": "Projects",
                  "skills": "Skills", "certifications": "Certifications", "languages": "Languages", "awards": "Awards",
                  "volunteering": "Volunteering", "courses": "Courses", "publications": "Publications"}
DEFAULT_ORDER = {
    "graduate": ["summary", "education", "skills", "projects", "experience", "certifications", "courses", "awards",
                 "volunteering", "publications", "languages"],
    "experienced": ["summary", "experience", "skills", "projects", "education", "certifications", "courses", "awards",
                    "volunteering", "publications", "languages"]}
LIST_SECTIONS = [k for k in SECTION_TITLES if k not in ("summary", "skills")]

# visual templates: every one is single column, real text, standard headings (ATS-safe); they differ only in look
TEMPLATES = {
    "classic": {"label": "Classic: black and white, rules under headings", "fonts": "helv", "accent": (0, 0, 0), "header": "left",
                "name_size": 19, "head_color": (0, 0, 0), "rule_color": (0, 0, 0), "rule_w": 0.6, "title_color": (0, 0, 0),
                "sub_style": "plain", "sub_color": (60, 60, 60), "date_color": (60, 60, 60), "date_style": "plain",
                "link_color": (20, 70, 150), "top": 1.6},
    "modern": {"label": "Modern: navy header band, navy headings", "fonts": "helv", "accent": (24, 58, 99), "header": "band",
               "name_size": 21, "head_color": (24, 58, 99), "rule_color": (24, 58, 99), "rule_w": 1.3, "title_color": (0, 0, 0),
               "sub_style": "italic", "sub_color": (70, 70, 70), "date_color": (90, 90, 90), "date_style": "plain",
               "link_color": (24, 90, 180), "top": 1.1},
    "europass": {"label": "Europass style: blue titles, grey rules, dates in brackets", "fonts": "helv", "accent": (0, 93, 170),
                 "header": "left", "name_size": 20, "head_color": (0, 93, 170), "rule_color": (170, 170, 170), "rule_w": 0.8,
                 "title_color": (0, 93, 170), "sub_style": "bolditalic", "sub_color": (70, 70, 70), "date_color": (120, 120, 120),
                 "date_style": "bracket", "link_color": (0, 93, 170), "top": 1.5},
    "elegant": {"label": "Elegant: serif font, centred header, wine accent", "fonts": "times", "accent": (110, 30, 50),
                "header": "center", "name_size": 22, "head_color": (110, 30, 50), "rule_color": (110, 30, 50), "rule_w": 0.5,
                "title_color": (0, 0, 0), "sub_style": "italic", "sub_color": (60, 60, 60), "date_color": (60, 60, 60),
                "date_style": "plain", "link_color": (110, 30, 50), "top": 1.6},
}
FONTS = {"helv": ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique", "Arial"),
         "times": ("Times-Roman", "Times-Bold", "Times-Italic", "Times-BoldItalic", "Times New Roman")}


class CVValidationError(Exception):
    def __init__(self, problems):
        self.problems = problems
        super().__init__("; ".join(f"{p['path']}: {p['message']}" for p in problems if p["level"] == "error"))


# ============================================================================== dates, links and text helpers
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DASH = "–"          # en dash: also in the cp1252 / PDF base fonts


def parse_date(s):
    """-> None | 'present' | (year, month or None). Raises ValueError for anything else."""
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    if s.lower() in ("present", "current", "now", "ongoing"):
        return "present"
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", s) or re.fullmatch(r"(\d{4})/(\d{1,2})", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.fullmatch(r"(\d{1,2})/(\d{4})", s)
        if m:
            mo, y = int(m.group(1)), int(m.group(2))
        else:
            m = re.fullmatch(r"([A-Za-z]{3,9})\.? (\d{4})", s)
            if m and m.group(1)[:3].title() in _MON:
                mo, y = _MON.index(m.group(1)[:3].title()) + 1, int(m.group(2))
            else:
                m = re.fullmatch(r"(\d{4})", s)
                if not m:
                    raise ValueError(f"'{s}' is not a date; use YYYY-MM (for example 2025-06)")
                return (int(m.group(1)), None)
    if not 1 <= mo <= 12 or not 1950 <= y <= 2100:
        raise ValueError(f"'{s}' is not a valid month")
    return (y, mo)


def fmt_date(d):
    d = parse_date(d)
    if d is None:
        return ""
    if d == "present":
        return "Present"
    y, mo = d
    return f"{_MON[mo - 1]} {y}" if mo else str(y)


def fmt_dob(s):
    """'1998-08-22' -> '22 Aug 1998'. Raises ValueError."""
    import datetime
    try:
        d = datetime.date.fromisoformat(s.strip())
    except ValueError:
        raise ValueError("Use the format YYYY-MM-DD, for example 1998-08-22")
    if not 1940 <= d.year <= datetime.date.today().year - 14:
        raise ValueError("This birth year does not look right")
    return f"{d.day} {_MON[d.month - 1]} {d.year}"


def _key(d):
    return (9999, 12) if d == "present" else (d[0], d[1] or 1)


def date_range(start, end, current=False, expected=False):
    s = fmt_date(start)
    e = "Present" if current else fmt_date(end)
    if e and expected and not current:
        e = f"Expected {e}"
    return f"{s} {DASH} {e}" if s and e else (e or s)


def _url(u):
    return re.sub(r"^https?://(www\.)?", "", (u or "").strip()).rstrip("/")


def _href(u):
    u = (u or "").strip()
    if not u:
        return ""
    return u if re.match(r"^(https?://|mailto:)", u, re.I) else "https://" + u


# Links travel inside ordinary strings as {{visible text||address}}; each renderer turns them into real hyperlinks.
LINK_RE = re.compile(r"\{\{(.*?)\|\|(.*?)\}\}")


def link(text, url, show_url=False):
    href = _href(url)
    if not href or not text:
        return text or ""
    out = "{{%s||%s}}" % (text, href)
    return out + f" ({_url(href)})" if show_url and not href.startswith("mailto:") else out


def plain(t):
    return LINK_RE.sub(lambda m: m.group(1), t or "")


def segments(t):
    """'a {{b||u}} c' -> [('a ', None), ('b', 'u'), (' c', None)]"""
    out, pos = [], 0
    for m in LINK_RE.finditer(t or ""):
        if m.start() > pos:
            out.append((t[pos:m.start()], None))
        out.append((m.group(1), m.group(2)))
        pos = m.end()
    if pos < len(t or ""):
        out.append((t[pos:], None))
    return out


def social_label(url, kind):
    """The user name a person would recognise: linkedin.com/in/omar-x -> omar-x, github.com/omarx -> omarx."""
    parts = [x for x in re.split(r"[/?#]", _url(url)) if x]
    if kind == "linkedin" and len(parts) > 2 and parts[1] in ("in", "pub", "company"):
        return parts[2]
    if kind == "github" and len(parts) > 1:
        return parts[1]
    return parts[0] if parts else _url(url)


def _s(v):
    if v is None:
        return ""
    t = re.sub(r"[ \t]+", " ", str(v)).strip()
    return t.replace("{{", "").replace("}}", "").replace("||", "|")      # keep the link markup unambiguous


def _clean_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        v = re.split(r"[\n;]+", v)
    return [_s(x) for x in v if _s(x)]


def _only_cp1252(text):
    try:
        text.encode("cp1252")
        return True
    except UnicodeEncodeError:
        return False


# ============================================================================== normalise + validate
def normalize(cv):
    """Trim text, drop empty entries, fill defaults. Returns a new dict."""
    out = {"personal": {k: _s(v) for k, v in (cv.get("personal") or {}).items()},
           "headline": _s(cv.get("headline")), "summary": _s(cv.get("summary")),
           "mother_tongue": _s(cv.get("mother_tongue")), "options": dict(cv.get("options") or {})}
    o = out["options"]
    if o.get("template") in LAYOUTS:                      # older files used 'graduate'/'experienced' as the template
        o.setdefault("layout", o["template"]); o["template"] = "classic"
    o["template"] = o.get("template") or "classic"
    o["layout"] = o.get("layout") or "graduate"
    o["include_photo"] = bool(o.get("include_photo"))
    o["show_link_urls"] = bool(o.get("show_link_urls"))
    for sec in LIST_SECTIONS:
        items = []
        for e in cv.get(sec) or []:
            e2 = {}
            for k, v in e.items():
                e2[k] = _clean_list(v) if k in ("bullets", "details", "technologies") else (bool(v) if isinstance(v, bool) else _s(v))
            if any(v for k, v in e2.items() if k not in ("current", "expected")):
                items.append(e2)
        out[sec] = items
    groups = []
    for g in cv.get("skills") or []:
        items, seen = [], set()
        for x in _clean_list(g.get("items")):
            if x.lower() not in seen:
                seen.add(x.lower()); items.append(x)
        if items:
            groups.append({"group": _s(g.get("group")) or "Skills", "items": items})
    out["skills"] = groups
    custom = []
    for c in cv.get("custom_sections") or []:
        ents = []
        for e in c.get("entries") or []:
            e2 = {"heading": _s(e.get("heading")), "subheading": _s(e.get("subheading")), "date": _s(e.get("date")),
                  "link": _s(e.get("link")), "bullets": _clean_list(e.get("bullets"))}
            if any(v for k, v in e2.items() if k != "link") or e2["link"]:
                ents.append(e2)
        if _s(c.get("title")) or ents:
            custom.append({"title": _s(c.get("title")), "entries": ents})
    out["custom_sections"] = custom
    return out


def validate_cv_data(cv):
    """List of {'level': 'error'|'warning', 'path', 'message'}. Errors block the build, warnings are advice."""
    cv = normalize(cv)
    P = []
    add = lambda lvl, path, msg: P.append({"level": lvl, "path": path, "message": msg})
    p = cv["personal"]
    for k, label in (("full_name", "full name"), ("email", "email"), ("phone", "phone"), ("city", "city"), ("country", "country")):
        if not p.get(k):
            add("error", f"personal.{k}", f"Please enter your {label}.")
    if p.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", p["email"]):
        add("error", "personal.email", "This does not look like an email address.")
    if p.get("phone") and len(re.sub(r"\D", "", p["phone"])) < 8:
        add("error", "personal.phone", "The phone number looks too short; include the country code.")
    for k in ("linkedin", "github", "portfolio"):
        if p.get(k) and ("." not in p[k] or " " in p[k]):
            add("error", f"personal.{k}", "This does not look like a web address.")
    if p.get("linkedin") and "linkedin.com" not in p["linkedin"].lower():
        add("warning", "personal.linkedin", "This is not a linkedin.com address.")
    if p.get("github") and "github.com" not in p["github"].lower():
        add("warning", "personal.github", "This is not a github.com address.")
    if p.get("date_of_birth"):
        try:
            fmt_dob(p["date_of_birth"])
        except ValueError as ex:
            add("error", "personal.date_of_birth", str(ex))
    if cv["summary"] and len(cv["summary"]) > 450:
        add("warning", "summary", "The summary is long; keep it to 2-3 sentences (about 450 characters).")
    if not cv["summary"]:
        add("warning", "summary", "A short summary helps recruiters and ATS keyword matching.")
    if not cv["headline"]:
        add("warning", "headline", "Add the job title you are applying for as a headline.")
    if cv["options"]["template"] not in TEMPLATES:
        add("error", "options.template", f"Unknown design; choose one of: {', '.join(TEMPLATES)}.")
    if cv["options"]["layout"] not in LAYOUTS:
        add("error", "options.layout", f"Unknown layout; choose one of: {', '.join(LAYOUTS)}.")

    def check_url(path, u):
        if u and ("." not in u or " " in u):
            add("error", path, "This does not look like a web address.")

    def dates(sec, i, e, need_start=False, need_end=True):
        got = {}
        for k in ("start", "end", "date"):
            if e.get(k):
                try:
                    got[k] = parse_date(e[k])
                except ValueError as ex:
                    add("error", f"{sec}[{i}].{k}", str(ex))
        if need_start and not e.get("start"):
            add("error", f"{sec}[{i}].start", "Please enter the start month.")
        if need_end and not e.get("end") and not e.get("current"):
            add("error", f"{sec}[{i}].end", "Please enter the end month, or tick that you are still there.")
        if got.get("start") and got.get("end") and got["end"] != "present" and got["start"] != "present" and _key(got["end"]) < _key(got["start"]):
            add("error", f"{sec}[{i}].end", "The end date is before the start date.")

    def bullets(sec, i, e, key="bullets", lo=1, hi=6):
        b = e.get(key) or []
        if len(b) < lo:
            add("warning", f"{sec}[{i}].{key}", f"Add at least {lo} bullet point(s) saying what you did.")
        if len(b) > hi:
            add("warning", f"{sec}[{i}].{key}", f"Keep it to {hi} bullets or fewer.")
        for j, t in enumerate(b):
            if len(t) > 220:
                add("warning", f"{sec}[{i}].{key}[{j}]", "This bullet is long; aim for one or two lines.")

    if not cv["education"]:
        add("error", "education", "Add at least one education entry.")
    for i, e in enumerate(cv["education"]):
        for k in ("institution", "degree"):
            if not e.get(k):
                add("error", f"education[{i}].{k}", "Required.")
        dates("education", i, e, need_end=True)
    for i, e in enumerate(cv["experience"]):
        for k in ("title", "company"):
            if not e.get(k):
                add("error", f"experience[{i}].{k}", "Required.")
        dates("experience", i, e, need_start=True)
        bullets("experience", i, e)
    for i, e in enumerate(cv["projects"]):
        if not e.get("name"):
            add("error", f"projects[{i}].name", "Required.")
        dates("projects", i, e, need_end=False)
        check_url(f"projects[{i}].link", e.get("link"))
        bullets("projects", i, e, hi=4)
    for i, e in enumerate(cv["volunteering"]):
        for k in ("role", "organization"):
            if not e.get(k):
                add("error", f"volunteering[{i}].{k}", "Required.")
        dates("volunteering", i, e, need_end=False)
    for sec, req in (("certifications", "name"), ("awards", "title"), ("courses", "name"), ("publications", "title")):
        for i, e in enumerate(cv[sec]):
            if not e.get(req):
                add("error", f"{sec}[{i}].{req}", "Required.")
            if e.get("date"):
                try:
                    parse_date(e["date"])
                except ValueError as ex:
                    add("error", f"{sec}[{i}].date", str(ex))
            check_url(f"{sec}[{i}].link", e.get("link"))
    for i, e in enumerate(cv["languages"]):
        path = f"languages[{i}]"
        if not e.get("language"):
            add("error", f"{path}.language", "Required.")
        got = []
        for k in ("overall", "listening", "reading", "speaking", "writing"):
            v = (e.get(k) or "").upper()
            if v and v not in CEFR:
                add("error", f"{path}.{k}", f"Use one of {', '.join(CEFR)}.")
            got.append(v)
        if any(got[1:]) and not got[0]:
            add("warning", f"{path}.overall", "Add the overall level for this language as well.")
        if any(e.get(k) for k in ("certificate_score", "certificate_date", "certificate_link")) and not e.get("certificate"):
            add("error", f"{path}.certificate", "Enter the certificate name (for example IELTS Academic).")
        if e.get("certificate_date"):
            try:
                parse_date(e["certificate_date"])
            except ValueError as ex:
                add("error", f"{path}.certificate_date", str(ex))
        check_url(f"{path}.certificate_link", e.get("certificate_link"))
    if not cv["experience"] and not cv["projects"]:
        add("warning", "projects", "Add at least one project (your graduation project counts) or an internship.")
    allskills = [x for g in cv["skills"] for x in g["items"]]
    if not allskills:
        add("error", "skills", "Add your skills; ATS software searches this section first.")
    if len(allskills) > 40:
        add("warning", "skills", "More than 40 skills looks like keyword stuffing; keep the ones you can discuss in an interview.")
    low = [x.lower() for x in allskills]
    if len(set(low)) != len(low):
        add("warning", "skills", "Some skills are listed twice.")
    for i, c in enumerate(cv["custom_sections"]):
        t = c["title"]
        if not t:
            add("error", f"custom_sections[{i}].title", "Give the section a title.")
        else:
            if len(t) > 40 or not re.fullmatch(r"[A-Za-z0-9 &/,'.-]+", t):
                add("warning", f"custom_sections[{i}].title", "Use a short plain title (letters, numbers, spaces) so ATS software recognises it.")
            if t.lower() in {v.lower() for v in SECTION_TITLES.values()}:
                add("error", f"custom_sections[{i}].title", f"'{t}' is already a standard section; fill that section instead.")
        if not c["entries"]:
            add("error", f"custom_sections[{i}].entries", "Add at least one entry to this section.")
        for j, e in enumerate(c["entries"]):
            check_url(f"custom_sections[{i}].entries[{j}].link", e.get("link"))

    def walk(x, path):                                    # characters the PDF fonts can print
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}" if path else k)
        elif isinstance(x, list):
            for i, v in enumerate(x):
                walk(v, f"{path}[{i}]")
        elif isinstance(x, str) and x and not _only_cp1252(x):
            add("error", path, "Only English (Latin) letters are supported for now. Please write this in English.")
    walk({k: v for k, v in cv.items() if k != "options"}, "")
    if cv["options"]["include_photo"]:
        pp = p.get("photo_path")
        if not pp or not os.path.exists(pp):
            add("error", "personal.photo_path", "You chose to include a photo but no photo file was found.")
        else:
            try:
                from PIL import Image
                Image.open(pp).verify()
            except Exception:
                add("error", "personal.photo_path", "The photo could not be read; upload a JPG or PNG.")
    order = cv["options"].get("section_order")
    if order:
        titles = {f"custom:{c['title']}" for c in cv["custom_sections"]}
        for o in order:
            if o not in SECTION_TITLES and o not in titles:
                add("warning", "options.section_order", f"Unknown section '{o}' ignored.")
    return P


# ============================================================================== layout: one neutral block model for all designs
def _order(cv):
    o = cv["options"]
    base = list(o.get("section_order") or DEFAULT_ORDER[o["layout"]])
    customs = [f"custom:{c['title']}" for c in cv["custom_sections"]]
    if not o.get("section_order"):
        i = base.index("languages") if "languages" in base else len(base)
        base[i:i] = customs
    else:
        base += [c for c in customs if c not in base]
    return base


def _entry(title="", right="", sub="", right2="", detail="", detail2="", bullets=None, date=True):
    return ("entry", {"title": title, "right": right, "right_is_date": date, "sub": sub, "right2": right2,
                      "detail": detail, "detail2": detail2, "bullets": bullets or []})


def _is_date(s):
    try:
        return parse_date(s) is not None
    except ValueError:
        return False


def build_blocks(cv):
    """Normalised cv -> list of (kind, payload). Kinds: name, headline, contact(list), heading, para, kv, subheading, note, entry."""
    p, show = cv["personal"], cv["options"]["show_link_urls"]
    L = lambda text, url: link(text, url, show)
    B = [("name", p["full_name"])]
    if cv["headline"]:
        B.append(("headline", cv["headline"]))
    loc = ", ".join(x for x in (p.get("city"), p.get("country")) if x)
    line1 = [loc, link(p.get("email"), "mailto:" + p["email"]) if p.get("email") else "", p.get("phone")]
    line2 = []
    if p.get("linkedin"):
        line2.append("LinkedIn: " + L(social_label(p["linkedin"], "linkedin"), p["linkedin"]))
    if p.get("github"):
        line2.append("GitHub: " + L(social_label(p["github"], "github"), p["github"]))
    if p.get("portfolio"):
        line2.append("Portfolio: " + L(social_label(p["portfolio"], "web"), p["portfolio"]))
    line3 = []
    if p.get("nationality"):
        line3.append(f"Nationality: {p['nationality']}")
    if p.get("date_of_birth"):
        line3.append(f"Date of birth: {fmt_dob(p['date_of_birth'])}")
    B.append(("contact", [" | ".join(x for x in l if x) for l in (line1, line2, line3) if any(l)]))

    for sec in _order(cv):
        if sec == "summary" and cv["summary"]:
            B += [("heading", "Summary"), ("para", cv["summary"])]
        elif sec == "education" and cv["education"]:
            B.append(("heading", "Education"))
            for e in cv["education"]:
                deg = e["degree"] + (f" in {e['field']}" if e.get("field") else "")
                B.append(_entry(deg, date_range(e.get("start"), e.get("end"), False, e.get("expected", False)), e["institution"],
                                e.get("location", ""), f"GPA: {e['gpa']}" if e.get("gpa") else "", bullets=e.get("details")))
        elif sec == "experience" and cv["experience"]:
            B.append(("heading", "Experience"))
            for e in cv["experience"]:
                B.append(_entry(e["title"], date_range(e.get("start"), e.get("end"), e.get("current", False)), e["company"],
                                e.get("location", ""), e.get("type", ""), bullets=e.get("bullets")))
        elif sec == "projects" and cv["projects"]:
            B.append(("heading", "Projects"))
            for e in cv["projects"]:
                title = L(e["name"], e.get("link")) + (f" {DASH} {e['role']}" if e.get("role") else "")
                tech = "Technologies: " + ", ".join(e["technologies"]) if e.get("technologies") else ""
                B.append(_entry(title, date_range(e.get("start"), e.get("end")), tech, bullets=e.get("bullets")))
        elif sec == "skills" and cv["skills"]:
            B.append(("heading", "Skills"))
            for g in cv["skills"]:
                B.append(("kv", (g["group"], ", ".join(g["items"]))))
        elif sec == "certifications" and cv["certifications"]:
            B.append(("heading", "Certifications"))
            for e in cv["certifications"]:
                sub = " | ".join(x for x in (e.get("issuer", ""), f"Credential ID: {e['credential']}" if e.get("credential") else "") if x)
                B.append(_entry(L(e["name"], e.get("link")), fmt_date(e.get("date")), sub))
        elif sec == "languages" and (cv["languages"] or cv["mother_tongue"]):
            B.append(("heading", "Languages"))
            if cv["mother_tongue"]:
                B.append(("kv", ("Mother tongue", cv["mother_tongue"])))
            if cv["languages"]:
                B.append(("subheading", "Foreign languages"))
            for e in cv["languages"]:
                skills = [f"{lab}: {e[k].upper()}" for k, lab in (("listening", "Listening"), ("reading", "Reading"),
                                                                    ("speaking", "Speaking"), ("writing", "Writing")) if e.get(k)]
                overall = f"Overall: {e['overall'].upper()}" if e.get("overall") else (e.get("level", ""))
                cert = ""
                if e.get("certificate"):
                    bits = [e["certificate"] if not e.get("certificate_link") else L(e["certificate"], e["certificate_link"])]
                    if e.get("certificate_score"):
                        bits.append(f"Score: {e['certificate_score']}")
                    if e.get("certificate_date"):
                        bits.append(fmt_date(e["certificate_date"]))
                    cert = "Certificate: " + " | ".join(bits)
                B.append(_entry(e["language"], overall, detail=" | ".join(skills), detail2=cert, date=False))
            if any(e.get(k) for e in cv["languages"] for k in ("overall", "listening", "reading", "speaking", "writing")):
                B.append(("note", "CEFR levels: A1-A2 basic user, B1-B2 independent user, C1-C2 proficient user"))
        elif sec == "awards" and cv["awards"]:
            B.append(("heading", "Awards"))
            for e in cv["awards"]:
                B.append(_entry(e["title"], fmt_date(e.get("date")), e.get("issuer", ""), bullets=e.get("details")))
        elif sec == "volunteering" and cv["volunteering"]:
            B.append(("heading", "Volunteering"))
            for e in cv["volunteering"]:
                B.append(_entry(e["role"], date_range(e.get("start"), e.get("end"), e.get("current", False)), e["organization"],
                                bullets=e.get("bullets")))
        elif sec == "courses" and cv["courses"]:
            B.append(("heading", "Courses"))
            for e in cv["courses"]:
                B.append(_entry(L(e["name"], e.get("link")), fmt_date(e.get("date")), e.get("provider", "")))
        elif sec == "publications" and cv["publications"]:
            B.append(("heading", "Publications"))
            for e in cv["publications"]:
                B.append(_entry(L(e["title"], e.get("link")), fmt_date(e.get("date")), e.get("venue", "")))
        elif sec.startswith("custom:"):
            c = next((c for c in cv["custom_sections"] if f"custom:{c['title']}" == sec), None)
            if c and c["entries"]:
                B.append(("heading", c["title"]))
                for e in c["entries"]:
                    d = fmt_date(e["date"]) if e.get("date") and _is_date(e["date"]) else e.get("date", "")
                    B.append(_entry(L(e["heading"], e.get("link")) if e.get("heading") else "", d, e.get("subheading", ""),
                                    bullets=e.get("bullets")))
    return B


def block_texts(block):
    """Every visible text a block must contribute to the file (plain, for the checker)."""
    k, v = block
    if k in ("name", "headline", "para", "subheading", "note"):
        return [plain(v)]
    if k == "heading":
        return [v]
    if k == "contact":
        return [plain(x) for x in v]
    if k == "kv":
        return [f"{v[0]}: {plain(v[1])}"]
    if k == "entry":
        return [plain(v[f]) for f in ("title", "right", "sub", "right2", "detail", "detail2") if v.get(f)] + [plain(b) for b in v["bullets"]]
    return []


def block_links(blocks):
    seen = []
    for b in blocks:
        k, v = b
        strings = (v if k == "contact" else [v] if isinstance(v, str) else list(v) if k == "kv" else
                   [v[f] for f in ("title", "sub", "detail", "detail2") if v.get(f)] + v["bullets"] if k == "entry" else [])
        for t in strings:
            for _, u in segments(t):
                if u and u not in seen:
                    seen.append(u)
    return seen


def prepare_photo(path, size=360):
    """Square-crop, fix rotation, shrink: returns JPEG bytes (small file, consistent look)."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    w, h = im.size
    s = min(w, h)
    top = (h - s) // 3 if h > w else 0                    # portrait photos: keep the face, trim the bottom more
    im = im.crop(((w - s) // 2, top, (w - s) // 2 + s, top + s)).resize((size, size))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


# ============================================================================== PDF renderer
def render_pdf(blocks, path, meta, template="classic", photo=None):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.platypus import CondPageBreak, HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    T = TEMPLATES[template]
    F, FB, FI, FBI, _ = FONTS[T["fonts"]]
    rgb = lambda c: colors.Color(c[0] / 255, c[1] / 255, c[2] / 255)
    hexc = lambda c: "#%02x%02x%02x" % tuple(c)
    band = T["header"] == "band"
    M, PH = 1.8 * cm, (2.6 if band else 2.9) * cm
    W = A4[0] - 2 * M - 12                                  # frame padding is 6pt each side
    ind = (PH + 0.5 * cm) if photo else 0
    sub_font = {"plain": F, "italic": FI, "bolditalic": FBI}[T["sub_style"]]
    hdr_color = colors.white if band else colors.black
    al = TA_CENTER if T["header"] == "center" else 0
    li = ind if (photo and T["header"] == "center") else 0         # keep the centred header centred beside the photo

    def PS(name, **kw):
        return ParagraphStyle(name, **kw)

    st = {
        "name": PS("n", fontName=FB, fontSize=T["name_size"], leading=T["name_size"] + 3, rightIndent=ind, leftIndent=li, alignment=al,
                   textColor=colors.white if band else rgb(T["accent"]) if template == "europass" else colors.black),
        "headline": PS("h", fontName=F, fontSize=12, leading=15, rightIndent=ind, leftIndent=li, alignment=al,
                       textColor=colors.white if band else rgb(T["accent"]) if template == "elegant" else colors.Color(.25, .25, .25)),
        "contact": PS("c", fontName=F, fontSize=9.3, leading=12.2, rightIndent=ind, leftIndent=li, alignment=al, spaceBefore=1,
                      textColor=hdr_color),
        "heading": PS("H", fontName=FB, fontSize=11, leading=13, spaceBefore=9, spaceAfter=0, textColor=rgb(T["head_color"])),
        "para": PS("p", fontName=F, fontSize=10, leading=13.2),
        "title": PS("t", fontName=FB, fontSize=10.4, leading=13, textColor=rgb(T["title_color"])),
        "sub": PS("s", fontName=sub_font, fontSize=9.8, leading=12.2, textColor=rgb(T["sub_color"])),
        "date": PS("d", fontName=FI if template == "elegant" else F, fontSize=9.4, leading=13, alignment=TA_RIGHT, textColor=rgb(T["date_color"])),
        "loc": PS("l", fontName=F, fontSize=9.4, leading=12.2, alignment=TA_RIGHT, textColor=rgb(T["date_color"])),
        "detail": PS("x", fontName=F, fontSize=9.6, leading=12.2, textColor=colors.Color(.2, .2, .2)),
        "bul": PS("b", fontName=F, fontSize=10, leading=12.8, leftIndent=13, bulletIndent=3, spaceBefore=0.5),
        "kv": PS("k", fontName=F, fontSize=10, leading=13.2, spaceBefore=1),
        "subh": PS("sh", fontName=FB, fontSize=10, leading=12.5, spaceBefore=4, textColor=rgb(T["head_color"])),
        "note": PS("no", fontName=FI, fontSize=8.5, leading=10.5, spaceBefore=3, textColor=colors.Color(.4, .4, .4)),
    }

    def rich(t, lc=None):
        lc = hexc(lc or T["link_color"])
        out = []
        for txt, url in segments(t):
            if url:
                out.append(f'<a href="{escape(url, {chr(34): "&quot;"})}" color="{lc}"><u>{escape(txt)}</u></a>')
            else:
                out.append(escape(txt))
        return "".join(out)

    dfmt = lambda t, is_date: f"[ {t} ]" if (is_date and T["date_style"] == "bracket" and t) else t
    story, items = [], []
    hdr_items = []

    def flush():
        nonlocal items
        if items:
            story.append(CondPageBreak(3.2 * cm))          # never leave a heading alone at the bottom of a page
            story.extend(items)
        items = []

    def entry(v):
        out = []
        rights = [dfmt(plain(v["right"]), v["right_is_date"]), plain(v["right2"])]
        rw = min(max([stringWidth(r, st["date"].fontName, 9.4) for r in rights] + [0]) + 10, W * 0.42)
        rows = []
        if v["title"] or v["right"]:
            rows.append([Paragraph(rich(v["title"]), st["title"]), Paragraph(escape(rights[0]), st["date"])])
        if v["sub"] or v["right2"]:
            rows.append([Paragraph(rich(v["sub"]), st["sub"]), Paragraph(escape(rights[1]), st["loc"])])
        if rows:
            t = Table(rows, colWidths=[W - rw, rw], hAlign="LEFT")
            t.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                                   ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0.5),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
            out.append(Spacer(1, 4)); out.append(t)
        for key in ("detail", "detail2"):
            if v[key]:
                out.append(Paragraph(rich(v[key]), st["detail"]))
        for b in v["bullets"]:
            out.append(Paragraph(rich(b), st["bul"], bulletText="•"))
        for fl in out[:-1][:3]:
            fl.keepWithNext = True                          # title lines stay with the first bullet
        return out

    for kind, v in blocks:
        if kind in ("name", "headline"):
            hdr_items.append(Paragraph(rich(v, (255, 255, 255) if band else None), st[kind]))
        elif kind == "contact":
            for line in v:
                hdr_items.append(Paragraph(rich(line, (255, 255, 255) if band else None), st["contact"]))
        elif kind == "heading":
            flush()
            items = [Paragraph(escape(v.upper()), st["heading"]),
                     HRFlowable(width="100%", thickness=T["rule_w"], color=rgb(T["rule_color"]), spaceBefore=1, spaceAfter=2)]
        elif kind == "para":
            items.append(Paragraph(rich(v), st["para"]))
        elif kind == "kv":
            items.append(Paragraph(f"<font name='{FB}'>{escape(v[0])}:</font> {rich(v[1])}", st["kv"]))
        elif kind == "subheading":
            items.append(Paragraph(escape(v), st["subh"]))
        elif kind == "note":
            items.append(Paragraph(escape(v), st["note"]))
        elif kind == "entry":
            items.extend(entry(v))
    flush()

    top = T["top"] * cm
    band_h = 0
    if band:
        w = W - ind
        hh = sum(p.wrap(w, 10000)[1] + p.getSpaceBefore() for p in hdr_items)
        band_h = max(top + hh + 0.55 * cm, (0.6 * cm + PH + 0.6 * cm) if photo else 0)
        story = hdr_items + [Spacer(1, band_h - top - hh + 0.2 * cm)] + story
    else:
        story = hdr_items + [Spacer(1, 2)] + story

    def first_page(canvas, doc):
        if band:
            canvas.saveState(); canvas.setFillColor(rgb(T["accent"]))
            canvas.rect(0, A4[1] - band_h, A4[0], band_h, stroke=0, fill=1); canvas.restoreState()
        if photo:
            y = A4[1] - (band_h - PH) / 2 - PH if band else A4[1] - 1.5 * cm - PH
            canvas.drawImage(ImageReader(io.BytesIO(photo)), A4[0] - M - PH, y, PH, PH)

    doc = SimpleDocTemplate(path, pagesize=A4, leftMargin=M, rightMargin=M, topMargin=top, bottomMargin=1.5 * cm,
                            title=meta["title"], author=meta["author"], subject="Curriculum Vitae")
    doc.build(story, onFirstPage=first_page)
    return path


# ============================================================================== DOCX renderer
def render_docx(blocks, path, meta, template="classic", photo=None):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    T = TEMPLATES[template]
    fam = FONTS[T["fonts"]][4]
    band = T["header"] == "band"
    hexs = lambda c: "%02X%02X%02X" % tuple(c)
    d = Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Cm(1.8)
        s.top_margin, s.bottom_margin = Cm(T["top"] if not band else 1.0), Cm(1.5)
        s.page_width, s.page_height = Cm(21.0), Cm(29.7)
    TEXT_W = Cm(17.4)

    def font(style, size, bold=None, color=(0, 0, 0)):
        style.font.name = fam
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(*color)
        if bold is not None:
            style.font.bold = bold
        rpr = style.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = OxmlElement("w:rFonts"); rpr.append(rf)
        for a in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            rf.set(qn(a), fam)

    font(d.styles["Normal"], 10)
    d.styles["Normal"].paragraph_format.space_after = Pt(0)
    d.styles["Normal"].paragraph_format.line_spacing = 1.1
    font(d.styles["Heading 1"], 11, True, T["head_color"])
    hp = d.styles["Heading 1"].paragraph_format
    hp.space_before, hp.space_after, hp.keep_with_next = Pt(9), Pt(3), True
    font(d.styles["List Bullet"], 10)
    d.styles["List Bullet"].paragraph_format.space_after = Pt(0)

    def shade(par, fill):
        pPr = par._p.get_or_add_pPr()
        sh = OxmlElement("w:shd")
        sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), fill)
        pPr.append(sh)

    def border(par, color, sz):
        pPr = par._p.get_or_add_pPr()
        b = OxmlElement("w:pBdr")
        bt = OxmlElement("w:bottom")
        for k, val in (("w:val", "single"), ("w:sz", str(sz)), ("w:space", "1"), ("w:color", hexs(color))):
            bt.set(qn(k), val)
        b.append(bt); pPr.append(b)

    def put(par, text, size=None, bold=False, italic=False, color=None, link_color=None):
        """Add text with real hyperlinks for every {{text||url}} part."""
        for txt, url in segments(text):
            r = OxmlElement("w:r")
            rpr = OxmlElement("w:rPr")
            rf = OxmlElement("w:rFonts")
            for a in ("w:ascii", "w:hAnsi", "w:cs"):
                rf.set(qn(a), fam)
            rpr.append(rf)
            if bold:
                rpr.append(OxmlElement("w:b"))
            if italic:
                rpr.append(OxmlElement("w:i"))
            c = OxmlElement("w:color"); c.set(qn("w:val"), hexs((link_color or T["link_color"]) if url else (color or (0, 0, 0)))); rpr.append(c)
            if size:
                sz = OxmlElement("w:sz"); sz.set(qn("w:val"), str(int(size * 2))); rpr.append(sz)
            if url:
                u = OxmlElement("w:u"); u.set(qn("w:val"), "single"); rpr.append(u)
            r.append(rpr)
            t = OxmlElement("w:t"); t.text = txt; t.set(qn("xml:space"), "preserve"); r.append(t)
            if url:
                h = OxmlElement("w:hyperlink")
                h.set(qn("r:id"), par.part.relate_to(url, RT.HYPERLINK, is_external=True))
                h.append(r); par._p.append(h)
            else:
                par._p.append(r)

    def tabbed(par):
        par.paragraph_format.tab_stops.add_tab_stop(TEXT_W, WD_TAB_ALIGNMENT.RIGHT)

    white = (255, 255, 255)
    if photo:
        pp = d.add_paragraph()
        pp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        pp.add_run().add_picture(io.BytesIO(photo), width=Cm(2.6))
        if band:
            shade(pp, hexs(T["accent"]))
    align = WD_ALIGN_PARAGRAPH.CENTER if T["header"] == "center" else WD_ALIGN_PARAGRAPH.LEFT

    def head_par(text, size, bold=False, color=(0, 0, 0), lc=None, before=0, after=0):
        par = d.add_paragraph(); par.alignment = align
        par.paragraph_format.space_before, par.paragraph_format.space_after = Pt(before), Pt(after)
        put(par, text, size, bold, color=white if band else color, link_color=white if band else lc)
        if band:
            shade(par, hexs(T["accent"]))
        return par

    for kind, v in blocks:
        if kind == "name":
            head_par(v, T["name_size"], True, T["accent"] if template == "europass" else (0, 0, 0), before=4 if band else 0)
        elif kind == "headline":
            head_par(v, 12, False, T["accent"] if template == "elegant" else (60, 60, 60))
        elif kind == "contact":
            for i, line in enumerate(v):
                par = head_par(line, 9.3, False, (0, 0, 0), after=6 if band and i == len(v) - 1 else 0)
        elif kind == "heading":
            par = d.add_paragraph(v.upper(), style="Heading 1")
            border(par, T["rule_color"], max(4, int(T["rule_w"] * 8)))
        elif kind == "para":
            par = d.add_paragraph(); put(par, v)
        elif kind == "kv":
            par = d.add_paragraph(); par.paragraph_format.space_before = Pt(1)
            put(par, v[0] + ":", bold=True); put(par, " " + v[1])
        elif kind == "subheading":
            par = d.add_paragraph(); par.paragraph_format.space_before = Pt(4); par.paragraph_format.keep_with_next = True
            put(par, v, bold=True, color=T["head_color"])
        elif kind == "note":
            par = d.add_paragraph(); par.paragraph_format.space_before = Pt(3)
            put(par, v, 8.5, italic=True, color=(100, 100, 100))
        elif kind == "entry":
            right = f"[ {plain(v['right'])} ]" if (v["right_is_date"] and T["date_style"] == "bracket" and v["right"]) else plain(v["right"])
            if v["title"] or right:
                par = d.add_paragraph(); par.paragraph_format.space_before = Pt(4); par.paragraph_format.keep_with_next = True
                put(par, v["title"], 10.4, True, color=T["title_color"])
                if right:
                    tabbed(par); put(par, "\t" + right, 9.4, italic=template == "elegant", color=T["date_color"])
            if v["sub"] or v["right2"]:
                par = d.add_paragraph()
                par.paragraph_format.keep_with_next = bool(v["detail"] or v["detail2"] or v["bullets"])
                put(par, v["sub"], 9.8, italic=T["sub_style"] != "plain", bold=T["sub_style"] == "bolditalic", color=T["sub_color"])
                if v["right2"]:
                    tabbed(par); put(par, "\t" + plain(v["right2"]), 9.4, color=T["date_color"])
            for key in ("detail", "detail2"):
                if v[key]:
                    par = d.add_paragraph(); put(par, v[key], 9.6, color=(50, 50, 50))
            for b in v["bullets"]:
                par = d.add_paragraph(style="List Bullet"); put(par, b)
    cp = d.core_properties
    cp.title, cp.author, cp.subject = meta["title"], meta["author"], "Curriculum Vitae"
    d.save(path)
    return path


# ============================================================================== ATS checker
STD_HEADINGS = ["summary", "education", "experience", "projects", "skills", "certifications", "languages", "awards",
                "volunteering", "courses", "publications"]
_nospace = lambda t: re.sub(r"\s+", "", t or "").lower()


def _read_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(path)
        return "\n".join((pg.extract_text() or "") for pg in r.pages), r
    from docx import Document
    d = Document(path)
    return "\n".join(p.text for p in d.paragraphs), d


def ats_check(path, cv=None, job_skills=None, photo_expected=False):
    """Read the generated file back like an ATS would and report. cv: the (normalised) data the file was built from."""
    text, obj = _read_text(path)
    ext = os.path.splitext(path)[1].lower()
    checks = []
    add = lambda name, status, detail="": checks.append({"check": name, "status": status, "detail": detail})
    flat = _nospace(text)
    blocks = build_blocks(normalize(cv)) if cv else None

    # 1 structure that parsers cannot read
    if ext == ".pdf":
        if len(text.strip()) < 200:
            add("text_extractable", "fail", "Almost no text could be read: the file may be an image or scan.")
        else:
            add("text_extractable", "pass")
        n_img = sum(len(pg.images) for pg in obj.pages)
        if n_img and not photo_expected:
            add("no_images", "fail", f"{n_img} image(s) found; ATS software cannot read text inside images.")
        elif n_img:
            add("no_images", "warn", "A photo is included. Some ATS ignore or mis-handle images and some employers prefer none; use the no-photo copy when unsure.")
        else:
            add("no_images", "pass")
        n_pages = len(obj.pages)
        fonts = set()
        bad_font = False
        for pg in obj.pages:
            res = pg.get("/Resources")
            fo = (res.get_object().get("/Font") if res else None)
            for f in (fo.get_object().values() if fo else []):
                f = f.get_object()
                fonts.add(str(f.get("/BaseFont", "")).lstrip("/"))
                if str(f.get("/Subtype")) == "/Type3":
                    bad_font = True
        add("fonts", "warn" if bad_font else "pass", "Type 3 (drawn) fonts can break text extraction." if bad_font else ", ".join(sorted(fonts)))
    else:
        xml = obj.element.xml
        add("no_tables", "fail" if obj.tables else "pass", "Tables are read in the wrong order by many ATS." if obj.tables else "")
        add("no_text_boxes", "fail" if "txbxContent" in xml else "pass", "Text boxes are skipped by many ATS." if "txbxContent" in xml else "")
        cols = [int(x) for x in re.findall(r'<w:cols[^>]*w:num="(\d+)"', xml)]
        add("single_column", "fail" if any(c > 1 for c in cols) else "pass")
        hf = any(p.text.strip() for s in obj.sections for p in list(s.header.paragraphs) + list(s.footer.paragraphs))
        add("no_header_footer_text", "fail" if hf else "pass", "Text in headers/footers is ignored by some ATS." if hf else "")
        n_shapes = len(obj.inline_shapes)
        if n_shapes and not photo_expected:
            add("no_images", "fail", "Images found.")
        elif n_shapes:
            add("no_images", "warn", "A photo is included. Some ATS ignore or mis-handle images; use the no-photo copy when unsure.")
        else:
            add("no_images", "pass")
        n_pages = None
        names = {r.font.name for p in obj.paragraphs for r in p.runs if r.font.name} | {"Arial"}
        add("fonts", "pass" if names <= {"Arial", "Calibri", "Times New Roman"} else "warn", ", ".join(sorted(names)))
    if re.search(r"[-�]", text):
        add("no_icon_glyphs", "fail", "Icon-font symbols or broken characters found.")
    else:
        add("no_icon_glyphs", "pass")

    # 2 content
    first = _nospace(text[:900])
    if cv:
        p = normalize(cv)["personal"]
        em_ok = p["email"].lower() in first
        ph_ok = re.sub(r"\D", "", p["phone"]) in re.sub(r"\D", "", text[:900])
        add("contact_in_body", "pass" if em_ok and ph_ok else "fail",
            "" if em_ok and ph_ok else "Email or phone was not found at the top of the document text.")
    else:
        em = re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+", text[:900])
        add("contact_in_body", "pass" if em else "fail", "" if em else "No email found at the top.")
    if blocks:
        heads = [v for k, v in blocks if k == "heading"]
        miss = [h for h in heads if _nospace(h) not in flat]
        add("section_headings", "fail" if miss else "pass", f"Missing headings: {', '.join(miss)}" if miss else ", ".join(heads))
        markers = [(v if k != "entry" else plain(v["title"])) for k, v in blocks if k in ("name", "heading", "entry")]
        markers = [m for m in markers if m]
        pos, last, bad = 0, -1, None
        for m in markers:
            i = flat.find(_nospace(m), max(last, 0))
            if i < 0:
                i = flat.find(_nospace(m))
            if i < 0 or i < last:
                bad = m; break
            last = i
        add("reading_order", "fail" if bad else "pass",
            f"'{bad}' is not where it should be: the layout is probably multi-column or scrambled." if bad else "Sections and entries read top to bottom in order.")
        lost = [t for bl in blocks for t in block_texts(bl) if t and _nospace(t) not in flat]
        add("content_complete", "fail" if lost else "pass",
            f"{len(lost)} text item(s) did not come through, e.g. '{lost[0][:60]}'." if lost else "All text can be read back.")
    else:
        found = [h for h in STD_HEADINGS if h in text.lower()]
        add("section_headings", "pass" if len(found) >= 3 else "fail", ", ".join(found))

    # 3 style rules
    if re.search(r"\b\d{4}-\d{2}\b", text):
        add("date_format", "warn", "Raw dates like 2025-06 found; use 'Jun 2025'.")
    elif re.search(r"\b\d{1,2}/\d{4}\b", text) and re.search(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4}\b", text):
        add("date_format", "warn", "Two date styles are mixed.")
    else:
        add("date_format", "pass", "Dates use one format (Mon YYYY).")
    words = len(text.split())
    add("length", "warn" if words < 150 or words > 900 else "pass", f"{words} words")
    if n_pages is not None:
        add("pages", "fail" if n_pages > 2 else ("warn" if n_pages == 2 else "pass"),
            f"{n_pages} page(s)" + ("; graduates should aim for one page" if n_pages == 2 else ""))
    base = os.path.basename(path)
    add("file_name", "warn" if not re.fullmatch(r"[A-Za-z0-9_.-]+", base) else "pass", base)
    size = os.path.getsize(path)
    add("file_size", "warn" if size > 2_000_000 else "pass", f"{size / 1024:.0f} KB")

    if blocks:
        want = set(block_links(blocks))
        if want:
            if ext == ".pdf":
                got = set()
                for pg in obj.pages:
                    for an in pg.get("/Annots") or []:
                        a = an.get_object().get("/A")
                        if a is not None and a.get_object().get("/URI"):
                            got.add(str(a.get_object()["/URI"]))
            else:
                got = {r.target_ref for r in obj.part.rels.values() if r.reltype.endswith("/hyperlink")}
            lost_l = sorted(want - got)
            add("links_clickable", "fail" if lost_l else "pass",
                f"Not clickable: {', '.join(lost_l)}" if lost_l else f"{len(want)} clickable link(s). Some ATS ignore the address behind a link; "
                "the visible text is the name. Turn on show_link_urls to also print the addresses.")
    kw = None
    if job_skills:
        low = text.lower()
        matched = [s for s in job_skills if s.lower() in low]
        missing = [s for s in job_skills if s.lower() not in low]
        kw = {"matched": matched, "missing": missing, "coverage_pct": round(100 * len(matched) / len(job_skills))}
        add("job_keywords", "warn" if kw["coverage_pct"] < 50 else "pass",
            f"{kw['coverage_pct']}% of the job's skills appear" + (f"; missing: {', '.join(missing)} (add only what you can really do)" if missing else ""))

    status = "FAIL" if any(c["status"] == "fail" for c in checks) else ("PASS_WITH_WARNINGS" if any(c["status"] == "warn" for c in checks) else "PASS")
    return {"file": path, "status": status, "checks": checks, "keywords": kw, "pages": n_pages}


# ============================================================================== truthful keyword suggestions
def suggest_skills(job, min_level=50):
    """job = one item of student_results.json -> top_jobs. Returns the skills the student may truthfully list for this job.
    matched: required skills with level >= min_level (strongest first). gaps: required skills the CV must NOT claim yet."""
    sk = job.get("skills", [])
    matched = [s["skill"] for s in sorted(sk, key=lambda s: -s.get("level_pct", 0)) if s.get("level_pct", 0) >= min_level]
    gaps = [s["skill"] for s in sk if s.get("level_pct", 0) < min_level]
    return {"matched": matched, "gaps": gaps}


# ============================================================================== build everything
def _safe(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", s or "").strip("_")


def build_cv(cv, out_dir="cv_out", job_skills=None, formats=("pdf", "docx"), template=None):
    """Validate, render, check. template overrides options.template. Returns {'files', 'warnings', 'ats'}."""
    cv = dict(cv)
    if template:
        cv["options"] = {**(cv.get("options") or {}), "template": template}
    problems = validate_cv_data(cv)
    if any(p["level"] == "error" for p in problems):
        raise CVValidationError(problems)
    n = normalize(cv)
    tpl = n["options"]["template"]
    os.makedirs(out_dir, exist_ok=True)
    blocks = build_blocks(n)
    name = _safe(n["personal"]["full_name"]) or "CV"
    base = f"{name}_{_safe(n['headline'])}" if n["headline"] else f"{name}_CV"
    meta = {"title": f"{n['personal']['full_name']} - CV", "author": n["personal"]["full_name"]}
    variants = [("", None)]
    if n["options"]["include_photo"]:
        variants = [("_with_photo", prepare_photo(n["personal"]["photo_path"])), ("_ATS_no_photo", None)]
    files, ats = [], {}
    for suffix, ph in variants:
        for fmt in formats:
            path = os.path.join(out_dir, f"{base}_{tpl}{suffix}.{fmt}")
            (render_pdf if fmt == "pdf" else render_docx)(blocks, path, meta, tpl, ph)
            files.append(path)
            ats[path] = ats_check(path, n, job_skills, photo_expected=ph is not None)
    return {"files": files, "warnings": [p for p in problems if p["level"] == "warning"], "ats": ats}


# ============================================================================== sample + CLI
def sample_cv(photo_path=None):
    """A fictional student, for demos and tests."""
    return {
        "personal": {"full_name": "Omar Hassan", "email": "omar.hassan@example.com", "phone": "+20 100 123 4567",
                     "city": "Cairo", "country": "Egypt", "linkedin": "https://www.linkedin.com/in/omar-hassan-example",
                     "github": "https://github.com/omarhassan-example", "nationality": "Egyptian", "photo_path": photo_path or ""},
        "headline": "Junior Data Analyst",
        "summary": "Computer and information sciences graduate with a focus on machine learning and data analysis. "
                   "Built an AI interview simulator as a graduation project. Looking for a junior data analyst role.",
        "education": [{"institution": "Sadat Academy for Management Sciences", "degree": "BSc", "field": "Computers and Information",
                       "location": "Cairo, Egypt", "start": "2022-09", "end": "2026-06", "expected": True, "gpa": "3.3/4.0",
                       "details": ["Relevant courses: Database Systems, Statistics, Machine & Deep Learning, Data Mining"]}],
        "experience": [{"title": "Data Analyst Intern", "company": "Example Analytics Co.", "location": "Cairo, Egypt", "type": "Internship",
                        "start": "2025-07", "end": "2025-09", "current": False,
                        "bullets": ["Cleaned and joined sales tables in SQL, cutting weekly report preparation from 3 hours to 1 hour.",
                                    "Built 4 Power BI dashboards used by the sales team in weekly meetings."]}],
        "projects": [{"name": "HireReady: AI Job Interview Simulator", "role": "Team member", "start": "2025-10", "end": "2026-05",
                      "technologies": ["Python", "NLP", "Machine Learning"], "link": "github.com/omarhassan-example/hireready",
                      "bullets": ["Implemented the answer-scoring module using NLP models in Python.",
                                  "Tested the simulator with 20 students and used their feedback to improve the question set."]}],
        "skills": [{"group": "Programming", "items": ["Python", "SQL"]},
                   {"group": "Data and AI", "items": ["Pandas", "NumPy", "Machine Learning", "NLP", "Power BI", "Excel"]},
                   {"group": "Tools", "items": ["Git", "Linux"]}],
        "certifications": [{"name": "Microsoft Azure Fundamentals (AZ-900)", "issuer": "Microsoft", "date": "2025-12", "credential": "ABC123-EXAMPLE",
                            "link": "https://learn.microsoft.com/credentials/example"}],
        "mother_tongue": "Arabic",
        "languages": [{"language": "English", "overall": "C1", "listening": "C1", "reading": "C1", "speaking": "B2", "writing": "C1",
                       "certificate": "IELTS Academic", "certificate_score": "7.5", "certificate_date": "2025-03",
                       "certificate_link": "https://example.com/ielts-verify"},
                      {"language": "French", "overall": "A2", "listening": "A2", "reading": "A2", "speaking": "A1", "writing": "A2"}],
        "custom_sections": [{"title": "Hackathons", "entries": [{"heading": "Cairo AI Hackathon, 2nd place", "subheading": "Team of 4",
                                                                  "date": "2025-04", "bullets": ["Built a CV-screening prototype in 24 hours."]}]}],
        "options": {"template": "classic", "layout": "graduate", "include_photo": bool(photo_path)},
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="SADAT CV builder")
    ap.add_argument("cv_json", nargs="?", help="JSON file with the student's answers")
    ap.add_argument("--out", default="cv_out")
    ap.add_argument("--template", choices=list(TEMPLATES), help="design (default: from the file, else classic)")
    ap.add_argument("--job-skills", help="comma-separated skills of the target job")
    ap.add_argument("--spec", action="store_true", help="print the form spec as JSON")
    ap.add_argument("--sample", action="store_true", help="print a sample student as JSON")
    a, _ = ap.parse_known_args(argv)           # ignores the extra arguments Jupyter / Colab add
    if a.spec:
        print(json.dumps(FORM_SPEC, indent=1)); return
    if a.sample:
        print(json.dumps(sample_cv(), indent=1)); return
    if not a.cv_json:
        print("Usage: python cv_builder.py cv.json [--out folder] [--job-skills 'SQL,Python']   (or --sample / --spec)")
        return
    cv = json.load(open(a.cv_json, encoding="utf-8"))
    try:
        res = build_cv(cv, a.out, [s.strip() for s in a.job_skills.split(",")] if a.job_skills else None, template=a.template)
    except CVValidationError as e:
        print("Please fix these first:")
        for p in e.problems:
            print(f"  [{p['level']}] {p['path']}: {p['message']}")
        return
    for f in res["files"]:
        r = res["ats"][f]
        print(f"{r['status']:<19} {f}")
        for c in r["checks"]:
            if c["status"] != "pass":
                print(f"    {c['status'].upper()} {c['check']}: {c['detail']}")
    for w in res["warnings"]:
        print(f"  advice: {w['path']}: {w['message']}")


if __name__ == "__main__":
    main()
