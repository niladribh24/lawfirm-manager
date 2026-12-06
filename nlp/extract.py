"""Rule-based extractor for Indian legal documents: text in, JSON out.

    from nlp.extract import analyse
    result = analyse(text, today=date(2026, 11, 30))

Every rule is a regular expression or a keyword table in this file, so each output can be traced
back to the words that produced it (the point of choosing rules over a trained model; see
docs/decisions.md). spaCy's small English model (en_core_web_sm) is used for named-entity
recognition: it tells a person from an organisation and finds party names the role patterns miss.

This module never touches the database or data/nlp_gold.jsonl. `today` is passed in by the caller
(the jobs read it from the database's app_today(), which honours the pinned app.today setting).

Output keys (all always present; the database CHECKs the shapes):
    parties    [{name, kind: PERSON|ORG, role, role_label, source}]
               role = Petitioner|Respondent|Accused|Complainant|Witness (party_role) or None;
               role_label = the document's own word for it (Plaintiff, Lessor, Customer, ...)
    dates      [{date: yyyy-mm-dd, text, sentence}]           one entry per distinct date, first mention
    sections   [{text, kind: section|order|article}]          statutory provisions, e.g. Section 302 IPC
    citations  [{text, reporter, year, case_name}]            case law, e.g. (2009) 6 SCC 799
    clauses    [{number, heading, type}]                      numbered headings; type = one of CLAUSE_TYPES or None
    case_type  {label, confidence, scores, evidence}          label None when no keyword fired
    deadlines  [{date, trigger, sentence, within_days, urgent_at_upload, days_left, status, primary}]
               status / days_left are relative to `today`: past < 0 <= urgent <= 7 < upcoming <= 30 < later
    summary    one line for list views
"""
from __future__ import annotations

import re
import threading
from datetime import date, datetime

EXTRACTOR_VERSION = "rules-1.1"
SPACY_MODEL = "en_core_web_sm"

URGENT_DAYS = 7          # a deadline this close (to today, or to the document's own date) is urgent
UPCOMING_DAYS = 30       # ... and this close is upcoming

CLAUSE_TYPES = ("Payment Terms", "Termination", "Indemnity", "Arbitration", "Governing Law", "Confidentiality")
CASE_TYPES = ("Civil", "Criminal", "Property", "Family")


# --------------------------------------------------------------------------------------
# spaCy: loaded once per process. The API calls load_model() at startup (in its worker pool), so
# the first upload does not pay the ~2 s load; the lock stops two worker threads loading it twice.
# --------------------------------------------------------------------------------------
_model = None
_model_lock = threading.Lock()


def load_model():
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                import spacy
                # only the NER pipe (and the tok2vec it listens to) is needed
                _model = spacy.load(SPACY_MODEL,
                                    exclude=["parser", "lemmatizer", "attribute_ruler", "tagger", "senter"])
    return _model


_nlp = load_model


def model_version() -> str:
    """Stored in nlp_analysis.model_version, e.g. rules-1.0+en_core_web_sm-3.8.0."""
    meta = _nlp().meta
    return f"{EXTRACTOR_VERSION}+{meta['lang']}_{meta['name']}-{meta['version']}"


# --------------------------------------------------------------------------------------
# Sentences: the corpus has one paragraph per line, so split lines, then split a line at
# ". " + capital letter unless the dot ends a known abbreviation.
# --------------------------------------------------------------------------------------
_ABBREV = re.compile(r"(?:\b(?:No|Nos|Rs|Sri|Smt|Shri|Dr|Mr|Mrs|Ms|Hon'ble|Ltd|Pvt|Co|Inc|vs?|S|Sec|Art|"
                     r"i\.e|e\.g|viz|etc|Exs?|Cr\.P\.C|P\.S|M/s|[A-Z])\.)$")


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    spans = []
    for line in re.finditer(r"[^\n]+", text):
        start = line.start()
        for m in re.finditer(r"[.?!](?=\s+[A-Z(\"'])", line.group(0)):
            end = line.start() + m.end()
            if not _ABBREV.search(text[start:end]):
                spans.append((start, end))
                start = end
        spans.append((start, line.end()))
    return [(s, e) for s, e in spans if text[s:e].strip()]


def _sentence_at(spans: list[tuple[int, int]], text: str, pos: int) -> str:
    for s, e in spans:
        if s <= pos < e:
            return " ".join(text[s:e].split())[:400]
    return ""


def _norm(s: str) -> str:
    return " ".join(s.split())


# --------------------------------------------------------------------------------------
# Dates -> ISO
# --------------------------------------------------------------------------------------
_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], 1)}
_MONTHS.update({k[:3]: v for k, v in list(_MONTHS.items())})
_MONTHS["sept"] = 9
_MON = r"(January|February|March|April|May|June|July|August|September|October|November|December|" \
       r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\.?"
_DATE_PATTERNS = [
    ("dmy_num", re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b")),
    ("dmy_text", re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?" + _MON + r",?\s+(\d{4})\b", re.I)),
    ("mdy_text", re.compile(r"\b" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)),
    ("iso", re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")),
]


def _to_date(kind: str, g: tuple[str, ...]) -> date | None:
    try:
        if kind == "dmy_num":
            return date(int(g[2]), int(g[1]), int(g[0]))
        if kind == "dmy_text":
            return date(int(g[2]), _MONTHS[g[1].lower().rstrip(".")], int(g[0]))
        if kind == "mdy_text":
            return date(int(g[2]), _MONTHS[g[0].lower().rstrip(".")], int(g[1]))
        return date(int(g[0]), int(g[1]), int(g[2]))
    except (ValueError, KeyError):
        return None                          # 31.02.2023 and friends are not dates


def find_dates(text: str) -> list[tuple[int, int, date, str]]:
    """All date mentions as (start, end, date, original text), in document order, no overlaps."""
    hits = []
    for kind, rx in _DATE_PATTERNS:
        for m in rx.finditer(text):
            d = _to_date(kind, m.groups())
            if d and 1900 <= d.year <= 2100:
                hits.append((m.start(), m.end(), d, m.group(0)))
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    out, last_end = [], -1
    for h in hits:
        if h[0] >= last_end:
            out.append(h)
            last_end = h[1]
    return out


def normalise_date(s: str) -> str | None:
    """'07.03.2023' / '15th February 2024' / 'March 5, 2024' -> '2023-03-07' etc. (None if not a date)."""
    found = find_dates(s)
    return found[0][2].isoformat() if found else None


# --------------------------------------------------------------------------------------
# Statutory provisions (sections) and case-law citations
# --------------------------------------------------------------------------------------
_SECNUM = r"\d+[A-Z]{0,2}(?:\(\w{1,4}\))*"
_ACT = (r"(?:Code\s+of\s+(?:Civil|Criminal)\s+Procedure|Constitution\s+of\s+India|"
        r"(?:[A-Z][A-Za-z.'-]*\s+(?:(?:of|and|for|on|to|the)\s+)?)+?(?:Act|Code|Sanhita|Adhiniyam))"
        r"(?:,\s*\d{4})?")
_ABBR = r"(?:IPC|I\.P\.C\.|BNSS|BNS|BSA|Cr\.\s?P\.\s?C\.|CrPC|CPC|C\.P\.C\.|N\.?I\.? Act|NDPS Act|IT Act)(?![A-Za-z])"
_SEC_HEAD = r"(?:Section|Sec\.|S\.)"
_RX_SECTION = re.compile(rf"\b{_SEC_HEAD}\s+(?!\d+/)({_SECNUM})\s+(?:of\s+the\s+({_ACT})|({_ABBR}))")
_RX_SECTIONS = re.compile(rf"\bSections\s+({_SECNUM}(?:\s*(?:,|and|&)\s*{_SECNUM})+)\s+(?:of\s+the\s+({_ACT})|({_ABBR}))")
_RX_ORDER = re.compile(rf"\bOrder\s+[IVXLC]+\s+Rules?\s+\d+(?:\s*(?:,|and)\s*\d+)*\s+(?:of\s+the\s+({_ACT})|(?:CPC|C\.P\.C\.)(?![A-Za-z]))")
_RX_ARTICLE = re.compile(rf"\bArticles?\s+{_SECNUM}(?:\s+of\s+the\s+Constitution(?:\s+of\s+India)?)?")


def find_sections(text: str) -> list[dict]:
    out: list[tuple[int, dict]] = []
    for m in _RX_SECTION.finditer(text):
        out.append((m.start(), {"text": _norm(m.group(0)), "kind": "section"}))
    for m in _RX_SECTIONS.finditer(text):            # "Sections 323, 504 and 506 IPC" -> three entries
        tail = f"of the {m.group(2)}" if m.group(2) else m.group(3)
        for n in re.findall(_SECNUM, m.group(1)):
            out.append((m.start(), {"text": _norm(f"Section {n} {tail}"), "kind": "section"}))
    for m in _RX_ORDER.finditer(text):
        out.append((m.start(), {"text": _norm(m.group(0)), "kind": "order"}))
    for m in _RX_ARTICLE.finditer(text):
        out.append((m.start(), {"text": _norm(m.group(0)), "kind": "article"}))
    return _dedupe([x for _, x in sorted(out, key=lambda t: t[0])], "text")


_REPORTERS = r"SCC|SCR|SCALE|KLJ|Kar\s?LJ|MLJ|ALT|DLT|Bom\s?LR|Cri\s?LJ|CTC"
_RX_CITATIONS = [
    ("SCC-style", re.compile(rf"\((\d{{4}})\)\s+\d+\s+({_REPORTERS})\s+\d+")),
    ("AIR", re.compile(r"\bAIR\s+(\d{4})\s+(SC|[A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\s+\d+")),
    ("SCC OnLine", re.compile(r"\b(\d{4})\s+(SCC\s+OnLine)\s+[A-Z][a-z]+\s+\d+")),
    ("ILR", re.compile(r"\b(ILR)\s+(\d{4})\s+[A-Z]{2,4}\s+\d+")),
]
# "X v. Y" / "X vs Y" / "X versus Y" - a cause title, or the name of a cited case
_NAME_WORD = r"[A-Z][\w.'&-]*"
_CASE_NAME = rf"{_NAME_WORD}(?:[ \t]+(?:(?:of|and|&|the)[ \t]+)?{_NAME_WORD})*"
_RX_VERSUS = re.compile(rf"({_CASE_NAME})\s+(?:v\.|vs\.?|versus)\s+({_CASE_NAME})")


def find_citations(text: str) -> list[dict]:
    out = []
    for label, rx in _RX_CITATIONS:
        for m in rx.finditer(text):
            if label == "ILR":
                reporter, year = "ILR", int(m.group(2))
            else:
                year, reporter = int(m.group(1)), _norm(m.group(2))
            # a citation usually follows its case name: "In A v. B, (2009) 6 SCC 799"
            before = text[max(0, m.start() - 160):m.start()]
            vm = None
            for vm in _RX_VERSUS.finditer(before):
                pass
            case_name = None
            if vm and re.fullmatch(r"[,\s]*", before[vm.end():]):
                case_name = _strip_lead(f"{vm.group(1)} v. {vm.group(2)}")
            out.append({"text": _norm(m.group(0)), "reporter": reporter, "year": year, "case_name": case_name})
    return _dedupe(out, "text")


def _strip_lead(name: str) -> str:
    # "In Sahana Upadhya v. State" -> "Sahana Upadhya v. State"
    return re.sub(r"^(?:In|See|Also|Similarly|Following|Per|As\s+held\s+in)\s+", "", name)


# --------------------------------------------------------------------------------------
# Parties: role patterns find WHERE a party is named; spaCy NER says WHAT it is
# --------------------------------------------------------------------------------------
_PARTY_NAME = rf"({_NAME_WORD}(?:[ \t]+(?:of|and|&)[ \t]+{_NAME_WORD}|[ \t]+{_NAME_WORD})*)"   # one line only
_PARTY_PATTERNS = [
    # line opens with the name, then the usual Indian pleading descriptor
    ("descriptor", re.compile(
        rf"(?m)^[ \t]*(?:BY AND BETWEEN:|BETWEEN:|AND:|To,)?[ \t]*{_PARTY_NAME},\s+"
        r"(?:aged\s+about|incorporated\s+under|represented\s+by|a\s+company|a\s+partnership|a\s+registered|"
        r"son\s+of|daughter\s+of|wife\s+of|[SDW]/o)")),
    ("notice-client", re.compile(rf"on\s+behalf\s+of\s+(?:my|our)\s+clients?,?\s+{_PARTY_NAME}")),
    ("notice-subject", re.compile(rf"(?m)^Sub(?:ject)?:[^\n]*?on\s+behalf\s+of\s+{_PARTY_NAME}")),
    ("complainant", re.compile(rf"Complainant(?:\s*/\s*Informant)?\s*:\s*{_PARTY_NAME}")),
    ("accused", re.compile(rf"(?i:accused)[^:\n]{{0,70}}:\s*{_PARTY_NAME},")),
    ("complainant", re.compile(rf"complaint\s+(?:lodged|filed|given)\s+by\s+{_PARTY_NAME}")),
    # witnesses are case parties too (party_role 'Witness'): "Kiran Shetty was examined as PW-2"
    ("witness", re.compile(rf"{_PARTY_NAME}[ \t]+was[ \t]+examined[ \t]+as[ \t]+(?:PW|DW|CW)-?\d")),
]
_ORG_HINT = re.compile(r"\b(?:Limited|Ltd\.?|LLP|Private|Pvt\.?|Bank|Corporation|Company|Co\.|Inc\.?|Trust|Society|"
                       r"Board|Authority|Municipal|Industries|Enterprises|Associates|Infra|Realty|Housing|Finance|"
                       r"Electricals|Textiles|Foods|Projects|Hospitality|Packaging|Traders|Agencies|Union\s+of\s+India|"
                       r"State\s+of)\b")
_NOT_A_PARTY = re.compile(r"\b(?:Advocate|Justice|Judge|Court|Police|Station|Officer|Inspector|Prosecutor|Registrar|"
                          r"Notary|Witness|Hon'ble|Sub-Registrar|Section|Order|Act|Agreement|Deed|Schedule)\b")
_TRAILING_DOT_OK = re.compile(r"\b(?:Ltd|Pvt|Co|Inc|Bros)\.$")


def _clean_party(name: str) -> str | None:
    name = _norm(name).strip(" ,;:")
    if name.endswith(".") and not _TRAILING_DOT_OK.search(name):
        name = name[:-1]
    # role words that sometimes precede the name on the same line
    name = re.sub(r"^(?:the\s+)?(?:Petitioner|Respondent|Plaintiff|Defendant|Appellant|Accused|Complainant|"
                  r"Vendor|Purchaser|Lessor|Lessee|Landlord|Tenant)\s+", "", name, flags=re.I)
    if len(name) < 4 or len(name.split()) > 8 or _NOT_A_PARTY.search(name) or not re.search(r"[a-z]", name):
        return None
    return name


# Role markers. `role` is the database's party_role enum (case_party.party_role) when the document's
# wording maps onto it; `role_label` keeps the document's own word ("Plaintiff", "Lessor", "Customer").
PARTY_ROLES = ("Petitioner", "Respondent", "Accused", "Complainant", "Witness")
_ROLE_MAP = {"petitioner": "Petitioner", "plaintiff": "Petitioner", "appellant": "Petitioner",
             "applicant": "Petitioner", "respondent": "Respondent", "defendant": "Respondent",
             "opposite party": "Respondent", "accused": "Accused", "complainant": "Complainant",
             "informant": "Complainant", "witness": "Witness"}
_SOURCE_ROLE = {"complainant": "Complainant", "accused": "Accused", "witness": "Witness"}
# "... PETITIONER" on the lines after a party block, or 'hereinafter called the "LESSOR"'
_RX_ROLE_MARKER = re.compile(r"(?m)^[ \t]*\.{2,}[ \t]*([A-Za-z][A-Za-z /]{2,30}?)[ \t]*(?:No\.?\s*\d+)?[ \t]*$")
_RX_HEREINAFTER = re.compile(r"hereinafter\s+(?:called|referred\s+to\s+as)\s+(?:the\s+)?[\"\u201c'(]+([A-Za-z ]{2,30}?)[\"\u201d')]", re.I)


def _role_for(text: str, start: int, next_start: int, source: str, cause_pos: int | None) -> tuple[str | None, str | None]:
    """(role, role_label) for a party named at `start`; looks only up to the next party's mention."""
    if source in _SOURCE_ROLE:
        return _SOURCE_ROLE[source], _SOURCE_ROLE[source]
    window = text[start:min(next_start, start + 600)]
    for rx in (_RX_HEREINAFTER, _RX_ROLE_MARKER):
        m = rx.search(window)
        if m:
            word = _norm(m.group(1)).strip(" /")
            first = word.split("/")[0].strip().casefold()
            return _ROLE_MAP.get(first), word.title()
    if source == "cause-title" and cause_pos is not None:       # "A v. B": A brings the case
        return ("Petitioner", "Petitioner") if cause_pos == 1 else ("Respondent", "Respondent")
    if source in ("notice-client", "notice-subject"):
        return None, "Notice sender"
    if re.search(r"(?m)^[ \t]*To,[ \t]*\n?[ \t]*$", text[max(0, start - 12):start]):
        return None, "Addressee"
    return None, None


def find_parties(text: str, ents: list[tuple[str, str, int, int]]) -> list[dict]:
    """ents: spaCy (text, label, start, end) for PERSON / ORG / GPE."""
    found: list[tuple[int, str, str, int | None]] = []
    for source, rx in _PARTY_PATTERNS:
        for m in rx.finditer(text):
            name = _clean_party(m.group(1))
            if name:
                found.append((m.start(1), name, source, None))
    # cause title "A v. B" that is NOT followed by a citation (those are precedents, not parties)
    for m in _RX_VERSUS.finditer(text):
        after = text[m.end():m.end() + 12]
        if re.match(r"[,\s]*(?:\(\d{4}\)|AIR\b|\d{4}\s+SCC|ILR\b)", after):
            continue
        for g in (1, 2):
            name = _clean_party(_strip_lead(m.group(g)))
            if name:
                found.append((m.start(g), name, "cause-title", g))
    # NER fallback: a person/organisation on a line that names a litigant's role
    if len({f[1] for f in found}) < 2:
        for etext, label, start, _end in ents:
            line = text[text.rfind("\n", 0, start) + 1:text.find("\n", start) if text.find("\n", start) > 0 else len(text)]
            if label in ("PERSON", "ORG") and re.search(
                    r"PETITIONER|RESPONDENT|PLAINTIFF|DEFENDANT|APPELLANT|ACCUSED|COMPLAINANT|Vendor|Purchaser|"
                    r"Lessor|Lessee|Landlord|Tenant", line, re.I) and not _NOT_A_PARTY.search(line):
                name = _clean_party(etext)
                if name:
                    found.append((start, name, "ner", None))
    found.sort()
    ent_label = {e[0]: e[1] for e in ents}
    out: list[dict] = []
    by_key: dict[str, dict] = {}
    for i, (pos, name, source, cause_pos) in enumerate(found):
        nxt = next((f[0] for f in found[i + 1:] if f[0] > pos), len(text))
        role, label = _role_for(text, pos, nxt, source, cause_pos)
        key = name.casefold()
        hit = by_key.get(key) or next((p for k, p in by_key.items() if key in k), None)
        if hit:                                        # later mention: only fills a missing role
            if hit["role_label"] is None and label:
                hit["role"], hit["role_label"] = role, label
            continue
        p = {"name": name, "kind": _party_kind(name, source, text, ent_label), "role": role,
             "role_label": label, "source": source}
        by_key[key] = p
        out.append(p)
    return out


_PERSON_SOURCES = {"complainant", "accused", "witness"}       # roles only people fill


def _party_kind(name: str, source: str, text: str, ent_label: dict[str, str]) -> str:
    """PERSON or ORG. The document's own wording wins; spaCy's label only breaks ties, because the
    small English model often tags Indian personal names as ORG."""
    if _ORG_HINT.search(name):
        return "ORG"
    n = re.escape(name)
    if re.search(n + r",\s+(?:aged\s+about|son\s+of|daughter\s+of|wife\s+of|[SDW]/o)", text):
        return "PERSON"
    if re.search(n + r",\s+(?:incorporated\s+under|a\s+company|a\s+partnership|a\s+registered)", text):
        return "ORG"
    if source in _PERSON_SOURCES:
        return "PERSON"
    return "ORG" if ent_label.get(name) == "ORG" else "PERSON"


# --------------------------------------------------------------------------------------
# Clauses: numbered UPPER-CASE headings; the type comes from keywords in the heading
# --------------------------------------------------------------------------------------
_RX_HEADING = re.compile(r"(?m)^[ \t]*(\d{1,2}(?:\.\d{1,2})*)\.?[ \t]+([A-Z][A-Z0-9 &,/'()-]{2,60}?)[ \t]*$")
_CLAUSE_RULES = [
    ("Termination", re.compile(r"TERMINAT")),
    ("Indemnity", re.compile(r"INDEMN")),
    ("Arbitration", re.compile(r"ARBITRAT|DISPUTE RESOLUTION")),
    ("Governing Law", re.compile(r"GOVERNING LAW|JURISDICTION|APPLICABLE LAW")),
    ("Payment Terms", re.compile(r"PAYMENT|\bFEES?\b|\bRENT\b")),
    ("Confidentiality", re.compile(r"CONFIDENTIAL|NON-DISCLOSURE")),
]


def find_clauses(text: str) -> list[dict]:
    out = []
    for m in _RX_HEADING.finditer(text):
        heading = _norm(m.group(2))
        if not heading.isupper():
            continue
        ctype = next((label for label, rx in _CLAUSE_RULES if rx.search(heading)), None)
        out.append({"number": m.group(1), "heading": heading, "type": ctype})
    return out


# --------------------------------------------------------------------------------------
# Case type: weighted keyword / statute scoring (explainable: the evidence list says why)
#   weight 3 = a statute that belongs to one area of law, 2 = a strong term, 1 = a weak term
# --------------------------------------------------------------------------------------
_TYPE_RULES: dict[str, list[tuple[int, str]]] = {
    "Criminal": [(3, r"\bIPC\b|Indian Penal Code"), (3, r"\bBNS\b|Bharatiya Nyaya Sanhita"),
                 (3, r"\bBNSS\b|Cr\.\s?P\.\s?C\.|Code of Criminal Procedure|Bharatiya Nagarik Suraksha Sanhita"),
                 (3, r"FIRST INFORMATION REPORT|\bFIR\b"), (2, r"\baccused\b"), (2, r"\bprosecution\b"),
                 (2, r"\bbail\b"), (2, r"Police Station|\bP\.S\."), (2, r"Public Prosecutor"), (1, r"\boffences?\b"),
                 (1, r"\bCrl\.|Criminal"), (2, r"charge[- ]?sheet"), (2, r"\bNDPS\b|N\.?I\.? Act")],
    "Family": [(3, r"Hindu Marriage Act|Special Marriage Act|Family Courts Act"),
               (3, r"Guardians and Wards Act|Hindu Minority and Guardianship Act|Dowry Prohibition Act"),
               (3, r"Protection of Women from Domestic Violence"), (2, r"FAMILY COURT|Family Court"),
               (2, r"\bdivorce\b|dissolution of (?:the )?marriage"), (2, r"\bcustody\b|minor child"),
               (2, r"\bmaintenance\b"), (1, r"\bmarriage\b|matrimonial|spouse|husband|wife"),
               (1, r"\bvisitation\b|\balimony\b")],
    "Property": [(3, r"Transfer of Property Act|Registration Act|Rent Control|Karnataka Land|Land Revenue"),
                 (3, r"(?i:sale deed|deed of sale|lease agreement)"),
                 (2, r"(?i:agreement of sale|agreement to sell|\bkhata\b)"), (2, r"(?i:\btenan(?:t|cy)\b|\blessee\b|\blessor\b|\blandlord\b)"),
                 (2, r"\bvacant possession\b|\beviction\b|\bevict"), (2, r"\bpartition\b|\bkhata\b|Survey No\.|Sy\. No\."),
                 (2, r"immovable property|\bsite\b|\bplot\b"), (1, r"\brent\b|\bpossession\b|\btitle\b|\bvendor\b"),
                 (2, r"Hindu Succession Act")],
    "Civil": [(3, r"Indian Contract Act|Arbitration and Conciliation Act|Commercial Courts Act|Specific Relief Act"),
              # "agreement" alone, not as part of "Lease Agreement" / "Agreement of Sale" (those are Property)
              (2, r"(?<!LEASE )(?<!Lease )\b(?:AGREEMENT|agreement)\b(?! of [Ss]ale)|\bcontract\b"), (2, r"breach of (?:the )?(?:contract|agreement)"),
              (2, r"\bdamages\b|\brecovery\b|money suit|\bdecree\b"), (1, r"Code of Civil Procedure|\bO\.S\.|\bsuit\b"),
              (1, r"\binvoice\b|\bsupplier\b|\bpurchaser\b|\bconsideration\b"), (1, r"\binterest at\b"),
              (1, r"\binjunction\b"), (2, r"(?i:commercial dispute|\blicen[cs]ee\b)")],
}
_TYPE_RX = {t: [(w, re.compile(p)) for w, p in rules] for t, rules in _TYPE_RULES.items()}


def classify_case_type(text: str) -> dict:
    scores: dict[str, int] = {}
    evidence: dict[str, list[str]] = {}
    for ctype, rules in _TYPE_RX.items():
        total, why = 0, []
        for weight, rx in rules:
            hits = rx.findall(text)
            if hits:
                n = min(len(hits), 3)                   # a word repeated 40 times is not 40x the evidence
                total += weight * n
                why.append(f"{_norm(hits[0]) if isinstance(hits[0], str) else rx.pattern} x{len(hits)} (+{weight * n})")
        scores[ctype] = total
        evidence[ctype] = why
    best = max(CASE_TYPES, key=lambda t: (scores[t], -CASE_TYPES.index(t)))
    total = sum(scores.values())
    if total == 0:
        return {"label": None, "confidence": None, "scores": scores, "evidence": evidence}
    return {"label": best, "confidence": round(scores[best] / total, 3), "scores": scores, "evidence": evidence}


# --------------------------------------------------------------------------------------
# Deadlines: a date in a sentence that also holds a trigger phrase
# --------------------------------------------------------------------------------------
_TRIGGERS = [  # (label, regex, strong?) - strong triggers are obligations, weak ones are listings
    ("on or before", re.compile(r"\bon\s+or\s+before\b", re.I), True),
    ("within", re.compile(r"\bwithin\s+(?:a\s+period\s+of\s+)?(\w+)\s*(?:\(\w+\)\s*)?(days?|weeks?|months?)\b", re.I), True),
    ("last date", re.compile(r"\blast\s+date\b", re.I), True),
    ("not later than", re.compile(r"\bnot\s+later\s+than\b", re.I), True),
    ("limitation", re.compile(r"\blimitation\b", re.I), True),
    ("next date of hearing", re.compile(r"\bnext\s+date\s+of\s+hearing\b|\bnext\s+hearing\b", re.I), False),
    ("adjourned to", re.compile(r"\b(?:adjourned|posted|listed)\s+(?:to|on)\b", re.I), False),
]
_WORD_NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                 "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty-five": 45, "sixty": 60, "ninety": 90}


def _within_days(m: re.Match) -> int | None:
    n_raw, unit = m.group(1).lower(), m.group(2).lower()
    n = int(n_raw) if n_raw.isdigit() else _WORD_NUMBERS.get(n_raw)
    if n is None:
        return None
    return n * {"d": 1, "w": 7, "m": 30}[unit[0]]


def deadline_status(d: date, today: date) -> tuple[int, str]:
    """(days_left, status) relative to `today`: past < 0 <= urgent <= 7 < upcoming <= 30 < later."""
    left = (d - today).days
    if left < 0:
        return left, "past"
    if left <= URGENT_DAYS:
        return left, "urgent"
    if left <= UPCOMING_DAYS:
        return left, "upcoming"
    return left, "later"


def find_deadlines(text: str, dates: list[tuple[int, int, date, str]], spans, today: date,
                   received_on: date | None = None) -> list[dict]:
    """received_on = the document's upload date. urgent_at_upload: the deadline was 0-7 days away when
    the firm received the document. Without an upload date, fall back to "within N days" with N <= 7,
    else to the document's own latest earlier date."""
    out = []
    deadline_positions = set()
    for s, e in spans:
        sentence = text[s:e]
        in_sentence = [h for h in dates if s <= h[0] < e]
        if not in_sentence:
            continue
        trig = None
        for label, rx, strong in _TRIGGERS:
            m = rx.search(sentence)
            if m:
                trig = (label, m, strong)
                break
        if not trig:
            continue
        label, m, strong = trig
        within = _within_days(m) if label == "within" else None
        if within is None:
            wm = _TRIGGERS[1][1].search(sentence)       # "within 15 days, i.e., on or before ..."
            within = _within_days(wm) if wm else None
        # the date the trigger points at: the first date after the trigger, else the last before it
        after = [h for h in in_sentence if h[0] - s >= m.start()]
        h = after[0] if after else in_sentence[-1]
        deadline_positions.add(h[0])
        out.append({"date": h[2], "trigger": label, "strong": strong, "within_days": within,
                    "sentence": _norm(sentence)[:400], "_pos": h[0]})
    others = [h[2] for h in dates if h[0] not in deadline_positions]
    result = []
    for d in out:
        if received_on is not None:
            urgent = 0 <= (d["date"] - received_on).days <= URGENT_DAYS
        elif d["within_days"] is not None:
            urgent = d["within_days"] <= URGENT_DAYS
        else:
            earlier = [x for x in others if x <= d["date"]]
            urgent = bool(earlier) and (d["date"] - max(earlier)).days <= URGENT_DAYS
        days_left, status = deadline_status(d["date"], today)
        result.append({"date": d["date"].isoformat(), "trigger": d["trigger"], "sentence": d["sentence"],
                       "within_days": d["within_days"], "urgent_at_upload": urgent,
                       "days_left": days_left, "status": status, "strong": d["strong"]})
    result = _dedupe(result, "date")
    # primary deadline: the earliest obligation ("on or before", "within", ...), else the earliest listing
    pool = [r for r in result if r["strong"]] or result
    primary = min(pool, key=lambda r: r["date"])["date"] if pool else None
    for r in result:
        r["primary"] = r["date"] == primary
        del r["strong"]
    return result


# --------------------------------------------------------------------------------------
def _dedupe(items: list[dict], key: str) -> list[dict]:
    seen, out = set(), []
    for it in items:
        k = it[key].casefold() if isinstance(it[key], str) else it[key]
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def analyse(text: str, today: date | str, received_on: date | str | None = None) -> dict:
    """Run every extractor over `text`.

    today       = the database's app_today() (pinned to 2026-11-30 for the demo data)
    received_on = document.upload_date, used for each deadline's urgent_at_upload flag
    """
    if isinstance(today, str):
        today = datetime.strptime(today, "%Y-%m-%d").date()
    if isinstance(received_on, str):
        received_on = datetime.strptime(received_on, "%Y-%m-%d").date()
    if not text or not text.strip():
        raise ValueError("Document text is empty")
    spans = _sentence_spans(text)
    date_hits = find_dates(text)
    doc = _nlp()(text[:100_000])
    ents = [(_norm(e.text), e.label_, e.start_char, e.end_char) for e in doc.ents if e.label_ in ("PERSON", "ORG", "GPE")]

    dates = []
    for start, _end, d, raw in date_hits:
        dates.append({"date": d.isoformat(), "text": raw, "sentence": _sentence_at(spans, text, start)})
    dates = _dedupe(dates, "date")

    result = {
        "parties": find_parties(text, ents),
        "dates": dates,
        "sections": find_sections(text),
        "citations": find_citations(text),
        "clauses": find_clauses(text),
        "case_type": classify_case_type(text),
        "deadlines": find_deadlines(text, date_hits, spans, today, received_on),
    }
    ct = result["case_type"]
    nxt = next((d for d in result["deadlines"] if d["status"] != "past"), None)
    result["summary"] = "; ".join(filter(None, [
        f"{ct['label']} ({ct['confidence']:.0%})" if ct["label"] else "case type unclear",
        f"{len(result['parties'])} parties",
        f"{len(result['sections'])} provisions" if result["sections"] else None,
        f"{len(result['citations'])} precedents" if result["citations"] else None,
        f"{sum(1 for c in result['clauses'] if c['type'])} typed clauses" if result["clauses"] else None,
        f"next deadline {nxt['date']} ({nxt['status']})" if nxt else None,
    ]))
    return result
