#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
scripts/generate_data.py   (originally generate_legal_data.py)
=========================
Synthetic, internally consistent dataset for the DBMS project
"Legal Case Management & Document Analysis System" (a fictional Indian law firm).
CSV columns, names, order and ENUM values match db/01_schema.sql exactly.

    pip install -r requirements.txt          # faker, bcrypt
    python scripts/generate_data.py          # writes <project>/data/
    scripts/load_data.sh                     # loads data/csv into PostgreSQL (FK order, one transaction)

All people, firms, judges, case numbers and citations are FICTIONAL.
Output is reproducible (random.seed(42), Faker.seed(42), deterministic bcrypt salts).
"""
from __future__ import annotations

import csv
import json
import random
import re
import shutil
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import bcrypt
from faker import Faker

# --------------------------------------------------------------------------------------
# 0. Global configuration
# --------------------------------------------------------------------------------------
random.seed(42)
Faker.seed(42)
fake = Faker("en_IN")
R = random

START = date(2023, 1, 1)            # earliest business date
REF = date(2026, 11, 30)            # "today" for status logic
BNS_DATE = date(2024, 7, 1)         # BNS / BNSS replaced IPC / CrPC
OUT = Path(__file__).resolve().parent.parent / "data"   # <project>/data

FIRM_DOMAIN = "legalcms.example"          # lawyer e-mail domain (no firm name anywhere in the data)
FIRM_ADDR = "No. 14, 2nd Floor, Lavelle Road, Bengaluru - 560001"

CLIENT_TYPES = ["Individual", "Corporate"]
SPECS = ["Civil", "Criminal", "Property", "Family", "Corporate"]
COURT_TYPES = ["Supreme Court", "High Court", "District Court", "Family Court",
               "City Civil Court", "Magistrate Court"]
CASE_TYPES = ["Civil", "Criminal", "Property", "Family"]
CASE_STATUS = ["Open", "In Progress", "Adjourned", "Closed"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]
ROLES = ["Lead", "Associate"]
PARTY_TYPES = ["Individual", "Organization", "State"]
PARTY_ROLES = ["Petitioner", "Respondent", "Accused", "Complainant", "Witness"]
NOTE_TYPES = ["Research", "Client Meeting", "Strategy", "Court Update"]
PURPOSES = ["First Hearing", "Evidence", "Arguments", "Interim Order", "Final Arguments", "Judgment"]
STAGES = ["First Hearing", "Interim Order", "Evidence", "Arguments", "Final Arguments", "Judgment"]
OUTCOMES = ["Adjourned", "Order Reserved", "Interim Relief Granted", "Disposed", "Dismissed",
            "Decreed", "Acquitted", "Convicted"]
FINAL_OUTCOMES = {"Disposed", "Dismissed", "Decreed", "Acquitted", "Convicted"}
DOC_TYPES = ["FIR", "Petition", "Contract", "Sale Deed", "Lease Agreement", "Legal Notice",
             "Order", "Judgment", "Affidavit"]
FILE_FORMATS = ["pdf", "docx", "txt"]
ANALYSIS = ["Pending", "Done"]
INV_STATUS = ["Unpaid", "Partially Paid", "Paid", "Overdue"]
PAY_MODES = ["UPI", "NEFT", "Cheque", "Card", "Cash"]
USER_ROLES = ["admin", "lawyer", "client"]
CLAUSES = ["Termination", "Indemnity", "Arbitration", "Governing Law", "Confidentiality", "Payment Terms"]

ALLOWED_COURT = {
    "Civil": {"City Civil Court", "District Court", "High Court", "Supreme Court"},
    "Property": {"City Civil Court", "District Court", "High Court"},
    "Family": {"Family Court"},
    "Criminal": {"Magistrate Court", "District Court", "High Court"},   # District = Sessions
}
DOC_CASE_RULE = {"FIR": {"Criminal"}, "Sale Deed": {"Property"}, "Lease Agreement": {"Property"},
                 "Petition": {"Family"}, "Contract": {"Civil"}}

EMAIL_RE = re.compile(r"^[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")
PHONE_RE = re.compile(r"^\+91[6-9]\d{9}$")
PIN_RE = re.compile(r"^[1-9]\d{5}$")
BAR_RE = re.compile(r"^[A-Z]{2,3}/\d{3,5}/(\d{4})$")
BCRYPT_RE = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")

# --------------------------------------------------------------------------------------
# 1. Small utilities
# --------------------------------------------------------------------------------------
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


def rdate(a: date, b: date) -> date:
    if b < a:
        raise ValueError(f"bad range {a}..{b}")
    return a + timedelta(days=R.randint(0, (b - a).days))


def court_day(d: date) -> date:
    """Courts do not sit on Sundays."""
    return d + timedelta(days=1) if d.weekday() == 6 else d


def month_end(y: int, m: int) -> date:
    return (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))


def ordinal(n: int) -> str:
    suf = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def fmt_date(d: date, style: str) -> str:
    if style == "num":
        return f"{d.day:02d}-{d.month:02d}-{d.year}"
    if style == "dot":
        return f"{d.day:02d}.{d.month:02d}.{d.year}"
    return f"{ordinal(d.day)} {MONTHS[d.month - 1]} {d.year}"


def inr(n: int) -> str:
    s = str(int(n))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


_ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten",
         "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen",
         "Eighteen", "Nineteen"]
_TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(n):
    return _ONES[n] if n < 20 else _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")


def _three(n):
    h, r = divmod(n, 100)
    out = []
    if h:
        out.append(_ONES[h] + " Hundred")
    if r:
        out.append(("and " if h else "") + _two(r))
    return " ".join(out)


def inr_words(n: int) -> str:
    n = int(n)
    if n == 0:
        return "Zero"
    out = []
    for div, name in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        q, n = divmod(n, div)
        if q:
            out.append(f"{_three(q)} {name}")
    if n:
        out.append(_three(n))
    return " ".join(out)


def money(n: int) -> str:
    return f"Rs. {inr(n)}/-"


def money_words(n: int) -> str:
    return f"Rs. {inr(n)}/- (Rupees {inr_words(n)} only)"


def rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def to_paise(v) -> int:
    s = str(v)
    neg = s.startswith("-")
    s = s.lstrip("-")
    whole, _, frac = s.partition(".")
    p = int(whole or 0) * 100 + int((frac + "00")[:2])
    return -p if neg else p


def wc(text: str) -> int:
    return len(text.split())


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def wchoice(pairs):
    return R.choices([p for p, _ in pairs], [w for _, w in pairs])[0]


# --------------------------------------------------------------------------------------
# 2. Name / address / phone generators (fictional)
# --------------------------------------------------------------------------------------
KN_MALE = ["Manjunath", "Raghavendra", "Shivakumar", "Basavaraj", "Prakash", "Girish", "Nagaraj",
           "Suresh", "Mahesh", "Ravindra", "Chandrashekar", "Vinay", "Harish", "Santosh", "Pradeep",
           "Srinivas", "Venkatesh", "Kiran", "Anil", "Sunil", "Mohan", "Ramesh", "Umesh", "Shankar",
           "Lokesh", "Naveen", "Sachin", "Darshan", "Yogesh", "Siddharth", "Vishwanath", "Gururaj"]
KN_FEMALE = ["Lakshmi", "Shwetha", "Kavya", "Pavithra", "Sowmya", "Deepa", "Rekha", "Asha",
             "Sunitha", "Geetha", "Bhavana", "Sahana", "Ramya", "Nandini", "Vidya", "Shobha",
             "Anitha", "Suma", "Rashmi", "Divya", "Meghana", "Chaitra", "Sushma", "Prathibha", "Jyothi"]
KN_LAST = ["Gowda", "Hegde", "Shetty", "Rao", "Kulkarni", "Patil", "Naik", "Bhat", "Reddy", "Murthy",
           "Desai", "Kamath", "Achar", "Joshi", "Shenoy", "Pai", "Prasad", "Swamy", "Hiremath",
           "Angadi", "Poojary", "Nayak", "Kini", "Gowdar", "Kattimani", "Upadhya"]
OCCUPATIONS = ["businessman", "software engineer", "agriculturist", "retired government servant",
               "teacher", "homemaker", "chartered accountant", "trader", "contractor", "doctor",
               "private employee", "civil engineer", "shop owner", "bank employee"]
CO_A = ["Sahyadri", "Kaveri", "Tunga", "Nandi Hills", "Malnad", "Vijayanagara", "Deccan Crest",
        "Hoysala", "Kodagu", "Chamundi", "Varada", "Kapila", "Netravati", "Sharavathi",
        "Krishna Valley", "Arkavathy", "Bhadra", "Hemavathi", "Kabini", "Shimsha", "Jog Falls",
        "Agumbe", "Halebidu", "Kudremukh"]
CO_B = ["Infra Projects", "Agro Foods", "Textiles", "Logistics", "Softech Solutions",
        "Builders and Developers", "Pharma Distributors", "Granites", "Hospitality",
        "Auto Components", "Steel Traders", "Realty", "Electricals", "Packaging", "Polymers",
        "Housing Finance", "Constructions", "Exports"]
CO_C = ["Pvt. Ltd.", "Private Limited", "LLP", "Ltd."]
APTS = ["Prestige Nest", "Sobha Lotus", "Brigade Palms", "Mantri Greens", "Shriram Heights",
        "Purva Meadows", "Nitesh Grove", "Salarpuria Bloom"]
CITY_INFO = {
    "Bengaluru": ("560", ["Jayanagar 4th Block", "Indiranagar", "Malleshwaram", "Basavanagudi",
                          "Rajajinagar", "Koramangala 5th Block", "HSR Layout Sector 2", "Whitefield",
                          "Yelahanka New Town", "Banashankari 2nd Stage", "Vijayanagar", "RT Nagar",
                          "JP Nagar 6th Phase", "Hebbal", "Sadashivanagar"]),
    "Mysuru": ("570", ["Kuvempunagar", "Saraswathipuram", "Vijayanagar 2nd Stage", "Gokulam",
                       "Jayalakshmipuram"]),
    "Mangaluru": ("575", ["Kadri", "Bejai", "Kankanady", "Bendoorwell", "Urwa"]),
    "Hubballi": ("580", ["Vidyanagar", "Keshwapur", "Gokul Road", "Deshpande Nagar"]),
    "Dharwad": ("580", ["Saptapur", "Malamaddi", "Vidyagiri", "Kalyan Nagar"]),
    "Belagavi": ("590", ["Tilakwadi", "Sadashiv Nagar", "Camp", "Hindwadi"]),
    "Udupi": ("576", ["Manipal", "Kunjibettu", "Ambalpady", "Brahmagiri"]),
    "Shivamogga": ("577", ["Vinoba Nagar", "Gopala", "Ravindra Nagar"]),
    "Tumakuru": ("572", ["SIT Extension", "Sadashivanagar", "Jayanagar East"]),
    "Kalaburagi": ("585", ["Jewargi Colony", "Aiwan-e-Shahi", "Brahmpur"]),
    "Chennai": ("600", ["Adyar", "T. Nagar", "Anna Nagar", "Velachery"]),
    "Hyderabad": ("500", ["Banjara Hills", "Madhapur", "Kukatpally", "Begumpet"]),
    "Pune": ("411", ["Kothrud", "Aundh", "Baner", "Viman Nagar"]),
    "Mumbai": ("400", ["Andheri East", "Dadar West", "Powai", "Chembur"]),
}
CITY_W = [("Bengaluru", 50), ("Mysuru", 10), ("Mangaluru", 7), ("Hubballi", 5), ("Dharwad", 5),
          ("Belagavi", 4), ("Udupi", 3), ("Shivamogga", 3), ("Tumakuru", 4), ("Kalaburagi", 3),
          ("Chennai", 2), ("Hyderabad", 2), ("Pune", 1), ("Mumbai", 1)]
VILLAGES = ["Hosahalli", "Kodihalli", "Bidadi", "Doddaballapura", "Hoskote", "Jigani", "Anekal",
            "Nelamangala", "Kengeri", "Devanahalli", "Varthur", "Attibele"]

used_names: set[str] = set()
used_companies: set[str] = set()
used_phones: set[str] = set()


def new_person(gender=None, last=None) -> dict:
    gender = gender or R.choice("MF")
    for _ in range(1000):
        if R.random() < 0.55:
            first = R.choice(KN_MALE if gender == "M" else KN_FEMALE)
        else:
            first = fake.first_name_male() if gender == "M" else fake.first_name_female()
        ln = last or (R.choice(KN_LAST) if R.random() < 0.6 else fake.last_name())
        first, ln = first.strip(), ln.strip()
        full = f"{first} {ln}"
        if full.lower() not in used_names and " " not in first and " " not in ln:
            used_names.add(full.lower())
            return {"fname": first, "lname": ln, "name": full, "gender": gender}
    raise RuntimeError("person name space exhausted")


def new_company(kinds=None) -> str:
    for _ in range(1000):
        nm = f"{R.choice(CO_A)} {R.choice(kinds or CO_B)} {R.choice(CO_C)}"
        if nm not in used_companies:
            used_companies.add(nm)
            return nm
    raise RuntimeError("company name space exhausted")


def new_address(city=None):
    city = city or wchoice(CITY_W)
    pre, areas = CITY_INFO[city]
    area = R.choice(areas)
    x = R.random()
    if x < 0.5:
        street = f"No. {R.randint(1, 350)}, {ordinal(R.randint(1, 18))} Cross, {area}"
    elif x < 0.8:
        street = f"No. {R.randint(1, 350)}, {ordinal(R.randint(1, 12))} Main Road, {area}"
    else:
        street = f"Flat {R.randint(1, 12)}{R.randint(0, 2)}{R.randint(1, 9)}, {R.choice(APTS)} Apartments, {area}"
    return street, city, f"{pre}{R.randint(1, 99):03d}"


def new_phone() -> str:
    while True:
        p = f"+91{R.choice('6789')}{R.randint(0, 10 ** 9 - 1):09d}"
        if p not in used_phones:
            used_phones.add(p)
            return p


# --------------------------------------------------------------------------------------
# 3. D5 Courts & Judges
# --------------------------------------------------------------------------------------
courts = [
    dict(court_id=1, court_name="Supreme Court of India", court_type="Supreme Court", city="New Delhi", state="Delhi"),
    dict(court_id=2, court_name="High Court of Karnataka", court_type="High Court", city="Bengaluru", state="Karnataka"),
    dict(court_id=3, court_name="City Civil and Sessions Court, Bengaluru", court_type="City Civil Court", city="Bengaluru", state="Karnataka"),
    dict(court_id=4, court_name="Principal District and Sessions Court, Mysuru", court_type="District Court", city="Mysuru", state="Karnataka"),
    dict(court_id=5, court_name="Principal District and Sessions Court, Dharwad", court_type="District Court", city="Dharwad", state="Karnataka"),
    dict(court_id=6, court_name="Principal Family Court, Bengaluru", court_type="Family Court", city="Bengaluru", state="Karnataka"),
    dict(court_id=7, court_name="Court of the Additional Chief Metropolitan Magistrate, Bengaluru", court_type="Magistrate Court", city="Bengaluru", state="Karnataka"),
    dict(court_id=8, court_name="Court of the Principal Civil Judge and JMFC, Mangaluru", court_type="Magistrate Court", city="Mangaluru", state="Karnataka"),
]
COURT = {c["court_id"]: c for c in courts}
JUDGE_DESIG = {
    1: ["Judge, Supreme Court of India"] * 2,
    2: ["Judge, High Court of Karnataka"] * 2,
    3: ["XXIV Additional City Civil and Sessions Judge", "LXV Additional City Civil and Sessions Judge"],
    4: ["Principal District and Sessions Judge", "II Additional District and Sessions Judge"],
    5: ["Principal District and Sessions Judge", "I Additional District and Sessions Judge"],
    6: ["Principal Judge, Family Court", "II Additional Principal Judge, Family Court"],
    7: ["Additional Chief Metropolitan Magistrate", "XXIII Additional Chief Metropolitan Magistrate"],
    8: ["Principal Civil Judge and JMFC", "II Additional Civil Judge and JMFC"],
}
judges = []
for c in courts:
    for k in range(2):
        p = new_person()
        hi = c["court_type"] in ("Supreme Court", "High Court")
        judges.append(dict(judge_id=len(judges) + 1, name=p["name"], designation=JUDGE_DESIG[c["court_id"]][k],
                           court_id=c["court_id"],
                           appointed_on=rdate(date(2014, 1, 1), date(2021, 12, 31)) if hi
                           else rdate(date(2019, 6, 1), date(2022, 12, 31)),
                           _g=p["gender"]))
JUDGE = {j["judge_id"]: j for j in judges}
COURT_JUDGES = defaultdict(list)
for j in judges:
    COURT_JUDGES[j["court_id"]].append(j["judge_id"])

# --------------------------------------------------------------------------------------
# 4. D3 Lawyers
# --------------------------------------------------------------------------------------
tiers = [("partner", 3, (date(1996, 1, 1), date(2004, 12, 31)), (9500, 12000)),
         ("senior", 5, (date(2006, 1, 1), date(2013, 12, 31)), (5000, 9000)),
         ("associate", 10, (date(2014, 1, 1), date(2022, 6, 30)), (1500, 4500))]
raw = []
seen_enr = set()
for tier, n, (a, b), (lo, hi) in tiers:
    for _ in range(n):
        while True:
            e = rdate(a, b)
            if e not in seen_enr:
                seen_enr.add(e)
                break
        raw.append(dict(tier=tier, enrollment_date=e, rate=R.randrange(lo, hi + 1, 500)))
raw.sort(key=lambda x: x["enrollment_date"])
rates_desc = sorted((x["rate"] for x in raw), reverse=True)   # seniority => higher rate
lawyers = []
used_bar = set()
for i, x in enumerate(raw, start=1):
    p = new_person()
    while True:
        bar = f"KAR/{R.randint(100, 9999)}/{x['enrollment_date'].year}"
        if bar not in used_bar:
            used_bar.add(bar)
            break
    sup = None
    if x["tier"] == "senior":
        sup = R.randint(1, 3)
    elif x["tier"] == "associate":
        sup = R.choice([1, 2, 3] + [4, 5, 6, 7, 8] * 2)
    lawyers.append(dict(lawyer_id=i, bar_id=bar, fname=p["fname"], lname=p["lname"],
                        email=f"{slug(p['fname'])}.{slug(p['lname'])}@{FIRM_DOMAIN}", phone=new_phone(),
                        enrollment_date=x["enrollment_date"], hourly_rate=rates_desc[i - 1],
                        supervisor_id=sup, _g=p["gender"], _tier=x["tier"]))
LAWYER = {l["lawyer_id"]: l for l in lawyers}
lawyer_specs = []
SPEC_OF = defaultdict(set)
for i, l in enumerate(lawyers):
    primary = SPECS[i % 5]
    for s in [primary] + R.sample([s for s in SPECS if s != primary], R.choice([0, 1, 1, 2])):
        lawyer_specs.append(dict(lawyer_id=l["lawyer_id"], specialization=s))
        SPEC_OF[l["lawyer_id"]].add(s)


def lname_of(l):
    return f"{l['fname']} {l['lname']}"


def hon(g):
    return "Sri" if g == "M" else "Smt."


# --------------------------------------------------------------------------------------
# 5. D1 Clients
# --------------------------------------------------------------------------------------
corp_ids = set(R.sample(range(1, 61), 15))
clients, client_phones = [], []
used_emails = {l["email"] for l in lawyers}
for cid in range(1, 61):
    street, city, pin = new_address()
    if cid in corp_ids:
        name = new_company()
        core = slug(re.sub(r"\s(Pvt\. Ltd\.|Private Limited|LLP|Ltd\.)$", "", name))[:26]
        email, n = f"legal@{core}.example", 2
        while email in used_emails:
            email, n = f"legal{n}@{core}.example", n + 1
        row = dict(client_id=cid, fname=name, lname="", client_type="Corporate", _g="O", _age=None, _occ=None)
    else:
        p = new_person()
        dom = R.choice(["gmail.com", "yahoo.co.in", "rediffmail.com", "outlook.com"])
        while True:
            email = f"{slug(p['fname'])}.{slug(p['lname'])}{R.randint(1, 99)}@{dom}"
            if email not in used_emails:
                break
        row = dict(client_id=cid, fname=p["fname"], lname=p["lname"], client_type="Individual",
                   _g=p["gender"], _age=R.randint(26, 72), _occ=R.choice(OCCUPATIONS))
    used_emails.add(email)
    row.update(email=email, street=street, city=city, pincode=pin, reg_date=None)
    clients.append(row)
    for _ in range(R.choice([2, 3] if cid in corp_ids else [1, 1, 2, 3])):
        client_phones.append(dict(client_id=cid, phone=new_phone()))
CLIENT = {c["client_id"]: c for c in clients}


def client_name(cl):
    return cl["fname"] if cl["client_type"] == "Corporate" else f"{cl['fname']} {cl['lname']}"


# --------------------------------------------------------------------------------------
# 6. Parties (client parties 1..60, State 61, organisations 62..76, then individuals)
# --------------------------------------------------------------------------------------
parties = []
PARTY = {}


def add_party(name, ptype, contact, g=None, age=None, occ=None, addr=None):
    pid = len(parties) + 1
    P = dict(party_id=pid, name=name, party_type=ptype, contact=contact, _g=g, _age=age, _occ=occ, _addr=addr)
    parties.append(P)
    PARTY[pid] = P
    return pid


first_phone = {}
for ph in client_phones:
    first_phone.setdefault(ph["client_id"], ph["phone"])
for cl in clients:
    add_party(client_name(cl), "Organization" if cl["client_type"] == "Corporate" else "Individual",
              first_phone[cl["client_id"]], cl["_g"], cl["_age"], cl["_occ"],
              f"{cl['street']}, {cl['city']} - {cl['pincode']}")
STATE_ID = add_party("State of Karnataka", "State",
                     "Office of the State Public Prosecutor, High Court of Karnataka, Bengaluru", "O")
ORG_IDS = []
for _ in range(15):
    s, c, pn = new_address(R.choice(["Bengaluru", "Bengaluru", "Mysuru", "Hubballi", "Mangaluru"]))
    ORG_IDS.append(add_party(new_company(["Builders and Developers", "Realty", "Housing Finance", "Constructions",
                                          "Infra Projects", "Logistics", "Steel Traders", "Agro Foods",
                                          "Softech Solutions", "Packaging", "Hospitality"]),
                             "Organization", new_phone(), "O", addr=f"{s}, {c} - {pn}"))


def fresh_person(g=None, last=None, city=None):
    p = new_person(g, last)
    s, c, pn = new_address(city if (city and R.random() < 0.7) else None)
    return add_party(p["name"], "Individual", new_phone(), p["gender"], R.randint(24, 70),
                     R.choice(OCCUPATIONS), f"{s}, {c} - {pn}")


# --------------------------------------------------------------------------------------
# 7. D2 Cases + D4 Hearings
# --------------------------------------------------------------------------------------
types = ["Civil"] * 35 + ["Criminal"] * 30 + ["Property"] * 20 + ["Family"] * 15
R.shuffle(types)
statuses = ["Closed"] * 30 + ["Open"] * 15 + ["In Progress"] * 35 + ["Adjourned"] * 20
R.shuffle(statuses)
cases = [dict(case_id=i + 1, case_type=t, status=s) for i, (t, s) in enumerate(zip(types, statuses))]
CASE = {C["case_id"]: C for C in cases}

ind_ids = [c["client_id"] for c in clients if c["client_type"] == "Individual"]
corp_list = sorted(corp_ids)
civprop = [C for C in cases if C["case_type"] in ("Civil", "Property")]
for C, cid in zip(R.sample(civprop, 15), corp_list):
    C["client_id"] = cid
rest = [C for C in cases if "client_id" not in C]
for C, cid in zip(R.sample(rest, 45), ind_ids):
    C["client_id"] = cid
for C in cases:
    if "client_id" not in C:
        if C["case_type"] in ("Family", "Criminal") or R.random() > 0.3:
            C["client_id"] = R.choice(ind_ids)
        else:
            C["client_id"] = R.choice(corp_list)

for C in cases:
    corp = CLIENT[C["client_id"]]["client_type"] == "Corporate"
    t = C["case_type"]
    if t == "Civil":
        C["matter"] = wchoice([("money_recovery", 50), ("breach_damages", 40), ("injunction", 10)] if corp else
                              [("money_recovery", 45), ("breach_damages", 30), ("injunction", 25)])
    elif t == "Property":
        C["matter"] = wchoice([("declaration_title", 40), ("eviction", 45), ("specific_performance", 15)] if corp else
                              [("declaration_title", 35), ("eviction", 25), ("partition", 25), ("specific_performance", 15)])
    elif t == "Family":
        C["matter"] = wchoice([("divorce_cruelty", 45), ("divorce_desertion", 25), ("custody", 30)])
    else:
        C["matter"] = "criminal"
        C["client_role"] = "Accused" if R.random() < 0.7 else "Complainant"

# exactly 150 parties: 60 clients + State + 15 orgs + 30 criminal + 15 family + 19 civil/property individuals + 10 witnesses
need_ind = [C for C in civprop if C["matter"] == "partition"]
others = [C for C in civprop if C["matter"] != "partition"]
R.shuffle(others)
k_ind = 19 - len(need_ind)
IND_OPP = {C["case_id"] for C in need_ind + others[:k_ind]}
org_cases = sorted(others[k_ind:], key=lambda c: c["case_id"])
R.shuffle(org_cases)
assert len(org_cases) >= 15
for i, C in enumerate(org_cases):
    C["opp_id"] = ORG_IDS[i] if i < 15 else R.choice(ORG_IDS)

PREFIX_RANGE = {"O.S.": (100, 9500), "Com.O.S.": (50, 1800), "C.C.": (500, 28000), "S.C.": (50, 1500),
                "Crl.P.": (100, 12000), "M.C.": (100, 4800), "G&WC": (20, 900), "H.R.C.": (50, 4000),
                "R.F.A.": (50, 2200), "R.S.A.": (50, 1800), "C.A.": (1000, 9999)}
LABELS = {"O.S.": ("Plaintiff", "Defendant"), "Com.O.S.": ("Plaintiff", "Defendant"),
          "R.F.A.": ("Appellant", "Respondent"), "R.S.A.": ("Appellant", "Respondent"),
          "C.A.": ("Appellant", "Respondent"), "M.C.": ("Petitioner", "Respondent"),
          "G&WC": ("Petitioner", "Respondent"), "H.R.C.": ("Petitioner", "Respondent"),
          "Crl.P.": ("Petitioner", "Respondent"), "C.C.": ("Complainant", "Accused"),
          "S.C.": ("Complainant", "Accused")}


def pick_court(C):
    t, m = C["case_type"], C["matter"]
    if t == "Family":
        return 6
    if t == "Civil":
        return wchoice([(3, 42), (4, 18), (5, 15), (2, 20), (1, 5)])
    if t == "Property":
        return wchoice([(3, 50), (4, 25), (5, 25)]) if m == "eviction" else wchoice([(3, 40), (4, 20), (5, 20), (2, 20)])
    if C["client_role"] == "Complainant":
        return wchoice([(7, 40), (8, 25), (4, 20), (5, 15)])
    return wchoice([(7, 30), (8, 20), (4, 15), (5, 10), (2, 25)])


def case_prefix(C):
    t, m, ct = C["case_type"], C["matter"], COURT[C["court_id"]]["court_type"]
    if t == "Family":
        return "G&WC" if m == "custody" else "M.C."
    if t == "Criminal":
        return {"Magistrate Court": "C.C.", "District Court": "S.C.", "High Court": "Crl.P."}[ct]
    if ct == "Supreme Court":
        return "C.A."
    if ct == "High Court":
        return "R.F.A." if t == "Civil" else "R.S.A."
    if m == "eviction":
        return "H.R.C."
    if t == "Civil" and CLIENT[C["client_id"]]["client_type"] == "Corporate" and m != "injunction":
        return "Com.O.S."
    return "O.S."


def plan_dates(status, urgent):
    while True:
        if status == "Closed":
            n = R.randint(3, 6)
            gaps = [R.randint(28, 115) for _ in range(n)]
            hi = min(REF - timedelta(days=sum(gaps) + 10), date(2026, 6, 30))
            filing = court_day(rdate(START, hi))
            d, past = filing, []
            for g in gaps:
                d = court_day(d + timedelta(days=g))
                past.append(d)
            if past[-1] <= REF - timedelta(days=5):
                return filing, past, None
            continue
        if status == "Open":
            filing, past = court_day(rdate(date(2026, 6, 15), REF - timedelta(days=14))), []
        else:
            n = R.randint(1, 4)
            ds = [REF - timedelta(days=R.randint(4, 80))]
            for _ in range(n - 1):
                ds.insert(0, ds[0] - timedelta(days=R.randint(30, 170)))
            filing = ds[0] - timedelta(days=R.randint(20, 90))
            if filing < START:
                continue
            filing, past = court_day(filing), [court_day(x) for x in ds]
        fut = REF + timedelta(days=R.randint(1, 7) if urgent else R.randint(8, 95))
        return filing, past, court_day(fut)


def final_outcome(C):
    ct = COURT[C["court_id"]]["court_type"]
    if C["case_type"] == "Criminal":
        if C["prefix"] == "Crl.P.":
            return wchoice([("Disposed", 60), ("Dismissed", 40)])
        return wchoice([("Acquitted", 40), ("Convicted", 35), ("Disposed", 25)])
    if ct in ("Supreme Court", "High Court"):
        return wchoice([("Disposed", 55), ("Dismissed", 45)])
    return wchoice([("Decreed", 45), ("Dismissed", 30), ("Disposed", 25)])


open_ids = [C["case_id"] for C in cases if C["status"] != "Closed"]
URGENT = set(R.sample(open_ids, round(0.10 * len(open_ids))))
used_case_no = set()
hearings = []
case_parties = []
PS = {"Bengaluru": ["Jayanagar", "Indiranagar", "Malleshwaram", "Basavanagudi", "Koramangala", "Whitefield",
                    "HSR Layout", "Yelahanka", "Rajajinagar", "Hebbal"],
      "Mysuru": ["Kuvempunagar", "Saraswathipuram", "Lashkar", "Vijayanagar"],
      "Dharwad": ["Dharwad Town", "Vidyagiri", "Dharwad Rural"],
      "Mangaluru": ["Kadri", "Pandeshwar", "Urwa", "Barke"]}
DISTRICT = {"Bengaluru": "Bengaluru City", "Mysuru": "Mysuru", "Dharwad": "Dharwad", "Mangaluru": "Dakshina Kannada"}
OFFENCES = {
    "cheating": (["Section 420 IPC", "Section 406 IPC"], ["Section 318 BNS", "Section 316 BNS"]),
    "theft": (["Section 381 IPC", "Section 379 IPC"], ["Section 306 BNS", "Section 303 BNS"]),
    "assault": (["Section 323 IPC", "Section 504 IPC", "Section 506 IPC", "Section 34 IPC"],
                ["Section 115 BNS", "Section 352 BNS", "Section 351 BNS", "Section 3(5) BNS"]),
    "cruelty": (["Section 498A IPC", "Section 506 IPC", "Section 4 of the Dowry Prohibition Act, 1961"],
                ["Section 85 BNS", "Section 351 BNS", "Section 4 of the Dowry Prohibition Act, 1961"]),
    "negligence": (["Section 279 IPC", "Section 304A IPC"], ["Section 281 BNS", "Section 106 BNS"]),
    "trespass": (["Section 447 IPC", "Section 427 IPC", "Section 506 IPC"],
                 ["Section 329 BNS", "Section 324 BNS", "Section 351 BNS"]),
    "forgery": (["Section 420 IPC", "Section 465 IPC", "Section 468 IPC", "Section 471 IPC"],
                ["Section 318 BNS", "Section 336 BNS", "Section 338 BNS", "Section 340 BNS"]),
}
GOODS = ["industrial packaging material", "TMT steel bars", "polished granite slabs", "processed spices",
         "precision auto components", "electrical cables and switchgear", "PVC pipes and fittings"]
SERVICES = ["housekeeping and facility management services at the Customer's premises",
            "warehousing and last-mile logistics services", "annual maintenance of HVAC systems",
            "security and manned guarding services"]
SOFTWARE = ["an inventory management system", "a hospital management software", "an e-commerce platform",
            "a payroll and HR management application"]
VENUES = ["Sri Lakshmi Venkateshwara Kalyana Mantapa", "Shubha Kalyana Mantapa", "Sri Rama Mandira Hall",
          "Gayathri Convention Hall", "Sri Manjunatha Choultry"]
HOSPITALS = ["Sanjeevini Multispeciality Hospital", "Ashraya Nursing Home", "Government District Hospital",
             "Arogya Trauma Care Centre", "Sparsha Community Hospital"]


def schedule(city, kind):
    area = R.choice(CITY_INFO.get(city, CITY_INFO["Bengaluru"])[1])
    if kind == "site":
        return (f"residential site bearing Site No. {R.randint(10, 420)}, Khata No. {R.randint(100, 2999)}/{R.randint(1, 60)}, "
                f"situated at {area}, {city}, measuring East-West {R.choice([30, 40, 50, 60])} feet and "
                f"North-South {R.choice([40, 50, 60, 80])} feet")
    if kind == "land":
        return (f"agricultural land bearing Sy. No. {R.randint(10, 300)}/{R.randint(1, 9)}, measuring "
                f"{R.randint(1, 6)} acres {R.randint(0, 39)} guntas, situated at {R.choice(VILLAGES)} Village")
    if kind == "shop":
        return (f"commercial premises bearing Shop No. {R.randint(1, 40)}, ground floor, "
                f"{R.choice(['Ganesh', 'Krishna', 'Shanthi', 'Mahalakshmi', 'Navarang'])} Complex, {area}, {city}")
    return (f"residential house bearing Municipal No. {R.randint(10, 999)}, {area}, {city}, "
            f"with a built-up area of about {R.randrange(900, 3200, 50)} square feet")


def gen_facts(C):
    f = {"rate": R.choice([9, 12, 15, 18])}
    fd, m, city = C["filing_date"], C["matter"], C["city"]
    f["notice_date"] = fd - timedelta(days=R.randint(25, 120))
    if m in ("money_recovery", "breach_damages"):
        both_ind = all(PARTY[x]["party_type"] == "Individual" for x in (C["P_id"], C["R_id"]))
        cdate = fd - timedelta(days=R.randint(320, 1100))
        if m == "money_recovery":
            if both_ind:
                kind, rp, rr, scope = "Loan Agreement", "Lender", "Borrower", "advance a hand loan to the Borrower"
                value = R.randrange(300000, 4000001, 50000)
            else:
                kind, rp, rr, tmpl = R.choice([
                    ("Supply Agreement", "Supplier", "Purchaser", "supply {g} as per purchase orders issued from time to time"),
                    ("Service Agreement", "Service Provider", "Customer", "provide {s}"),
                    ("Software Development Agreement", "Developer", "Customer", "design, develop, deploy and maintain {w}")])
                scope = tmpl.format(g=R.choice(GOODS), s=R.choice(SERVICES), w=R.choice(SOFTWARE))
                value = R.randrange(1500000, 25000001, 100000)
            f["due"] = int(value * R.uniform(0.25, 0.7)) // 1000 * 1000
        else:
            if both_ind:
                kind, rp, rr, scope = ("Works Contract", "Owner", "Contractor",
                                       "construct a residential building on the Owner's site as per the approved plan")
                value = R.randrange(2500000, 9000001, 100000)
            else:
                kind, rp, rr, scope = R.choice([
                    ("Works Contract", "Owner", "Contractor", "construct a warehouse building with allied civil works"),
                    ("Consultancy Agreement", "Company", "Consultant", "obtain statutory approvals and project consultancy"),
                    ("Distribution Agreement", "Principal", "Distributor", "distribute the Principal's products in the territory")])
                value = R.randrange(2000000, 30000001, 100000)
            f["breach_date"] = cdate + timedelta(days=R.randint(90, (fd - cdate).days - 40))
            f["damages"] = int(value * R.uniform(0.15, 0.5)) // 1000 * 1000
        start = cdate + timedelta(days=R.randint(10, 40))
        f["contract"] = dict(kind=kind, role_p=rp, role_r=rr, scope=scope, value=value, date=cdate,
                             start=start, to=start + timedelta(days=R.randint(60, max(61, (fd - start).days - 60))),
                             end=cdate + timedelta(days=R.choice([180, 240, 270])),
                             months=R.choice([12, 18, 24, 36]), notice_days=R.choice([15, 30, 45, 60, 90]))
    elif m == "injunction":
        f["premises"] = schedule(city, "shop")
        f["interference_date"] = fd - timedelta(days=R.randint(20, 60))
        f["notice_date"] = f["interference_date"] + timedelta(days=R.randint(2, 10))
    elif m == "declaration_title":
        f["deed_date"] = fd - timedelta(days=R.randint(400, 2200))
        f["consideration"] = R.randrange(1800000, 12000001, 50000)
        f["advance"] = f["consideration"] // R.choice([5, 4, 10]) // 1000 * 1000
        f["advance_date"] = f["deed_date"] - timedelta(days=R.randint(15, 75))
        f["schedule"] = schedule(city, "site")
        f["doc_no"] = f"{city[:3].upper()}-1-{R.randint(1000, 19999)}-{f['deed_date'].year}"
        f["sro"] = R.choice(CITY_INFO.get(city, CITY_INFO["Bengaluru"])[1])
    elif m == "eviction":
        f["lease_date"] = fd - timedelta(days=R.randint(500, 1800))
        f["lease_start"] = f["lease_date"] + timedelta(days=R.randint(0, 15))
        f["commercial"] = PARTY[C["R_id"]]["party_type"] == "Organization"
        f["rent"] = R.randrange(45000, 250001, 5000) if f["commercial"] else R.randrange(12000, 60001, 1000)
        f["deposit"] = f["rent"] * R.choice([6, 10])
        f["term"] = R.choice([36, 60]) if f["commercial"] else 11
        f["arrears_from"] = fd - timedelta(days=R.randint(150, 400))
        f["arrears"] = f["rent"] * ((fd - f["arrears_from"]).days // 30)
        f["premises"] = schedule(city, "shop" if f["commercial"] else "house")
        f["notice_months"] = R.choice([1, 2, 3])
    elif m == "partition":
        f["death_date"] = fd - timedelta(days=R.randint(400, 3000))
        f["schedule"] = schedule(city, "land") + "; and " + schedule(city, "house")
        f["share"] = R.choice(["one-half", "one-third"])
    elif m == "specific_performance":
        f["agreement_date"] = fd - timedelta(days=R.randint(300, 900))
        f["price"] = R.randrange(2500000, 15000001, 50000)
        f["advance"] = f["price"] // R.choice([5, 4, 10]) // 1000 * 1000
        f["months"] = R.choice([3, 4, 6])
        f["schedule"] = schedule(city, "site")
    elif m in ("divorce_cruelty", "divorce_desertion", "custody"):
        f["marriage_date"] = fd - timedelta(days=R.randint(3 * 365, 14 * 365))
        f["venue"] = f"{R.choice(VENUES)}, {city}"
        f["sep_date"] = fd - timedelta(days=R.randint(760, 1300) if m == "divorce_desertion" else R.randint(180, 900))
        if m == "custody" or R.random() < 0.5:
            dob = fd - timedelta(days=R.randint(2 * 365, 12 * 365))
            if dob < f["marriage_date"] + timedelta(days=300):
                dob = f["marriage_date"] + timedelta(days=R.randint(300, 700))
            f["child"] = dict(g=R.choice("MF"), dob=dob, age=max(1, (fd - dob).days // 365))
        f["maintenance"] = R.randrange(10000, 60001, 2500)
    elif m == "criminal":
        sc = C["scenario"]
        fir = fd - timedelta(days=R.randint(15, 200) if C["prefix"] == "Crl.P." else R.randint(30, 330))
        f.update(scenario=sc, fir_date=fir, occ_date=fir - timedelta(days=R.randint(0, 10)),
                 fir_no=f"{R.randint(12, 480):04d}", ps=R.choice(PS[city]), district=DISTRICT[city],
                 sections=OFFENCES[sc][1 if fir >= BNS_DATE else 0],
                 occ_time=f"{R.randint(7, 22):02d}:{R.choice(['00', '15', '30', '45'])}",
                 fir_time=f"{R.randint(8, 21):02d}:{R.choice(['05', '20', '35', '50'])}",
                 amount=R.randrange(150000, 4500001, 5000), hospital=R.choice(HOSPITALS),
                 vehicle=f"KA-{R.randint(1, 70):02d}-{R.choice('ABCDEMNPZ')}{R.choice('ABCDEFGHJK')}-{R.randint(1000, 9999)}",
                 gd_no=R.randint(5, 60), distance=R.randint(1, 9), io=new_person()["name"],
                 cs_date=fd - timedelta(days=R.randint(0, 7)), schedule=schedule(city, "land"),
                 pay_date=fir - timedelta(days=R.randint(60, 300)),
                 marriage_date=fir - timedelta(days=R.randint(400, 3000)))
    return f


for C in cases:
    cl = CLIENT[C["client_id"]]
    cpid = C["client_id"]          # client party id == client id
    t = C["case_type"]
    C["court_id"] = pick_court(C)
    C["city"] = COURT[C["court_id"]]["city"] if C["court_id"] > 2 else "Bengaluru"
    if t in ("Civil", "Property"):
        if C["case_id"] in IND_OPP:
            C["opp_id"] = fresh_person(last=cl["lname"] if C["matter"] == "partition" else None, city=C["city"])
        side = "P" if (C["matter"] == "eviction" or R.random() < 0.6) else "R"
        C["P_id"], C["R_id"] = (cpid, C["opp_id"]) if side == "P" else (C["opp_id"], cpid)
    elif t == "Family":
        C["opp_id"] = fresh_person(g="F" if cl["_g"] == "M" else "M",
                                   last=cl["lname"] if R.random() < 0.7 else None, city=C["city"])
        side = "P" if R.random() < 0.6 else "R"
        C["P_id"], C["R_id"] = (cpid, C["opp_id"]) if side == "P" else (C["opp_id"], cpid)
    else:
        role = C["client_role"]
        cands = ["cheating", "theft", "assault", "negligence", "trespass", "forgery"]
        if (role == "Accused" and cl["_g"] == "M") or (role == "Complainant" and cl["_g"] == "F"):
            cands += ["cruelty", "cruelty"]
        C["scenario"] = R.choice(cands)
        if C["scenario"] == "cruelty":
            C["opp_id"] = fresh_person(g="F" if role == "Accused" else "M", last=cl["lname"], city=C["city"])
        else:
            C["opp_id"] = fresh_person(city=C["city"])
        C["acc_id"], C["comp_id"] = (cpid, C["opp_id"]) if role == "Accused" else (C["opp_id"], cpid)
    C["filing_date"], past, fut = plan_dates(C["status"], C["case_id"] in URGENT)
    C["prefix"] = case_prefix(C)
    if t == "Criminal":
        C["P_id"], C["R_id"] = (C["acc_id"], STATE_ID) if C["prefix"] == "Crl.P." else (STATE_ID, C["acc_id"])
    lo, hi = PREFIX_RANGE[C["prefix"]]
    while True:
        no = f"{C['prefix']} {R.randint(lo, hi)}/{C['filing_date'].year}"
        if no not in used_case_no:
            used_case_no.add(no)
            break
    C["court_case_no"] = no
    C["lab_p"], C["lab_r"] = LABELS[C["prefix"]]
    C["P"], C["R"] = PARTY[C["P_id"]]["name"], PARTY[C["R_id"]]["name"]
    C["title"] = f"{C['P']} vs {C['R']}"
    C["priority"] = wchoice([("Low", 5), ("Medium", 30), ("High", 45), ("Urgent", 20)] if t == "Criminal"
                            else [("Low", 25), ("Medium", 40), ("High", 25), ("Urgent", 10)])
    C["facts"] = gen_facts(C)
    C["opp_counsel"] = new_person()

    # ---- hearings
    n = len(past)
    if C["status"] == "Closed":
        purposes = (["First Hearing"] + sorted(R.choices(["Interim Order", "Evidence", "Arguments"], k=n - 3),
                                               key=STAGES.index) + ["Final Arguments", "Judgment"])
    elif n == 0:
        purposes = []
    else:
        purposes = ["First Hearing"] + sorted(R.choices(["Interim Order", "Evidence", "Arguments"], k=n - 1),
                                              key=STAGES.index)
    outcomes = []
    for pu in purposes:
        if pu == "Judgment":
            o = final_outcome(C)
        elif pu == "Final Arguments":
            o = "Order Reserved"
        elif pu == "Interim Order":
            o = "Interim Relief Granted" if R.random() < 0.6 else "Adjourned"
        elif pu == "First Hearing":
            o = "Interim Relief Granted" if R.random() < 0.15 else "Adjourned"
        elif pu == "Arguments":
            o = "Order Reserved" if R.random() < 0.15 else "Adjourned"
        else:
            o = "Adjourned"
        outcomes.append(o)
    if C["status"] == "Adjourned":
        outcomes[-1] = "Adjourned"
    elif C["status"] == "In Progress":
        outcomes[-1] = "Interim Relief Granted" if purposes[-1] in ("First Hearing", "Interim Order") else "Order Reserved"
    dates = past + ([fut] if fut else [])
    if fut:
        if not purposes:
            purposes.append("First Hearing")
        else:
            li = STAGES.index(purposes[-1])
            purposes.append(R.choice([s for s in STAGES[1:5] if STAGES.index(s) > li] or ["Final Arguments"]))
        outcomes.append(None)
    jids = COURT_JUDGES[C["court_id"]][:]
    R.shuffle(jids)
    C["hearings"] = []
    for i, d in enumerate(dates):
        H = dict(case_id=C["case_id"], hearing_no=i + 1, hearing_date=d, purpose=purposes[i], outcome=outcomes[i],
                 next_date=dates[i + 1] if i + 1 < len(dates) else None,
                 judge_id=jids[0] if R.random() < 0.85 else jids[1])
        C["hearings"].append(H)
        hearings.append(H)
    C["closing_date"] = past[-1] if C["status"] == "Closed" else None
    # ---- case parties
    if t == "Criminal":
        case_parties.append(dict(case_id=C["case_id"], party_id=C["acc_id"], party_role="Accused", engagement_date=C["filing_date"]))
        case_parties.append(dict(case_id=C["case_id"], party_id=C["comp_id"], party_role="Complainant", engagement_date=C["filing_date"]))
        case_parties.append(dict(case_id=C["case_id"], party_id=STATE_ID,
                                 party_role="Respondent" if C["prefix"] == "Crl.P." else "Complainant",
                                 engagement_date=C["filing_date"]))
    else:
        case_parties.append(dict(case_id=C["case_id"], party_id=C["P_id"], party_role="Petitioner", engagement_date=C["filing_date"]))
        case_parties.append(dict(case_id=C["case_id"], party_id=C["R_id"], party_role="Respondent", engagement_date=C["filing_date"]))
    C["witnesses"] = []

# witnesses (fill to exactly 150 parties)
wit_cands = [C for C in cases if sum(1 for h in C["hearings"] if h["hearing_date"] <= REF) >= 2]
for C in sorted(R.sample(wit_cands, 150 - len(parties)), key=lambda c: c["case_id"]):
    pid = fresh_person(city=C["city"])
    pastH = [h for h in C["hearings"] if h["hearing_date"] <= REF]
    case_parties.append(dict(case_id=C["case_id"], party_id=pid, party_role="Witness",
                             engagement_date=R.choice(pastH[1:])["hearing_date"]))
    C["witnesses"].append(pid)

# client reg_date <= first filing
first_filing = defaultdict(lambda: REF)
for C in cases:
    first_filing[C["client_id"]] = min(first_filing[C["client_id"]], C["filing_date"])
for cl in clients:
    cl["reg_date"] = max(START, first_filing[cl["client_id"]] - timedelta(days=R.randint(0, 45)))

# --------------------------------------------------------------------------------------
# 8. Case assignments (one Lead, 0-2 Associates)
# --------------------------------------------------------------------------------------
assignments = []
ASSIGNED = defaultdict(dict)    # case_id -> {lawyer_id: assigned_date}
for C in cases:
    end = C["closing_date"] or REF
    match = [l["lawyer_id"] for l in lawyers if C["case_type"] in SPEC_OF[l["lawyer_id"]]]
    nonmatch = [l["lawyer_id"] for l in lawyers if l["lawyer_id"] not in match]
    lead = R.choice(match) if R.random() < 0.92 else R.choice(nonmatch)
    ld = min(C["filing_date"] + timedelta(days=R.randint(0, 4)), end)
    assignments.append(dict(case_id=C["case_id"], lawyer_id=lead, role="Lead", assigned_date=ld))
    ASSIGNED[C["case_id"]][lead] = ld
    C["lead"] = lead
    pool = [l["lawyer_id"] for l in lawyers if l["lawyer_id"] != lead]
    for a in R.sample(pool, wchoice([(0, 35), (1, 45), (2, 20)])):
        ad = min(C["filing_date"] + timedelta(days=R.randint(0, 30)), end)
        assignments.append(dict(case_id=C["case_id"], lawyer_id=a, role="Associate", assigned_date=ad))
        ASSIGNED[C["case_id"]][a] = ad

# --------------------------------------------------------------------------------------
# 9. Case notes
# --------------------------------------------------------------------------------------
TOPICS = {
    "Civil": ["interest on delayed payments under Section 34 CPC", "limitation for recovery of money on running accounts",
              "liquidated damages under Section 74 of the Contract Act", "temporary injunctions in commercial disputes"],
    "Criminal": ["anticipatory bail where custodial interrogation is not required",
                 "quashing of proceedings that are essentially civil in nature",
                 "admissibility of electronic evidence and the Section 65B certificate",
                 "applicability of BNS to offences committed before 1 July 2024"],
    "Property": ["readiness and willingness in suits for specific performance", "eviction for arrears of rent",
                 "coparcenary rights of daughters after the 2005 amendment", "proof of possession through revenue records"],
    "Family": ["mental cruelty as a ground for divorce", "welfare of the child in custody disputes",
               "quantum of interim maintenance", "desertion and the animus deserendi requirement"],
}
STRATEGY = {
    "Civil": ["Push for an early trial date and oppose any further adjournment; consider an application for summary judgment.",
              "Explore settlement through court-annexed mediation but insist on a secured payment schedule.",
              "Prepare a detailed statement of accounts reconciled with the GST returns to rebut the defence of part payment."],
    "Criminal": ["Focus cross-examination on delay in lodging the FIR and contradictions with the 161 statements.",
                 "File an application for discharge before charges are framed; keep the quashing petition as a fallback.",
                 "Secure CCTV footage and call detail records early; send a preservation request to the service provider."],
    "Property": ["Obtain certified copies of the RTC and mutation extracts for the last 30 years to establish possession.",
                 "Seek appointment of a court commissioner for local inspection of the schedule property.",
                 "Insist on deposit of admitted arrears of rent before the respondent is heard on merits."],
    "Family": ["Keep the door open for mediation; prepare an alternative prayer for mutual consent divorce.",
               "Collect school records and medical reports of the child to support the custody claim.",
               "File the income and asset affidavit early to strengthen the interim maintenance application."],
}
OUTCOME_PHRASE = {
    "Adjourned": "the matter was adjourned at the request of the other side",
    "Order Reserved": "arguments were heard and orders were reserved",
    "Interim Relief Granted": "the Court granted interim relief in our favour",
    "Disposed": "the matter was disposed of", "Dismissed": "the matter was dismissed",
    "Decreed": "the suit was decreed", "Acquitted": "the accused was acquitted", "Convicted": "the accused was convicted",
}
notes = []
for C in cases:
    end = C["closing_date"] or REF
    cname = PARTY[C["client_id"]]["name"]
    for _ in range(wchoice([(1, 15), (2, 35), (3, 35), (4, 15)])):
        lid = C["lead"] if R.random() < 0.6 else R.choice(sorted(ASSIGNED[C["case_id"]]))
        start = ASSIGNED[C["case_id"]][lid]
        ntype = wchoice([("Research", 25), ("Client Meeting", 25), ("Strategy", 20), ("Court Update", 30)])
        hs = [h for h in C["hearings"] if start <= h["hearing_date"] <= end and h["outcome"]]
        if ntype == "Court Update" and not hs:
            ntype = "Strategy"
        t = C["case_type"]
        if ntype == "Court Update":
            h = R.choice(hs)
            created = min(h["hearing_date"] + timedelta(days=R.randint(0, 2)), end)
            txt = (f"{C['court_case_no']} called on {h['hearing_date'].isoformat()} before "
                   f"{JUDGE[h['judge_id']]['name']} for {h['purpose'].lower()}; {OUTCOME_PHRASE[h['outcome']]}.")
            if h["next_date"]:
                txt += f" Next date fixed as {h['next_date'].isoformat()}; client informed."
        else:
            created = rdate(start, end)
            if ntype == "Research":
                txt = (f"Researched {R.choice(TOPICS[t])}. Found two recent Karnataka High Court rulings that support our stand; "
                       f"summary memo saved to the case folder.")
            elif ntype == "Client Meeting":
                txt = R.choice([
                    f"Met {cname} at chambers to explain the present stage of the matter and the likely timeline. "
                    f"Client agreed to produce the original documents before the next date.",
                    f"Video call with {cname}; updated the chronology of events and collected bank statements. "
                    f"Client is open to settlement only on reasonable terms.",
                    f"Meeting with {cname} to prepare for evidence; walked through the likely questions in cross-examination."])
            else:
                txt = R.choice(STRATEGY[t])
        notes.append(dict(case_id=C["case_id"], lawyer_id=lid, note_type=ntype, content=txt, created_on=created))
notes.sort(key=lambda n: (n["created_on"], n["case_id"]))
for i, n in enumerate(notes, 1):
    n["note_id"] = i

# --------------------------------------------------------------------------------------
# 10. D6 + D7 Documents (with D8 gold annotations)
# --------------------------------------------------------------------------------------
DATE_RE_NUM = re.compile(r"\b(\d{2})[-.](\d{2})[-.](\d{4})\b")
DATE_RE_LONG = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th) (" + "|".join(MONTHS) + r") (\d{4})\b")
CITE_RE = re.compile(r"\(\d{4}\) \d{1,2} SCC \d{1,4}")


class DocText:
    """Collects every annotated entity as the text is written, so gold == text by construction."""

    def __init__(self, style):
        self.style = style
        self.dates, self.parties, self.sections, self.citations, self.clauses = [], [], [], [], []
        self.deadline = None

    def d(self, dt, style=None):
        s = fmt_date(dt, style or self.style)
        self.dates.append((dt, s))
        return s

    def p(self, name):
        if name not in self.parties:
            self.parties.append(name)
        return name

    def s(self, sec):
        if sec not in self.sections:
            self.sections.append(sec)
        return sec

    def ss(self, secs):
        secs = [self.s(x) for x in secs]
        return secs[0] if len(secs) == 1 else ", ".join(secs[:-1]) + " and " + secs[-1]

    def cite(self):
        while True:
            c = f"({R.randint(1996, 2024)}) {R.randint(1, 14)} SCC {R.randint(10, 990)}"
            if c not in self.citations:
                break
        self.citations.append(c)
        names = []
        for _ in range(2):
            if R.random() < 0.25:
                names.append(R.choice(["State of Kerala", "State of Maharashtra", "Union of India",
                                       "State of Tamil Nadu", "State of Gujarat"]))
            else:
                while True:
                    nm = f"{R.choice(KN_MALE + KN_FEMALE)} {R.choice(KN_LAST)}"
                    if nm.lower() not in used_names:
                        break
                names.append(nm)
        if names[0] == names[1]:
            names[1] = "Union of India" if names[0] != "Union of India" else "State of Kerala"
        return f"{names[0]} v. {names[1]}, {c}"

    def clause(self, name):
        if name not in self.clauses:
            self.clauses.append(name)
        return name.upper()


def pr(g):
    return {"M": ("he", "his", "him"), "F": ("she", "her", "her")}.get(g, ("it", "its", "it"))


def pdesc(ctx, P):
    nm = ctx.p(P["name"])
    if P["party_type"] == "State":
        return f"{nm}, represented by the State Public Prosecutor"
    if P["party_type"] == "Organization":
        act = "the Limited Liability Partnership Act, 2008" if "LLP" in nm else "the Companies Act, 2013"
        return f"{nm}, incorporated under {act}, having its registered office at {P['_addr']}, represented by its Authorised Signatory"
    return f"{nm}, aged about {P['_age']} years, {P['_occ']}, residing at {P['_addr']}"


def counsel(C, pid):
    """Counsel appearing for party pid."""
    if pid == C["client_id"]:
        l = LAWYER[C["lead"]]
        return f"{hon(l['_g'])} {lname_of(l)}, Advocate"
    oc = C["opp_counsel"]
    if pid == STATE_ID:
        return f"{hon(oc['gender'])} {oc['name']}, Public Prosecutor"
    return f"{hon(oc['gender'])} {oc['name']}, Advocate"


def judge_line(J):
    ct = COURT[J["court_id"]]["court_type"]
    if ct in ("Supreme Court", "High Court"):
        return f"THE HON'BLE {'MR.' if J['_g'] == 'M' else 'MRS.'} JUSTICE {J['name'].upper()}"
    return f"{hon(J['_g'])} {J['name']}, B.A., LL.B., {J['designation']}"


SC_SUMMARY = {
    "cheating": lambda a, g: f"the accused induced the complainant to part with a large sum of money on the false promise of securing a residential site and thereafter failed to return the money",
    "theft": lambda a, g: f"the accused, who was employed by the complainant, removed cash and valuables from the locker of the complainant's establishment",
    "assault": lambda a, g: f"the accused picked up a quarrel with the complainant over parking of vehicles, abused and assaulted the complainant with a wooden stick and criminally intimidated the complainant",
    "cruelty": lambda a, g: f"the accused subjected the complainant, his wife, to cruelty and harassment in connection with demands for additional dowry",
    "negligence": lambda a, g: f"the accused drove a car in a rash and negligent manner and dashed against a two-wheeler, causing the death of the rider",
    "trespass": lambda a, g: f"the accused unlawfully entered the agricultural land of the complainant, damaged the fencing and saplings and threatened the complainant",
    "forgery": lambda a, g: f"the accused fabricated a General Power of Attorney by forging the signature of the complainant and used it as genuine to receive money from a prospective purchaser",
}

PROPS = {
    "civil": ["the burden of proving payment of an admitted liability lies squarely on the party who pleads such payment",
              "a party cannot approbate and reprobate by accepting the benefits of a contract while repudiating its burdens",
              "interest on commercial transactions must be reasonable and commensurate with prevailing bank rates",
              "a temporary injunction can be granted only when a prima facie case, balance of convenience and irreparable injury are all established"],
    "property": ["a registered sale deed carries a presumption of due execution which can be displaced only by cogent evidence",
                 "revenue entries are maintained for fiscal purposes and do not by themselves confer title",
                 "in a suit for specific performance the plaintiff must plead and prove continuous readiness and willingness",
                 "a landlord is the best judge of his bona fide requirement and the court cannot dictate how he should use his premises"],
    "family": ["mental cruelty must be of such a nature that the aggrieved spouse cannot reasonably be expected to live with the other spouse",
               "the welfare of the child is the paramount consideration and overrides the competing claims of the parents",
               "desertion requires both the factum of separation and the intention to bring cohabitation permanently to an end",
               "matrimonial disputes must be decided on the totality of the evidence and not on isolated incidents"],
    "criminal": ["suspicion, however strong, cannot take the place of proof beyond reasonable doubt",
                 "the evidence of an injured witness carries great weight and cannot be discarded on minor contradictions",
                 "where a dispute is essentially civil in nature, the criminal process cannot be used as a tool for recovery",
                 "the inherent power of the High Court must be exercised sparingly and only to prevent abuse of the process of court"],
}


def story(C, ctx):
    """Third-person narrative of the dispute (role labels), shared by judgments, orders, affidavits, petitions."""
    f, m = C["facts"], C["matter"]
    tp, tr = f"the {C['lab_p'].lower()}", f"the {C['lab_r'].lower()}"
    S = {}
    if m in ("money_recovery", "breach_damages"):
        k = f["contract"]
        if m == "money_recovery" and k["kind"] == "Loan Agreement":
            S["facts"] = [
                f"The case of {tp} is that {tr} approached {tp} for a hand loan to meet urgent family and business commitments. "
                f"Believing the assurances of {tr}, {tp} advanced a sum of {money_words(k['value'])} under a Loan Agreement dated "
                f"{ctx.d(k['date'])}, repayable with interest at {f['rate']}% per annum on or before {ctx.d(k['end'])}.",
                f"It is averred that {tr} paid interest for a few months and thereafter committed default. A sum of "
                f"{money_words(f['due'])}, inclusive of interest, remains outstanding. A legal notice dated {ctx.d(f['notice_date'])} "
                f"was issued demanding repayment, but {tr} neither paid the amount nor sent any reply."]
            S["defence"] = (f"{cap(tr)} admitted the signature on the Loan Agreement but contended that the loan was repaid in cash, "
                            f"that the document was obtained as a blank signed paper and that the rate of interest claimed is usurious.")
        elif m == "money_recovery":
            S["facts"] = [
                f"The case of {tp} is that {tp} and {tr} entered into a {k['kind']} dated {ctx.d(k['date'])}, whereby {tp} agreed to "
                f"{k['scope']} for a total consideration of {money_words(k['value'])}. Between {ctx.d(k['start'])} and {ctx.d(k['to'])}, "
                f"{tp} performed its obligations and raised tax invoices, which were received by {tr} without any protest.",
                f"Though {tr} made part payments, a sum of {money_words(f['due'])} remains due. A legal notice dated "
                f"{ctx.d(f['notice_date'])} was issued calling upon {tr} to clear the dues, but {tr} failed to comply."]
            S["defence"] = (f"{cap(tr)} admitted the agreement but contended that the performance was deficient and delayed, that it "
                            f"suffered losses on that account and was entitled to withhold payment, and that the claim is barred by limitation.")
        else:
            S["facts"] = [
                f"The case of {tp} is that {tp} and {tr} entered into a {k['kind']} dated {ctx.d(k['date'])}, under which {tr} agreed to "
                f"{k['scope']} for a consideration of {money_words(k['value'])}, time being of the essence of the contract.",
                f"According to {tp}, on {ctx.d(f['breach_date'])} {tr} abandoned the work midway and refused to perform the remaining "
                f"obligations despite repeated requests, causing {tp} loss of business and reputation, quantified at "
                f"{money_words(f['damages'])}. A legal notice dated {ctx.d(f['notice_date'])} calling upon {tr} to compensate "
                f"the loss went unheeded."]
            S["defence"] = (f"{cap(tr)} denied any breach and contended that {tp} failed to release the stage payments in time and "
                            f"made unauthorised changes in the scope of work, which made further performance impossible.")
        S["issues"] = [f"Whether {tp} proves that {tr} committed breach of the {k['kind']}?",
                       f"Whether {tp} is entitled to the amount claimed with interest?",
                       f"Whether the claim is barred by limitation?"]
        S["provision"] = ([ctx.s("Section 73 of the Indian Contract Act, 1872")] +
                          ([ctx.s("Section 12A of the Commercial Courts Act, 2015")] if C["prefix"] == "Com.O.S." else []))
        amt = f["due"] if m == "money_recovery" else f["damages"]
        S["relief"] = f"recovery of {money(amt)} with interest"
        S["topic"] = "civil"
        S["direction"] = lambda N, dl: (f"{cap(tr)} shall pay to {tp} a sum of {money(amt)} together with interest at "
                                        f"{f['rate']}% per annum from the date of institution till realisation, within {N} days "
                                        f"from today, i.e., on or before {dl}.")
    elif m == "injunction":
        S["facts"] = [
            f"The case of {tp} is that {tp} is in lawful possession and enjoyment of the suit schedule property, namely the "
            f"{f['premises']}, and has been carrying on business therein for several years.",
            f"On {ctx.d(f['interference_date'])}, {tr} along with some persons attempted to forcibly dispossess {tp} by putting up "
            f"a barricade obstructing the entrance. A legal notice dated {ctx.d(f['notice_date'])} was issued calling upon {tr} "
            f"to desist from such acts, but the interference continued."]
        S["defence"] = (f"{cap(tr)} contended that {tp} is only a licensee whose licence stood revoked, and that {tp} is not "
                        f"entitled to an injunction against the true owner.")
        S["issues"] = [f"Whether {tp} proves lawful possession of the suit schedule property as on the date of the suit?",
                       f"Whether {tp} proves the alleged interference by {tr}?"]
        S["provision"] = [ctx.s("Section 38 of the Specific Relief Act, 1963")]
        S["relief"] = "a decree of permanent injunction"
        S["topic"] = "civil"
        S["direction"] = lambda N, dl: (f"{cap(tr)}, its men and agents are permanently restrained from interfering with the "
                                        f"possession of {tp}; the barricade shall be removed within {N} days, i.e., on or before {dl}.")
    elif m == "declaration_title":
        S["facts"] = [
            f"It is not in dispute that the {C['lab_p' if C['P_id'] == C['client_id'] else 'lab_r'].lower()} purchased the suit "
            f"schedule property, being a {f['schedule']}, under a registered Sale Deed dated {ctx.d(f['deed_date'])} for a "
            f"consideration of {money_words(f['consideration'])}, registered as Document No. {f['doc_no']} in the office of the "
            f"Sub-Registrar, {f['sro']}.",
            f"The dispute arose when the vendor under the said deed refused to deliver vacant possession and set up a claim that "
            f"the deed was only a nominal document. A legal notice dated {ctx.d(f['notice_date'])} was exchanged between the "
            f"parties before the institution of the proceedings."]
        S["defence"] = (f"{cap(tr)} contended that the sale deed was executed only as security for a financial transaction, "
                        f"that the consideration shown therein was never paid in full and that possession was never intended to pass.")
        S["issues"] = [f"Whether the registered Sale Deed is a genuine conveyance supported by consideration?",
                       f"Whether {tp} is entitled to the declaration and consequential relief sought?"]
        S["provision"] = [ctx.s("Section 34 of the Specific Relief Act, 1963"),
                          ctx.s("Section 54 of the Transfer of Property Act, 1882")]
        S["relief"] = "declaration of title and consequential reliefs"
        S["topic"] = "property"
        S["direction"] = lambda N, dl: (f"{cap(tr)} shall deliver vacant possession of the suit schedule property within "
                                        f"{N} days, i.e., on or before {dl}.")
    elif m == "eviction":
        S["facts"] = [
            f"The case of {tp} is that {tp} is the owner of the {f['premises']}, which was let out to {tr} under a Lease "
            f"Agreement dated {ctx.d(f['lease_date'])} on a monthly rent of {money(f['rent'])} with an interest-free security "
            f"deposit of {money(f['deposit'])}.",
            f"{cap(tr)} has defaulted in payment of rent from {ctx.d(f['arrears_from'])} and arrears of {money(f['arrears'])} "
            f"have accumulated. {cap(tp)} terminated the tenancy by a notice dated {ctx.d(f['notice_date'])} under "
            f"{ctx.s('Section 106 of the Transfer of Property Act, 1882')}, but {tr} has neither paid the arrears nor vacated."]
        S["defence"] = (f"{cap(tr)} contended that the rent was tendered but refused, that the premises require major repairs "
                        f"which {tp} failed to carry out, and that the notice of termination is invalid.")
        S["issues"] = [f"Whether {tp} proves wilful default in payment of rent?",
                       f"Whether the tenancy stands validly terminated?"]
        S["provision"] = [ctx.s("Section 27 of the Karnataka Rent Act, 1999")]
        S["relief"] = "eviction of the tenant and recovery of arrears of rent"
        S["topic"] = "property"
        S["direction"] = lambda N, dl: (f"{cap(tr)} shall quit and deliver vacant possession of the schedule premises and pay "
                                        f"the arrears of {money(f['arrears'])} within {N} days, i.e., on or before {dl}.")
    elif m == "partition":
        S["facts"] = [
            f"{cap(tp)} and {tr} are siblings. The suit schedule properties, comprising {f['schedule']}, are ancestral "
            f"properties of the family. Their father died intestate on {ctx.d(f['death_date'])}.",
            f"After the death of their father, {tr} has been in exclusive management of the properties and has refused to "
            f"effect a partition by metes and bounds despite a legal notice dated {ctx.d(f['notice_date'])}."]
        S["defence"] = (f"{cap(tr)} contended that there was an earlier oral family partition and that {tp} has been paid "
                        f"money in lieu of the share.")
        S["issues"] = [f"Whether the suit schedule properties are joint family properties?",
                       f"Whether {tr} proves the earlier oral partition?", f"To what share is {tp} entitled?"]
        S["provision"] = [ctx.s("Section 6 of the Hindu Succession Act, 1956"),
                          ctx.s("Order XX Rule 18 of the Code of Civil Procedure, 1908")]
        S["relief"] = f"partition and separate possession of the {f['share']} share"
        S["topic"] = "property"
        S["direction"] = lambda N, dl: (f"{cap(tp)} is entitled to {f['share']} share in the suit schedule properties; the "
                                        f"parties shall submit their proposals for division within {N} days, i.e., on or before {dl}.")
    elif m == "specific_performance":
        S["facts"] = [
            f"The case of {tp} is that the vendor agreed to sell the {f['schedule']} under an Agreement of Sale dated "
            f"{ctx.d(f['agreement_date'])} for a total sale consideration of {money_words(f['price'])}, and received an advance "
            f"of {money(f['advance'])}; the balance was payable within {f['months']} months.",
            f"The purchaser claims to have been always ready and willing to perform the part of the contract, but the vendor "
            f"failed to obtain the required documents and to execute the sale deed despite a legal notice dated "
            f"{ctx.d(f['notice_date'])}."]
        S["defence"] = (f"{cap(tr)} contended that time was the essence of the contract, that the purchaser lacked the funds "
                        f"to pay the balance and that the agreement stood cancelled.")
        S["issues"] = [f"Whether the purchaser proves continuous readiness and willingness?",
                       f"Whether {tp} is entitled to specific performance or, alternatively, refund of the advance?"]
        S["provision"] = [ctx.s("Section 10 of the Specific Relief Act, 1963"),
                          ctx.s("Section 16(c) of the Specific Relief Act, 1963")]
        S["relief"] = "specific performance of the Agreement of Sale"
        S["topic"] = "property"
        S["direction"] = lambda N, dl: (f"On deposit of the balance consideration, {tr} shall execute and register the sale deed "
                                        f"within {N} days, i.e., on or before {dl}, failing which the Court shall execute it.")
    elif m in ("divorce_cruelty", "divorce_desertion", "custody"):
        ch = f.get("child")
        child = (f" A {'son' if ch['g'] == 'M' else 'daughter'} was born to the parties on {ctx.d(ch['dob'])}." if ch else "")
        S["facts"] = [f"The marriage between the petitioner and the respondent was solemnized on {ctx.d(f['marriage_date'])} at "
                      f"{f['venue']} as per Hindu rites and customs, and was consummated.{child}"]
        if m == "divorce_cruelty":
            S["facts"].append(f"The petitioner alleges that the respondent subjected the petitioner to mental cruelty by "
                              f"persistent humiliation in the presence of relatives, baseless allegations of infidelity and "
                              f"threats of filing false cases. The parties have been living separately since {ctx.d(f['sep_date'])}.")
            S["provision"] = [ctx.s("Section 13(1)(ia) of the Hindu Marriage Act, 1955")]
            S["relief"] = "dissolution of the marriage by a decree of divorce"
        elif m == "divorce_desertion":
            S["facts"].append(f"The petitioner alleges that the respondent left the matrimonial home on {ctx.d(f['sep_date'])} "
                              f"without any reasonable cause and has not returned despite repeated efforts at reconciliation "
                              f"made through elders of both families.")
            S["provision"] = [ctx.s("Section 13(1)(ib) of the Hindu Marriage Act, 1955")]
            S["relief"] = "dissolution of the marriage by a decree of divorce on the ground of desertion"
        else:
            S["facts"].append(f"The parties have been living separately since {ctx.d(f['sep_date'])}, and the minor child is "
                              f"presently with the respondent. The petitioner contends that the welfare of the child, including "
                              f"schooling and medical care, will be better served in the petitioner's custody.")
            S["provision"] = [ctx.s("Section 25 of the Guardians and Wards Act, 1890"),
                              ctx.s("Section 6 of the Hindu Minority and Guardianship Act, 1956")]
            S["relief"] = "permanent custody of the minor child"
        S["defence"] = ("The respondent denied the allegations, contended that it was the petitioner who was at fault, and "
                        "expressed willingness to resume cohabitation / to continue caring for the child.")
        S["issues"] = ["Whether the petitioner proves the ground pleaded in the petition?",
                       "Whether the petitioner is entitled to the relief sought?"]
        S["topic"] = "family"
        if m == "custody":
            S["direction"] = lambda N, dl: (f"The respondent shall hand over the custody of the minor child to the petitioner "
                                            f"within {N} days, i.e., on or before {dl}; the respondent shall have visitation "
                                            f"rights on alternate weekends.")
        else:
            S["direction"] = lambda N, dl: (f"The marriage stands dissolved. The respondent-husband / petitioner-husband, as the "
                                            f"case may be, shall pay permanent alimony of {money(f['maintenance'] * 36)} within "
                                            f"{N} days, i.e., on or before {dl}.")
    else:  # criminal
        comp, acc = PARTY[C["comp_id"]], PARTY[C["acc_id"]]
        S["facts"] = [
            f"The case of the prosecution is that on {ctx.d(f['occ_date'])}, {SC_SUMMARY[f['scenario']](acc, acc['_g'])}. On the "
            f"basis of the written complaint lodged by {ctx.p(comp['name'])} on {ctx.d(f['fir_date'])}, the {f['ps']} Police "
            f"registered Crime No. {f['fir_no']}/{f['fir_date'].year} against {ctx.p(acc['name'])} for offences punishable under "
            f"{ctx.ss(f['sections'])}."]
        if C["prefix"] == "Crl.P.":
            S["facts"].append("The petitioner contends that the complaint is a counterblast to a pending civil dispute between "
                              "the parties, that the allegations even if accepted in their entirety do not constitute the "
                              "offences alleged, and that continuation of the investigation would be an abuse of process.")
            S["provision"] = [ctx.s("Section 528 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if C["filing_date"] >= BNS_DATE
                                    else "Section 482 of the Code of Criminal Procedure, 1973")]
            S["relief"] = f"quashing of the proceedings in Crime No. {f['fir_no']}/{f['fir_date'].year}"
        else:
            S["facts"].append(f"After investigation, the Investigating Officer filed the charge sheet on {ctx.d(f['cs_date'])}. "
                              f"Cognizance was taken, the accused appeared and was enlarged on bail, and the charge was framed. "
                              f"The accused pleaded not guilty and claimed to be tried.")
            S["provision"] = []
            S["relief"] = ""
        S["defence"] = ("The defence of the accused is one of total denial. It is contended that the complaint was lodged "
                        "belatedly with an oblique motive and that the independent witnesses do not support the prosecution.")
        S["issues"] = [f"Whether the prosecution proves beyond reasonable doubt that the accused committed the offences "
                       f"punishable under {ctx.ss(f['sections'])}?"]
        S["topic"] = "criminal"
    return S


def doc_header(C, ctx, J=None):
    court = COURT[C["court_id"]]
    lines = [f"IN THE {court['court_name'].upper()}", "", C["court_case_no"], "",
             "BETWEEN:", pdesc(ctx, PARTY[C["P_id"]]), f"... {C['lab_p'].upper()}",
             f"(By {counsel(C, C['P_id'])})", "AND:", pdesc(ctx, PARTY[C["R_id"]]), f"... {C['lab_r'].upper()}",
             f"(By {counsel(C, C['R_id'])})"]
    if C["case_type"] == "Criminal" and C["client_role"] == "Complainant":
        l = LAWYER[C["lead"]]
        lines.append(f"({hon(l['_g'])} {lname_of(l)}, Advocate, for the de facto complainant "
                     f"{ctx.p(PARTY[C['comp_id']]['name'])})")
    return lines


def kind_word(C):
    return {"O.S.": "suit", "Com.O.S.": "commercial suit", "R.F.A.": "regular first appeal", "R.S.A.": "regular second appeal",
            "C.A.": "civil appeal", "M.C.": "petition", "G&WC": "petition", "H.R.C.": "eviction petition",
            "Crl.P.": "criminal petition", "C.C.": "case", "S.C.": "sessions case"}[C["prefix"]]


def render_judgment(C, H, ctx, deadline):
    J = JUDGE[H["judge_id"]]
    S = story(C, ctx)
    jd = H["hearing_date"]
    N = (deadline - jd).days
    bnss = jd >= BNS_DATE
    out = doc_header(C, ctx)
    out[1:1] = [f"DATED THIS THE {ctx.d(jd, 'long')}", "", f"BEFORE: {judge_line(J)}"]
    prev = [h for h in C["hearings"] if h["hearing_no"] == H["hearing_no"] - 1]
    out += ["", "JUDGMENT", ""]
    para = []
    appeal = C["prefix"] in ("R.F.A.", "R.S.A.", "C.A.")
    if C["case_type"] == "Criminal" and C["prefix"] != "Crl.P.":
        para.append(f"The Station House Officer, {C['facts']['ps']} Police Station, has filed the charge sheet against the "
                    f"accused for offences punishable under {ctx.ss(C['facts']['sections'])}.")
    else:
        prov = ", read with ".join(S["provision"]) if S["provision"] else "the relevant provisions"
        extra = ""
        if appeal:
            extra = (f" This {kind_word(C)} under "
                     f"{ctx.s({'R.F.A.': 'Section 96 of the Code of Civil Procedure, 1908', 'R.S.A.': 'Section 100 of the Code of Civil Procedure, 1908', 'C.A.': 'Article 136 of the Constitution of India'}[C['prefix']])}"
                     f" arises out of the judgment and decree of the trial court.")
        para.append(f"This {kind_word(C)} is filed under {prov} seeking {S['relief']}.{extra}")
    if prev:
        para[-1] += (f" Arguments were heard and the matter was reserved for judgment on {ctx.d(prev[0]['hearing_date'])}.")
    para += S["facts"]
    para.append(S["defence"])
    para.append("On the basis of the pleadings, the following points arise for consideration: " +
                " ".join(f"({i}) {q}" for i, q in enumerate(S["issues"], 1)))
    wit = [PARTY[w]["name"] for w in C["witnesses"]]
    if C["case_type"] == "Criminal":
        ev = (f"To prove its case, the prosecution examined PW-1 {ctx.p(PARTY[C['comp_id']]['name'])}, the complainant")
        for i, w in enumerate(wit, 2):
            ev += f", PW-{i} {ctx.p(w)}"
        ev += (f" and the Investigating Officer as PW-{len(wit) + 2}, and got marked Exs. P-1 to P-{R.randint(6, 18)}. "
               f"The statement of the accused was recorded, the accused denied the incriminating circumstances and did not lead defence evidence.")
    else:
        ev = (f"The {C['lab_p'].lower()} was examined as PW-1 and Exs. P-1 to P-{R.randint(5, 24)} were marked")
        for i, w in enumerate(wit, 2):
            ev += f"; {ctx.p(w)} was examined as PW-{i}"
        ev += (f". On the other side, DW-1 was examined and Exs. D-1 to D-{R.randint(2, 9)} were marked.")
    para.append(ev)
    pool = {"declaration_title": [0, 1], "eviction": [3, 1], "partition": [1, 0], "specific_performance": [2, 0]}
    props = ([PROPS["property"][i] for i in pool[C["matter"]]] if C["matter"] in pool
             else R.sample(PROPS[S["topic"]], 2))
    para.append(f"I have heard the learned counsel on both sides and perused the records. In {ctx.cite()}, the Hon'ble Supreme "
                f"Court held that {props[0]}. Similarly, in {ctx.cite()}, it was observed that {props[1]}.")
    o = H["outcome"]
    dl = ctx.d(deadline)
    order = []
    if C["case_type"] == "Criminal":
        if C["prefix"] == "Crl.P.":
            if o == "Disposed":
                para.append("A reading of the complaint shows that the dispute is essentially civil in nature and the ingredients "
                            "of the offences alleged are not made out. Permitting the prosecution to continue would be an abuse of process.")
                order = [f"The criminal petition is allowed and the proceedings in Crime No. {C['facts']['fir_no']}/"
                         f"{C['facts']['fir_date'].year} of {C['facts']['ps']} Police Station are quashed.",
                         f"The petitioner shall deposit costs of Rs. 10,000/- with the Karnataka State Legal Services Authority "
                         f"within {N} days, i.e., on or before {dl}."]
            else:
                para.append("The allegations disclose the ingredients of the offences alleged and require a full-fledged trial. "
                            "This is not a fit case to exercise the inherent jurisdiction at the threshold.")
                order = ["The criminal petition is dismissed. Observations made herein shall not influence the trial.",
                         f"The petitioner shall appear before the jurisdictional court within {N} days, i.e., on or before {dl}."]
        else:
            bond = "Section 481 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if bnss else "Section 437A of the Code of Criminal Procedure, 1973"
            if o == "Acquitted":
                para.append("The evidence of PW-1 is inconsistent with the earlier version in the complaint, and the independent "
                            "witnesses have not supported the prosecution. The prosecution has failed to prove the guilt of the "
                            "accused beyond reasonable doubt.")
                order = [f"The accused {ctx.p(PARTY[C['acc_id']]['name'])} is acquitted of the offences punishable under "
                         f"{ctx.ss(C['facts']['sections'])}. The bail bond of the accused stands cancelled.",
                         f"The accused shall execute a personal bond for Rs. 25,000/- under {ctx.s(bond)} within {N} days, "
                         f"i.e., on or before {dl}."]
            elif o == "Convicted":
                para.append("The evidence of the complainant is cogent, consistent and corroborated by the documents and the "
                            "evidence of the Investigating Officer. The prosecution has proved the guilt of the accused beyond reasonable doubt.")
                comp_sec = "Section 395 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if bnss else "Section 357 of the Code of Criminal Procedure, 1973"
                fine = R.choice([10000, 25000, 50000, 100000])
                order = [f"The accused {ctx.p(PARTY[C['acc_id']]['name'])} is convicted for the offences punishable under "
                         f"{ctx.ss(C['facts']['sections'])} and sentenced to undergo simple imprisonment for "
                         f"{R.choice([3, 6, 12, 18])} months and to pay a fine of {money(fine)}.",
                         f"The fine shall be paid within {N} days, i.e., on or before {dl}, in default of which the accused shall "
                         f"undergo further simple imprisonment for two months. Out of the fine amount, {money(fine * 3 // 4)} shall be "
                         f"paid to the complainant as compensation under {ctx.s(comp_sec)}."]
            else:
                cmp_sec = "Section 359 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if bnss else "Section 320 of the Code of Criminal Procedure, 1973"
                para.append(f"During the pendency of the case, the complainant and the accused filed a joint memo for compounding "
                            f"of the offences under {ctx.s(cmp_sec)}. The complainant, present in person, confirmed the settlement.")
                order = ["The offences are permitted to be compounded and the accused is acquitted.",
                         f"The accused shall pay the agreed compensation of {money(R.randrange(50000, 500001, 10000))} to the "
                         f"complainant within {N} days, i.e., on or before {dl}."]
    else:
        if o == "Decreed":
            para.append(f"On a careful appreciation of the oral and documentary evidence, I find that the {C['lab_p'].lower()} "
                        f"has proved the case by a preponderance of probabilities. The points are answered accordingly.")
            verb = "decreed" if "suit" in kind_word(C) else "allowed"
            order = [f"The {kind_word(C)} is {verb} with costs.", S["direction"](N, dl), "Draw decree accordingly."]
        elif o == "Dismissed":
            para.append(f"The {C['lab_p'].lower()} has failed to discharge the burden of proof, and the material on record does "
                        f"not support the case pleaded. The points are answered in the negative.")
            order = [f"The {kind_word(C)} is dismissed. Interim orders, if any, stand vacated.",
                     f"The office shall return the original documents to the parties on proper acknowledgment within {N} days, "
                     f"i.e., on or before {dl}."]
        else:
            if appeal:
                para.append("Having regard to the evidence on record, the findings of the trial court require modification "
                            "to the extent indicated below.")
                order = [f"The {kind_word(C)} is disposed of, and the judgment and decree under appeal are modified accordingly.",
                         S["direction"](N, dl)]
            else:
                para.append("During the pendency of the proceedings, the parties settled the dispute before the court-annexed "
                            "mediation centre and filed a compromise petition, which is lawful and is accepted.")
                order = [f"The {kind_word(C)} is disposed of in terms of the compromise, which shall form part of the decree.",
                         f"The parties shall comply with the terms of settlement within {N} days, i.e., on or before {dl}."]
    out += [f"{i}. {p}" for i, p in enumerate(para, 1)]
    out += ["", "ORDER"] + [f"({chr(97 + i)}) {x}" for i, x in enumerate(order)]
    out += ["", f"Pronounced in open court on {ctx.d(jd)}.", "", "Sd/-", f"({J['name']})", J["designation"]]
    return out


def render_order(C, H, ctx, deadline):
    J = JUDGE[H["judge_id"]]
    od = H["hearing_date"]
    N = (deadline - od).days
    dl = ctx.d(deadline)
    out = doc_header(C, ctx)
    out[1:1] = [f"ORDER DATED {ctx.d(od)}", "", f"CORAM: {judge_line(J)}"]
    t, m, f = C["case_type"], C["matter"], C["facts"]
    tp, tr = f"the {C['lab_p'].lower()}", f"the {C['lab_r'].lower()}"
    S = story(C, ctx)
    body = [S["facts"][0]]
    if t == "Criminal":
        acc = PARTY[C["acc_id"]]["name"]
        bnss = od >= BNS_DATE
        sec = ("Section 483 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if bnss else "Section 439 of the Code of Criminal Procedure, 1973")
        if COURT[C["court_id"]]["court_type"] == "Magistrate Court":
            sec = ("Section 480 of the Bharatiya Nagarik Suraksha Sanhita, 2023" if bnss else "Section 437 of the Code of Criminal Procedure, 1973")
        body.append(f"This application is filed by the accused {ctx.p(acc)} under {ctx.s(sec)} seeking to be enlarged on bail. "
                    f"Learned counsel for the accused submits that the investigation is substantially complete, that the accused "
                    f"has deep roots in society and will abide by any conditions imposed. The prosecution opposes the application.")
        body.append(f"In {ctx.cite()}, it was held that bail is the rule and jail the exception, and that the gravity of the "
                    f"offence alone cannot be a ground to deny bail when the presence of the accused can otherwise be secured.")
        ops = [f"The application is allowed. The accused {ctx.p(acc)} shall be released on bail on executing a personal bond for "
               f"Rs. 1,00,000/- with two sureties for the like sum, within {N} days, i.e., on or before {dl}.",
               "The accused shall not tamper with the prosecution evidence, shall appear before the Investigating Officer as and "
               "when required, and shall not leave the jurisdiction without prior permission."]
    elif t == "Family":
        if m == "custody":
            sec = "Section 12 of the Guardians and Wards Act, 1890"
            body.append(f"The petitioner has filed an interlocutory application under {ctx.s(sec)} seeking interim custody "
                        f"or, in the alternative, visitation rights pending disposal of the main petition.")
            ops = [f"Pending disposal of the petition, the petitioner shall have visitation rights on every Saturday and Sunday "
                   f"between 10 a.m. and 5 p.m. The first such visit shall be facilitated within {N} days, i.e., on or before {dl}."]
        else:
            sec = "Section 24 of the Hindu Marriage Act, 1955"
            body.append(f"The application under {ctx.s(sec)} seeks interim maintenance and litigation expenses pending disposal "
                        f"of the petition. The applicant has no independent income while the other spouse is gainfully employed.")
            ops = [f"The application is allowed in part. Interim maintenance of {money(f['maintenance'])} per month is awarded from "
                   f"the date of the application, together with litigation expenses of Rs. 25,000/-.",
                   f"Arrears of interim maintenance shall be paid within {N} days, i.e., on or before {dl}."]
        body.append(f"In {ctx.cite()}, the Hon'ble Supreme Court laid down that {R.choice(PROPS['family'])}.")
    else:
        if m == "eviction":
            sec = "Section 151 of the Code of Civil Procedure, 1908"
            body.append(f"The petitioner has filed I.A. No. {R.randint(1, 4)} under {ctx.s(sec)} seeking a direction to "
                        f"{tr} to deposit the admitted arrears of rent. {cap(tr)} has not seriously disputed the quantum of rent.")
            ops = [f"{cap(tr)} is directed to deposit arrears of rent of {money(f['arrears'])} before this Court within {N} "
                   f"days, i.e., on or before {dl}, and to continue paying the monthly rent of {money(f['rent'])} regularly."]
        else:
            sec = "Order XXXIX Rules 1 and 2 of the Code of Civil Procedure, 1908"
            body.append(f"I.A. No. {R.randint(1, 4)} is filed under {ctx.s(sec)} seeking temporary injunction pending disposal "
                        f"of the {kind_word(C)}. {cap(tp)} has produced documents which, prima facie, support the claim.")
            ops = [f"The application is allowed. Till the next date of hearing, the parties shall maintain status quo regarding "
                   f"the subject matter of the {kind_word(C)}, and {tr} shall not create any third-party interest.",
                   f"{cap(tp)} shall comply with {ctx.s('Order XXXIX Rule 3 of the Code of Civil Procedure, 1908')} and file an "
                   f"affidavit of compliance within {N} days, i.e., on or before {dl}."]
        body.append(f"In {ctx.cite()}, it was held that {R.choice(PROPS['civil'][3:] + PROPS['property'][:1])}. "
                    f"The balance of convenience lies in favour of the applicant, who is likely to suffer irreparable injury.")
    nxt = [h for h in C["hearings"] if h["hearing_no"] == H["hearing_no"] + 1][0]
    out += ["", "ORDER", ""] + [f"{i}. {p}" for i, p in enumerate(body, 1)]
    out += ["", "OPERATIVE ORDER"] + [f"({chr(97 + i)}) {x}" for i, x in enumerate(ops)]
    out += [f"({chr(97 + len(ops))}) List the matter on {ctx.d(H['next_date'])} for {nxt['purpose'].lower()}.",
            "", "Sd/-", f"({J['name']})", J["designation"]]
    return out


def fir_narrative(C, ctx):
    f, comp, acc = C["facts"], PARTY[C["comp_id"]], PARTY[C["acc_id"]]
    a = ctx.p(acc["name"])
    ah, ahis, ahim = pr(acc["_g"])
    sc = f["scenario"]
    occ = ctx.d(f["occ_date"])
    if sc == "cheating":
        return [f"I am residing at the address mentioned above. I came to know the accused {a} through a common acquaintance. "
                f"The accused represented that {ah} was a real estate agent having close contacts with a developer and could secure "
                f"a residential site for me in an approved layout at a concessional price.",
                f"Believing the said representation, I paid a total sum of {money_words(f['amount'])} to the accused on "
                f"{ctx.d(f['pay_date'])}, partly through bank transfer and partly in cash in the presence of my relatives. The accused "
                f"promised to get the sale deed registered within two months.",
                f"Thereafter the accused began avoiding my calls. On {occ}, when I went to the house of the accused and demanded "
                f"return of my money, the accused abused me and threatened that I would face dire consequences if I approached "
                f"the police. I have now learnt that the accused has similarly cheated several other persons. I request that "
                f"necessary action be taken against the accused and my money be recovered."]
    if sc == "theft":
        return [f"I am running a wholesale business at the address mentioned above. The accused {a} was working with me as an "
                f"accountant for about {R.randint(6, 30)} months and had access to the office keys.",
                f"On {occ}, at about {f['occ_time']} hours, when I opened the locker, I found that cash of "
                f"{money_words(f['amount'])} and gold ornaments kept for safe custody were missing. The CCTV footage of the "
                f"office shows the accused opening the locker with a duplicate key late in the evening.",
                f"Since that day the accused has not reported for work and {ahis} mobile phone is switched off. I suspect that "
                f"the accused has committed the theft. I request that a case be registered and the stolen property be recovered."]
    if sc == "assault":
        return [f"On {occ}, at about {f['occ_time']} hours, when I was returning home, the accused {a}, who resides in the "
                f"neighbourhood, picked up a quarrel with me over parking of vehicles in front of {ahis} house.",
                f"The accused abused me in filthy language, assaulted me with hands and a wooden stick on my head and left hand, "
                f"and threatened to kill me if I parked my vehicle there again. Two other persons accompanying the accused also "
                f"pushed me down. My neighbours rescued me.",
                f"I was treated as an outpatient at {f['hospital']} and the wound certificate has been issued. I request that "
                f"legal action be taken against the accused and the persons who accompanied {ahim}."]
    if sc == "cruelty":
        return [f"I was married to the accused {a} on {ctx.d(f['marriage_date'])} at {R.choice(VENUES)}. At the time of the "
                f"marriage my parents gave gold ornaments and cash as per the demand of the accused and his family members.",
                f"After about six months of the marriage, the accused began harassing me, demanding an additional sum of "
                f"{money_words(f['amount'])} from my parents to start a business. He used to abuse me, deny me food and "
                f"threaten to throw me out of the house.",
                f"On {occ}, at about {f['occ_time']} hours, the accused assaulted me and drove me out of the matrimonial home. "
                f"Since then I have been residing with my parents. I request that action be taken against the accused."]
    if sc == "negligence":
        return [f"My father, aged about {R.randint(48, 75)} years, was riding his scooter on the main road near the bus stand on "
                f"{occ} at about {f['occ_time']} hours.",
                f"At that time the accused {a}, driving a car bearing registration No. {f['vehicle']} at high speed in a rash and "
                f"negligent manner, dashed against my father's scooter from behind. My father fell down and sustained grievous "
                f"head injuries.",
                f"My father was shifted to {f['hospital']}, where the doctors declared him dead. The accident occurred solely due to "
                f"the rash and negligent driving of the accused. I request that action be taken against the accused."]
    if sc == "trespass":
        return [f"I am the owner in possession of the {f['schedule']}, and the revenue records stand in my name.",
                f"On {occ}, at about {f['occ_time']} hours, the accused {a} along with some labourers unlawfully entered my land, "
                f"uprooted the fencing stones and destroyed coconut saplings worth about {money(f['amount'] // 10)}.",
                f"When I questioned the accused, {ah} threatened to kill me if I came to the land again. I request that a case be "
                f"registered and protection be given to me."]
    return [f"I am the owner of the {f['schedule']}. On {occ}, when I applied for an encumbrance certificate, I learnt that a "
            f"General Power of Attorney purportedly executed by me in favour of the accused {a} had been registered.",
            f"I have never executed any such document. The signature on the said document is forged. Using the forged document, "
            f"the accused entered into an agreement with a prospective purchaser and received {money_words(f['amount'])}.",
            "I request that a case be registered against the accused for forgery and cheating and that the forged document be seized."]


def render_fir(C, ctx):
    f, comp, acc = C["facts"], PARTY[C["comp_id"]], PARTY[C["acc_id"]]
    bnss = f["fir_date"] >= BNS_DATE
    head = ctx.s("Section 173 BNSS" if bnss else "Section 154 Cr.P.C.")
    wd = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][f["occ_date"].weekday()]
    out = ["FIRST INFORMATION REPORT", f"(Under {head})", "",
           f"1. District: {f['district']}    P.S.: {f['ps']} Police Station    Year: {f['fir_date'].year}    "
           f"FIR No.: {f['fir_no']}/{f['fir_date'].year}    Date: {ctx.d(f['fir_date'])}",
           f"2. Act(s) and Section(s): {ctx.ss(f['sections'])}",
           f"3. (a) Occurrence of offence: Day: {wd}    Date: {ctx.d(f['occ_date'])}    Time: {f['occ_time']} hours",
           f"   (b) Information received at P.S.: Date: {ctx.d(f['fir_date'])}    Time: {f['fir_time']} hours",
           f"   (c) General Diary Reference: Entry No. {f['gd_no']}",
           "4. Type of information: Written",
           f"5. Place of occurrence: about {f['distance']} km from the police station, within the limits of {f['ps']} Police Station",
           f"6. Complainant / Informant: {pdesc(ctx, comp)}; Nationality: Indian",
           f"7. Details of known / suspected / unknown accused with full particulars: {pdesc(ctx, acc)}",
           "8. Reasons for delay in reporting by the complainant / informant: " +
           ("Nil" if (f["fir_date"] - f["occ_date"]).days <= 1 else "The complainant was attempting to settle the matter amicably"),
           "9. Particulars of properties stolen / involved: As per the complaint",
           f"10. Total value of property: {'Nil' if f['scenario'] in ('assault', 'negligence') else money(f['amount'])}",
           "11. Inquest report / U.D. case No., if any: Nil",
           "12. First Information contents:", ""]
    out += fir_narrative(C, ctx)
    out += ["", f"13. Action taken: Since the above information reveals commission of offences punishable under "
                f"{ctx.ss(f['sections'])}, a case is registered and taken up for investigation. A copy of the FIR is "
                f"furnished to the complainant free of cost.",
            f"Signature of Officer in charge: {f['io']}, Sub-Inspector of Police, {f['ps']} Police Station",
            "14. Signature / thumb impression of the complainant / informant",
            f"15. Date and time of despatch to the court: {ctx.d(f['fir_date'])} at {R.randint(18, 22)}:00 hours, to the "
            f"jurisdictional court"]
    return out


def render_affidavit(C, ctx, upload):
    P = PARTY[C["client_id"]]
    ad = upload - timedelta(days=R.randint(0, 2))
    if ad < C["filing_date"]:
        ad = C["filing_date"]
    S = story(C, ctx)
    out = doc_header(C, ctx)
    l = LAWYER[C["lead"]]
    label = {"Petitioner": None}.get("x")
    role = [cp["party_role"] for cp in case_parties if cp["case_id"] == C["case_id"] and cp["party_id"] == P["party_id"]][0]
    purpose = "AFFIDAVIT IN SUPPORT OF INTERLOCUTORY APPLICATION" if R.random() < 0.5 else "AFFIDAVIT EVIDENCE IN LIEU OF EXAMINATION-IN-CHIEF"
    out += ["", purpose, ""]
    if P["party_type"] == "Organization":
        dep = new_person()["name"]
        first = (f"I, {dep}, the Authorised Signatory of {ctx.p(P['name'])}, having its registered office at {P['_addr']}, "
                 f"do hereby solemnly affirm and state on oath as follows:")
        intro = f"1. I am the Authorised Signatory of the {role.lower()} company and I am well acquainted with the facts of the case."
    else:
        first = (f"I, {ctx.p(P['name'])}, aged about {P['_age']} years, {P['_occ']}, residing at {P['_addr']}, do hereby "
                 f"solemnly affirm and state on oath as follows:")
        intro = f"1. I am the {role.lower()} in the above case and I am well acquainted with the facts of the case."
    out += [first, "", intro]
    paras = S["facts"] + [S["defence"].replace("contended", "has falsely contended").replace("denied", "has falsely denied")]
    out += [f"{i}. {p}" for i, p in enumerate(paras, 2)]
    n = len(paras) + 2
    out += [f"{n}. I state that the documents produced along with this affidavit are true copies of their originals, "
            f"and I crave leave of this Court to produce the originals as and when required.",
            f"{n + 1}. I state that the averments made above are true and correct to the best of my knowledge, "
            f"information and belief, and nothing material has been concealed therefrom.",
            "", "VERIFICATION",
            f"Verified at {C['city']} on this {ctx.d(ad)} that the contents of the above affidavit are true and correct.",
            "", "DEPONENT", "", f"Identified by me: {hon(l['_g'])} {lname_of(l)}, Advocate"]
    return out


def render_petition(C, ctx):
    S = story(C, ctx)
    f = C["facts"]
    l = LAWYER[C["lead"]]
    pet_counsel = counsel(C, C["P_id"])
    out = [f"IN THE COURT OF THE PRINCIPAL JUDGE, FAMILY COURT AT {C['city'].upper()}", "",
           f"{C['court_case_no']}", "", "BETWEEN:", pdesc(ctx, PARTY[C["P_id"]]), "... PETITIONER", "AND:",
           pdesc(ctx, PARTY[C["R_id"]]), "... RESPONDENT", "",
           f"PETITION UNDER {' READ WITH '.join(S['provision'])} FOR {S['relief'].upper()}", "",
           "The petitioner above named respectfully submits as follows:"]
    paras = S["facts"] + [
        "The petitioner made sincere efforts to save the marriage. Elders of both families intervened on several occasions, "
        "but the attempts at reconciliation failed due to the adamant attitude of the respondent.",
        f"The cause of action for the petition arose on {ctx.d(f['marriage_date'])} when the marriage was solemnized, and "
        f"on {ctx.d(f['sep_date'])} when the parties began living separately, within the jurisdiction of this Hon'ble Court.",
        "There is no collusion between the petitioner and the respondent in filing this petition, and there is no "
        "unnecessary or improper delay in instituting the proceedings.",
        "The petitioner has paid the requisite court fee and undertakes to pay any deficit as may be directed by this Court."]
    out += [f"{i}. {p}" for i, p in enumerate(paras, 1)]
    out += ["", "PRAYER",
            f"Wherefore, the petitioner prays that this Hon'ble Court be pleased to grant {S['relief']}, award costs of this "
            f"petition, and grant such other reliefs as this Court deems fit in the interest of justice and equity.",
            "", f"Place: {C['city']}", f"Date: {ctx.d(C['filing_date'])}", "",
            f"Advocate for the Petitioner: {pet_counsel}", "PETITIONER", "", "VERIFICATION",
            f"I, the petitioner above named, do hereby verify that the contents of paragraphs 1 to {len(paras)} are true and "
            f"correct to the best of my knowledge and belief. Verified at {C['city']} on {ctx.d(C['filing_date'])}.",
            "", "PETITIONER"]
    return out


CLAUSE_TEXT = {
    "Payment Terms": lambda a, b, x: (f"The {b} shall pay the amounts due under this Agreement within thirty days of receipt of a "
                                      f"valid tax invoice from the {a}. Delayed payments shall carry interest at {x['rate']}% per annum. "
                                      f"Goods and Services Tax shall be payable in addition at the applicable rates."),
    "Termination": lambda a, b, x: (f"Either party may terminate this Agreement by giving not less than {x['notice_days']} days' prior "
                                    f"written notice to the other. Either party may terminate forthwith if the other commits a "
                                    f"material breach which remains uncured fifteen days after written notice of such breach."),
    "Indemnity": lambda a, b, x: (f"Each party shall indemnify and keep indemnified the other against all losses, claims, damages and "
                                  f"expenses arising out of any breach of its representations or obligations, or any negligent act "
                                  f"or omission of its employees or agents."),
    "Arbitration": lambda a, b, x: ("Any dispute arising out of or in connection with this Agreement shall be referred to a sole "
                                    "arbitrator appointed by mutual consent under the Arbitration and Conciliation Act, 1996. The seat "
                                    "and venue of arbitration shall be Bengaluru and the language shall be English."),
    "Governing Law": lambda a, b, x: (f"This Agreement shall be governed by and construed in accordance with the laws of India, and "
                                      f"{'subject to the arbitration clause, ' if x.get('arb', True) else ''}the courts at {x['city']} shall have exclusive jurisdiction."),
    "Confidentiality": lambda a, b, x: ("Each party shall keep confidential all commercial, technical and financial information "
                                        "received from the other and shall not disclose it to any third party without prior written "
                                        "consent. This obligation shall survive termination for a period of three years."),
}


def clause_block(ctx, names, start, a, b, x):
    x["arb"] = "Arbitration" in names
    out = []
    for i, nm in enumerate(names, start):
        out.append(f"{i}. {ctx.clause(nm)}")
        out.append(CLAUSE_TEXT[nm](a, b, x))
    return out


def render_contract(C, ctx):
    f = C["facts"]
    k = f["contract"]
    P, Rr = PARTY[C["P_id"]], PARTY[C["R_id"]]
    rp, rr = k["role_p"], k["role_r"]
    x = dict(rate=f["rate"], notice_days=k["notice_days"], city=C["city"])
    if k["role_p"] in ("Owner", "Company", "Principal"):   # P pays R
        payer, payee = rp, rr
    else:
        payer, payee = rr, rp
    out = [k["kind"].upper(), "",
           f"This {k['kind']} (the \"Agreement\") is made and executed at {C['city']} on this {ctx.d(k['date'], 'long')} "
           f"(the \"Effective Date\")", "", "BY AND BETWEEN:",
           f"{pdesc(ctx, P)} (hereinafter referred to as the \"{rp}\", which expression shall, unless repugnant to the context, "
           f"include its successors and permitted assigns) of the ONE PART;", "AND",
           f"{pdesc(ctx, Rr)} (hereinafter referred to as the \"{rr}\", which expression shall include its successors and "
           f"permitted assigns) of the OTHER PART.", "",
           f"WHEREAS the {rp} and the {rr} have agreed that the {rp if rp in ('Supplier', 'Service Provider', 'Developer', 'Lender') else rr} "
           f"shall {k['scope']} on the terms and conditions set out below;",
           "NOW THIS AGREEMENT WITNESSETH AS FOLLOWS:", "",
           "1. SCOPE AND TERM",
           f"The scope of this Agreement is to {k['scope']}. This Agreement shall remain in force for a period of {k['months']} "
           f"months from the Effective Date unless terminated earlier in accordance with its terms.",
           "2. CONSIDERATION",
           f"The total consideration under this Agreement is {money_words(k['value'])}, exclusive of applicable taxes."]
    if k["kind"] == "Loan Agreement":
        out[-1] = (f"The Lender has advanced to the Borrower a sum of {money_words(k['value'])}, which the Borrower acknowledges, "
                   f"and the Borrower shall repay it with interest at {f['rate']}% per annum on or before {ctx.d(k['end'])}.")
    names = ["Payment Terms"] + R.sample([c for c in CLAUSES if c != "Payment Terms"], R.randint(3, 5))
    out += clause_block(ctx, names, 3, payee, payer, x)
    n = 3 + len(names)
    out += [f"{n}. NOTICES",
            f"All notices under this Agreement shall be in writing and sent by registered post or e-mail to the addresses "
            f"stated above. A party alleging breach shall give the other party not less than {k['notice_days']} days' notice "
            f"to remedy the same before initiating any proceedings.",
            f"{n + 1}. ENTIRE AGREEMENT",
            "This Agreement constitutes the entire understanding between the parties and supersedes all prior discussions. "
            "No amendment shall be valid unless made in writing and signed by both parties.", "",
            "IN WITNESS WHEREOF the parties have signed this Agreement on the day, month and year first above written.", "",
            f"For and on behalf of {P['name']}", f"({rp})", "", f"For and on behalf of {Rr['name']}", f"({rr})", "",
            "WITNESSES:", "1. ____________________", "2. ____________________"]
    return out


def render_sale_deed(C, ctx):
    f = C["facts"]
    buyer = PARTY[C["client_id"]]
    vendor = PARTY[C["R_id"] if C["P_id"] == C["client_id"] else C["P_id"]]
    bal = f["consideration"] - f["advance"]
    x = dict(rate=f["rate"], notice_days=30, city=C["city"])
    out = ["DEED OF ABSOLUTE SALE", "",
           f"This Deed of Absolute Sale is made and executed at {C['city']} on this {ctx.d(f['deed_date'], 'long')}", "",
           "BY:", f"{pdesc(ctx, vendor)}, hereinafter called the \"VENDOR\";", "",
           "IN FAVOUR OF:", f"{pdesc(ctx, buyer)}, hereinafter called the \"PURCHASER\".", "",
           "WHEREAS the Vendor is the absolute owner in possession of the property more fully described in the Schedule "
           "hereunder (the \"Schedule Property\"), the khata of which stands in the name of the Vendor in the records of the "
           "local authority, and the Vendor has paid all taxes up to date;",
           f"AND WHEREAS the Vendor, being in need of funds for family necessities, offered to sell the Schedule Property and "
           f"the Purchaser agreed to purchase the same for a total sale consideration of {money_words(f['consideration'])};",
           "NOW THIS DEED OF SALE WITNESSETH AS FOLLOWS:", "",
           f"1. {ctx.clause('Payment Terms')}",
           f"The sale consideration has been paid by the Purchaser to the Vendor as follows: (a) {money(f['advance'])} by RTGS on "
           f"{ctx.d(f['advance_date'])}; and (b) the balance of {money(bal)} by demand draft on the date of this deed. The Vendor "
           f"acknowledges receipt of the entire sale consideration and nothing remains payable.",
           "2. CONVEYANCE AND POSSESSION",
           "In consideration of the above, the Vendor hereby conveys, transfers and assigns the Schedule Property to the Purchaser "
           "absolutely, together with all rights, easements and appurtenances, and has delivered vacant possession thereof.",
           f"3. {ctx.clause('Indemnity')}",
           "The Vendor covenants that the Schedule Property is free from all encumbrances, charges, liens and litigation, and "
           "shall indemnify and keep indemnified the Purchaser against any loss arising from any defect in title. The Purchaser "
           "shall give the Vendor not less than 30 days' notice in writing of any such claim.",
           "4. KHATA TRANSFER",
           "The Vendor shall sign all papers and cooperate with the Purchaser for transfer of khata and other records into the "
           "name of the Purchaser.",
           f"5. {ctx.clause('Governing Law')}"]
    x["arb"] = R.random() < 0.4
    out.append(CLAUSE_TEXT["Governing Law"]("", "", x).replace("Agreement", "Deed"))
    if x["arb"]:
        out += [f"6. {ctx.clause('Arbitration')}", CLAUSE_TEXT["Arbitration"]("", "", x).replace("Agreement", "Deed")]
    out += ["", "SCHEDULE PROPERTY",
            f"All that piece and parcel of the {f['schedule']}, bounded on the East by a 30 feet road, on the West by private "
            f"property, on the North by a park and on the South by the adjoining site.",
            "", f"Registered as Document No. {f['doc_no']} in the office of the Sub-Registrar, {f['sro']}. Stamp duty has "
                f"been paid on the market value of the Schedule Property.",
            "", "IN WITNESS WHEREOF the Vendor and the Purchaser have signed this deed in the presence of the witnesses.",
            "", "VENDOR", "", "PURCHASER", "", "WITNESSES:", "1. ____________________", "2. ____________________"]
    return out


def render_lease(C, ctx):
    f = C["facts"]
    lessor, lessee = PARTY[C["P_id"]], PARTY[C["R_id"]]
    use = "commercial" if f["commercial"] else "residential"
    x = dict(rate=f["rate"], notice_days=30 * f["notice_months"], city=C["city"])
    out = ["LEASE AGREEMENT", "",
           f"This Lease Agreement is made and executed at {C['city']} on this {ctx.d(f['lease_date'], 'long')}", "",
           "BETWEEN:", f"{pdesc(ctx, lessor)}, hereinafter called the \"LESSOR\";", "AND:",
           f"{pdesc(ctx, lessee)}, hereinafter called the \"LESSEE\".", "",
           f"WHEREAS the Lessor is the absolute owner of the {f['premises']} (the \"Schedule Premises\") and the Lessee has "
           f"approached the Lessor to take the same on lease for {use} purposes;",
           "NOW THIS AGREEMENT WITNESSETH AS FOLLOWS:", "",
           "1. TERM",
           f"The lease shall be for a period of {f['term']} months commencing from {ctx.d(f['lease_start'])}, renewable by "
           f"mutual consent on such terms as may be agreed.",
           f"2. RENT AND {ctx.clause('Payment Terms')}",
           f"The Lessee shall pay a monthly rent of {money_words(f['rent'])} on or before the 5th day of every English calendar "
           f"month by bank transfer. The rent shall stand enhanced by 5% on every renewal. Electricity and water charges shall "
           f"be borne by the Lessee.",
           "3. SECURITY DEPOSIT",
           f"The Lessee has paid an interest-free refundable security deposit of {money_words(f['deposit'])}, which shall be "
           f"refunded at the time of vacating, after deducting arrears of rent and the cost of repairs, if any.",
           "4. USE AND MAINTENANCE",
           f"The Lessee shall use the Schedule Premises only for {use} purposes, shall not sub-let or part with possession, "
           f"and shall carry out minor repairs at the Lessee's cost. Major structural repairs shall be the responsibility of the Lessor.",
           f"5. {ctx.clause('Termination')}",
           f"Either party may terminate this lease by giving {f['notice_months']} month(s) notice in writing. If the Lessee "
           f"defaults in payment of rent for two consecutive months, the Lessor shall be entitled to terminate the lease forthwith.",
           f"6. {ctx.clause('Indemnity')}", CLAUSE_TEXT["Indemnity"]("", "", x)]
    extra = R.sample(["Arbitration", "Governing Law", "Confidentiality"], R.randint(1, 2))
    if "Governing Law" not in extra:
        extra.append("Governing Law")
    out += clause_block(ctx, extra, 7, "Lessor", "Lessee", x)
    out += ["", "SCHEDULE", f"All that {f['premises']}, together with fittings and fixtures.", "",
            "IN WITNESS WHEREOF the parties have signed this agreement on the date first above written.", "",
            "LESSOR", "", "LESSEE", "", "WITNESSES:", "1. ____________________", "2. ____________________"]
    return out


def render_legal_notice(C, ctx, notice_date, deadline):
    f, m = C["facts"], C["matter"]
    sender, recip = PARTY[C["P_id"]], PARTY[C["R_id"]]
    adv = counsel(C, C["P_id"])
    office = FIRM_ADDR if C["P_id"] == C["client_id"] else f"{new_address('Bengaluru')[0]}, Bengaluru"
    days = (deadline - notice_date).days
    pend = notice_date >= C["filing_date"]
    out = [adv, office, "",
           f"Ref: LN/{R.randint(10, 999)}/{notice_date.year}" + " " * 8 + f"Date: {ctx.d(notice_date)}", "",
           "BY REGISTERED POST ACKNOWLEDGEMENT DUE AND E-MAIL", "", "To,", pdesc(ctx, recip), "",
           f"Sub: Legal notice on behalf of {ctx.p(sender['name'])}", "", "Sir / Madam,",
           f"Under instructions from and on behalf of my client, {pdesc(ctx, sender)}, I hereby serve upon you the following "
           f"legal notice:"]
    pts = []
    if pend:
        pts.append(f"This notice is issued during the pendency of {C['court_case_no']} on the file of the "
                   f"{COURT[C['court_id']]['court_name']}, without prejudice to the contentions of my client therein.")
    if m in ("money_recovery", "breach_damages"):
        k = f["contract"]
        pts.append(f"You entered into a {k['kind']} with my client on {ctx.d(k['date'])} for a consideration of "
                   f"{money_words(k['value'])}, and you are bound by the terms thereof.")
        if m == "money_recovery":
            pts.append(f"Despite my client having fully performed its obligations, you have failed to pay a sum of "
                       f"{money_words(f['due'])}, which is legally recoverable from you with interest at {f['rate']}% per annum.")
            demand = f"pay the sum of {money(f['due'])} with interest"
        else:
            pts.append(f"On {ctx.d(f['breach_date'])} you abandoned the performance of the agreement, causing loss to my client "
                       f"quantified at {money_words(f['damages'])}.")
            demand = f"compensate my client by paying {money(f['damages'])}"
    elif m == "injunction":
        pts.append(f"My client is in lawful possession of the {f['premises']}. On {ctx.d(f['interference_date'])} you and your "
                   f"men attempted to obstruct the entrance and dispossess my client without any authority of law.")
        demand = "desist from interfering with my client's possession and remove the obstruction"
    elif m == "declaration_title":
        pts.append(f"Under a registered Sale Deed dated {ctx.d(f['deed_date'])}, the {f['schedule']} was conveyed for a "
                   f"consideration of {money_words(f['consideration'])}, which was paid in full.")
        pts.append("Despite the same, you have failed to act in terms of the said deed and are setting up false claims.")
        demand = "deliver vacant possession of the property and withdraw your false claims"
    elif m == "eviction":
        pts.append(f"You are a tenant of the {f['premises']} under a Lease Agreement dated {ctx.d(f['lease_date'])} on a "
                   f"monthly rent of {money(f['rent'])}. You have defaulted in payment of rent from {ctx.d(f['arrears_from'])}, "
                   f"and arrears of {money(f['arrears'])} are due.")
        pts.append(f"By this notice, your tenancy is terminated under "
                   f"{ctx.s('Section 106 of the Transfer of Property Act, 1882')} on the expiry of the notice period.")
        demand = f"pay the arrears of {money(f['arrears'])} and quit and deliver vacant possession of the premises"
    elif m == "partition":
        pts.append(f"The {f['schedule']} are joint family properties in which my client has a {f['share']} share by birth "
                   f"and inheritance. Our client's father died intestate on {ctx.d(f['death_date'])}.")
        demand = "come forward to effect partition by metes and bounds and hand over my client's share"
    else:
        pts.append(f"Under an Agreement of Sale dated {ctx.d(f['agreement_date'])} you agreed to sell the {f['schedule']} "
                   f"for {money_words(f['price'])} and received an advance of {money(f['advance'])}. My client has always "
                   f"been ready and willing to pay the balance consideration.")
        demand = "execute and register the sale deed on receipt of the balance consideration"
    pts.append(f"I therefore call upon you to {demand} within {days} days from the date of receipt of this notice, i.e., on or "
               f"before {ctx.d(deadline)}, failing which my client shall be constrained to initiate appropriate civil and criminal "
               f"proceedings against you, entirely at your risk as to costs and consequences.")
    pts.append("You are further called upon to pay Rs. 10,000/- towards the cost of this notice.")
    out += [f"{i}. {p}" for i, p in enumerate(pts, 1)]
    out += ["", "A copy of this notice is retained in my office for further action.", "", "Yours faithfully,", "",
            adv, f"Advocate for {sender['name']}"]
    return out


PADS = {
    "FIR": ["The complainant has been informed of the right to receive a copy of the report and of the progress of the "
            "investigation. The scene of offence shall be visited and a spot mahazar drawn in the presence of independent "
            "panch witnesses at the earliest.",
            "Statements of the witnesses named by the complainant shall be recorded, and the material objects, if any, shall be "
            "seized and forwarded to the Forensic Science Laboratory for examination."],
    "Judgment": ["The learned counsel for both sides have filed written submissions, which have been taken on record and "
                 "considered. No other point was urged before this Court.",
                 "It is well settled that the court must weigh the evidence and not merely count the witnesses. The quality of "
                 "the evidence, and not its quantity, determines the outcome."],
    "Order": ["The submissions made on both sides have been carefully considered. The observations made in this order are "
              "only for the limited purpose of the present application and shall not influence the final decision.",
              "The office is directed to communicate a copy of this order to both sides forthwith.",
              "Learned counsel for the opposite side sought time to file detailed objections. Having regard to the urgency "
              "pleaded and the documents produced, this Court is of the view that the applicant cannot be left without "
              "protection in the interregnum, and the present order shall operate until further orders.",
              "Both sides are at liberty to seek modification of this order on a change in circumstances, by filing an "
              "appropriate application supported by an affidavit and serving advance copies on the other side."],
    "Affidavit": ["I state that I have not filed any other proceedings on the same cause of action before any other court "
                  "or authority, and that no such proceedings are pending.",
                  "I state that the copies of the documents relied upon have been served on the counsel for the other side."],
    "Petition": ["The petitioner is ready to undergo mediation or counselling as may be directed by this Hon'ble Court, "
                 "without prejudice to the reliefs claimed."],
    "Legal Notice": ["Please note that this notice is issued without prejudice to the other rights and remedies available to my "
                     "client under law, all of which are expressly reserved.",
                     "Any reply to this notice may be addressed to the undersigned at the address mentioned above.",
                     "My client has instructed me to state that my client has always been willing to resolve the matter "
                     "amicably, but your conduct has left my client with no option other than to issue this notice. Your "
                     "silence or failure to comply shall be construed as an admission of the claims made herein.",
                     "Please also note that any attempt on your part to alienate, encumber or otherwise deal with the "
                     "subject matter to the detriment of my client shall be viewed seriously and appropriate proceedings "
                     "will be initiated without further reference to you."],
    "Contract": ["Nothing in this Agreement shall be construed as creating a partnership, joint venture or agency between "
                 "the parties. Neither party shall have authority to bind the other."],
    "Sale Deed": ["The Vendor declares that the Schedule Property is not agricultural land and does not attract the "
                  "restrictions of any land reforms legislation."],
    "Lease Agreement": ["The Lessor or the Lessor's representative shall be entitled to inspect the Schedule Premises at "
                        "reasonable hours with prior intimation to the Lessee."],
}


def assemble(lines, dtype):
    text = "\n".join(lines).strip() + "\n"
    pads = PADS.get(dtype, [])[:]
    while wc(text) < 340 and pads:
        insert = pads.pop(0)
        lines = lines[:-3] + ["", insert] + lines[-3:]
        text = "\n".join(lines).strip() + "\n"
    return text


# ---- plan documents
doc_specs = []
for C in cases:
    t, m, fd = C["case_type"], C["matter"], C["filing_date"]
    end = min(C["closing_date"] or REF, REF)

    def base_upload():
        return min(fd + timedelta(days=R.randint(0, 40)), end)

    def add(dt, h=None, up=None):
        doc_specs.append(dict(case=C, doc_type=dt, hearing=h, upload_date=up or base_upload(), near=False))

    if t == "Criminal":
        if R.random() < 0.85:
            add("FIR")
        if R.random() < 0.12:
            add("Affidavit")
    elif t == "Civil":
        if m in ("money_recovery", "breach_damages") and R.random() < 0.6:
            add("Contract")
        if R.random() < 0.3:
            add("Legal Notice")
        if R.random() < 0.1:
            add("Affidavit")
    elif t == "Property":
        if m == "declaration_title" and R.random() < 0.8:
            add("Sale Deed")
        if m == "eviction" and R.random() < 0.9:
            add("Lease Agreement")
        if R.random() < 0.3:
            add("Legal Notice")
        if R.random() < 0.1:
            add("Affidavit")
    else:
        if R.random() < 0.9:
            add("Petition", up=min(fd + timedelta(days=R.randint(0, 5)), end))
        if R.random() < 0.2:
            add("Affidavit")
    for H in C["hearings"]:
        if H["outcome"] == "Interim Relief Granted" and R.random() < 0.45:
            add("Order", H, min(H["hearing_date"] + timedelta(days=R.randint(0, 3)), end))
        elif H["outcome"] in FINAL_OUTCOMES:
            add("Judgment", H, min(H["hearing_date"] + timedelta(days=R.randint(0, 3)), end))
doc_specs.sort(key=lambda d: (d["upload_date"], d["case"]["case_id"], DOC_TYPES.index(d["doc_type"])))
cands = [d for d in doc_specs if d["doc_type"] in ("Order", "Judgment", "Legal Notice")]
target_near = round(0.20 * len(doc_specs))
assert len(cands) >= target_near, "not enough deadline-capable documents"
for d in R.sample(cands, target_near):
    d["near"] = True

documents, gold = [], []
DOC_TEXT = {}
for i, ds in enumerate(doc_specs, 1):
    C, dt, H, up = ds["case"], ds["doc_type"], ds["hearing"], ds["upload_date"]
    ctx = DocText(R.choice(["num", "dot", "long"]))
    deadline = None
    if dt in ("Order", "Judgment"):
        deadline = (up + timedelta(days=R.randint(1, 14))) if ds["near"] else \
            H["hearing_date"] + timedelta(days=R.choice([30, 45, 60, 90]))
        lines = render_order(C, H, ctx, deadline) if dt == "Order" else render_judgment(C, H, ctx, deadline)
    elif dt == "Legal Notice":
        if ds["near"]:
            nd = up - timedelta(days=R.randint(1, 12))
        else:
            nd = C["facts"]["notice_date"]
        deadline = nd + timedelta(days=15)
        lines = render_legal_notice(C, ctx, nd, deadline)
    elif dt == "FIR":
        lines = render_fir(C, ctx)
    elif dt == "Affidavit":
        lines = render_affidavit(C, ctx, up)
    elif dt == "Petition":
        lines = render_petition(C, ctx)
    elif dt == "Contract":
        lines = render_contract(C, ctx)
    elif dt == "Sale Deed":
        lines = render_sale_deed(C, ctx)
    else:
        lines = render_lease(C, ctx)
    text = assemble(lines, dt)
    ctx.deadline = deadline
    DOC_TEXT[i] = text
    k = C["facts"]
    title = {
        "FIR": lambda: f"FIR No. {k['fir_no']}/{k['fir_date'].year} - {k['ps']} PS",
        "Petition": lambda: f"Petition in {C['court_case_no']} ({C['matter'].replace('_', ' ')})",
        "Contract": lambda: f"{k['contract']['kind']} between {C['P']} and {C['R']}",
        "Sale Deed": lambda: f"Sale Deed dated {k['deed_date'].isoformat()} - Doc No. {k['doc_no']}",
        "Lease Agreement": lambda: f"Lease Agreement dated {k['lease_date'].isoformat()} - {C['P']} to {C['R']}",
        "Legal Notice": lambda: f"Legal Notice from {C['P']} to {C['R']}",
        "Affidavit": lambda: f"Affidavit of {PARTY[C['client_id']]['name']} in {C['court_case_no']}",
        "Order": lambda: f"Order dated {H['hearing_date'].isoformat()} in {C['court_case_no']}",
        "Judgment": lambda: f"Judgment in {C['court_case_no']} ({H['outcome']})",
    }[dt]()
    # Every seeded document starts Pending: "Done" now requires a stored nlp_analysis row
    # (db/07_nlp_search.sql), and `make nlp-run` produces those. The draw is kept so the random
    # stream - and therefore every other generated value - is unchanged.
    _ = up >= REF - timedelta(days=20) or R.random() < 0.12
    documents.append(dict(doc_id=i, case_id=C["case_id"], hearing_no=H["hearing_no"] if H else None, title=title,
                          doc_type=dt, file_format=wchoice([("pdf", 65), ("docx", 25), ("txt", 10)]),
                          upload_date=up, file_path=f"documents/{i}.txt",
                          analysis_status="Pending", content_text=text))
    _d = documents[-1]
    _d["file_name"] = f"{i:04d}_{slug(dt)}.{_d['file_format']}"
    _d["file_size_bytes"] = len(text.encode("utf-8")) * {"pdf": 3, "docx": 2, "txt": 1}[_d["file_format"]]
    present = lambda s: s in text
    seen_d = []
    for dd, s in ctx.dates:
        if present(s) and dd.isoformat() not in seen_d:
            seen_d.append(dd.isoformat())
    g = dict(doc_id=i, case_type=C["case_type"], doc_type=dt,
             parties=[p for p in ctx.parties if present(p)], dates=seen_d,
             sections=[s for s in ctx.sections if present(s)], citations=[c for c in ctx.citations if present(c)],
             clauses=[c for c in ctx.clauses if present(c.upper())],
             deadline_date=deadline.isoformat() if deadline else None,
             urgency_flag=bool(deadline and 0 <= (deadline - up).days <= 7))
    gold.append(g)
    ds["ctx"] = ctx

# --------------------------------------------------------------------------------------
# 11. D9 Time entries, invoices, payments
# --------------------------------------------------------------------------------------
DESC = {
    "Civil": ["Drafting plaint and verifying annexures", "Drafting reply to I.A. under Order XXXIX Rule 1 CPC",
              "Preparing cross-examination of DW-1", "Reviewing statement of accounts and invoices",
              "Research on limitation and interest", "Drafting written arguments"],
    "Criminal": ["Drafting bail application", "Perusal of charge sheet and FSL report", "Conference with client's family",
                 "Preparing cross-examination of the Investigating Officer", "Research on quashing jurisdiction",
                 "Drafting written arguments"],
    "Property": ["Verification of title documents and encumbrance certificate", "Site inspection with surveyor",
                 "Drafting eviction petition", "Drafting rejoinder to written statement",
                 "Research on readiness and willingness", "Preparing for commissioner's local inspection"],
    "Family": ["Drafting matrimonial petition", "Attending mediation at the Family Court mediation centre",
               "Preparing statement of income and assets", "Drafting objections to interim custody application",
               "Counselling session with client", "Drafting written arguments"],
}
GENERIC = ["Client call regarding next steps", "Review of court order and briefing client",
           "Correspondence with opposing counsel", "Case file review and chronology update"]
HOURS = [0.5, 1, 1, 1.5, 1.5, 2, 2, 2.5, 3, 3, 3.5, 4, 4.5, 5, 6, 7, 8]
time_entries = []
for C in cases:
    end = min(C["closing_date"] or REF, REF)
    past = [h for h in C["hearings"] if h["hearing_date"] <= REF]
    months = {}
    if past:
        k = 1 + (R.random() < (0.6 if C["status"] == "Closed" else 0.3))
        for h in sorted(R.sample(past, min(k, len(past))), key=lambda h: h["hearing_no"]):
            months.setdefault((h["hearing_date"].year, h["hearing_date"].month), h)
    else:
        ld = ASSIGNED[C["case_id"]][C["lead"]]
        months[(ld.year, ld.month)] = None
    for (y, mo), h in sorted(months.items()):
        ms, me = date(y, mo, 1), min(month_end(y, mo), end)
        if h:
            time_entries.append(dict(case_id=C["case_id"], lawyer_id=C["lead"], work_date=h["hearing_date"],
                                     hours=R.choice([1.5, 2, 2.5, 3, 3.5, 4]),
                                     description=f"Appearance before {COURT[C['court_id']]['court_name']} - {h['purpose']}"))
        for _ in range(R.randint(2, 5)):
            lid = C["lead"] if R.random() < 0.5 else R.choice(sorted(ASSIGNED[C["case_id"]]))
            lo = max(ms, ASSIGNED[C["case_id"]][lid])
            if lo > me:
                lid = C["lead"]
                lo = max(ms, ASSIGNED[C["case_id"]][lid])
            if lo > me:
                continue
            time_entries.append(dict(case_id=C["case_id"], lawyer_id=lid, work_date=rdate(lo, me),
                                     hours=R.choice(HOURS),
                                     description=R.choice(DESC[C["case_type"]] + GENERIC)))
time_entries.sort(key=lambda e: (e["work_date"], e["case_id"], e["lawyer_id"]))
for i, e in enumerate(time_entries, 1):
    e["entry_id"] = i


def fee_paise(e):
    return int(round(e["hours"] * 2)) * LAWYER[e["lawyer_id"]]["hourly_rate"] * 50


bill_groups = defaultdict(list)
for e in time_entries:
    bill_groups[(e["case_id"], e["work_date"].year, e["work_date"].month)].append(e)
invoices, payments = [], []
for (cid, y, mo), es in bill_groups.items():
    if (y, mo) >= (REF.year, REF.month):
        continue                                   # current month: work-in-progress, not yet billed
    nm = date(y + (mo == 12), mo % 12 + 1, 1)
    issue = nm + timedelta(days=R.randint(0, 4))
    sub = sum(fee_paise(e) for e in es)
    gst = (sub * 18 + 50) // 100
    invoices.append(dict(case_id=cid, client_id=CASE[cid]["client_id"], period_start=date(y, mo, 1),
                         period_end=month_end(y, mo), issue_date=issue,
                         due_date=issue + timedelta(days=30), _sub=sub, _gst=gst, _tot=sub + gst))
invoices.sort(key=lambda v: (v["issue_date"], v["case_id"]))
for i, v in enumerate(invoices, 1):
    v["invoice_id"] = i
    corp = CLIENT[v["client_id"]]["client_type"] == "Corporate"
    if v["due_date"] < REF:
        st = wchoice([("Paid", 66), ("Partially Paid", 19), ("Overdue", 15)])
    else:
        st = wchoice([("Unpaid", 55), ("Partially Paid", 20), ("Paid", 25)])
    tot = v["_tot"]
    if st == "Paid":
        n = wchoice([(1, 45), (2, 40), (3, 15)])
        amts, left = [], tot
        for j in range(n - 1):
            a = max(100, int(left * R.uniform(0.3, 0.6)) // 100_000 * 100_000)   # round to Rs 1,000
            if a >= left:
                break
            amts.append(a)
            left -= a
        amts.append(left)
    elif st == "Partially Paid":
        paid = max(100, int(tot * R.uniform(0.25, 0.8)) // 100_000 * 100_000)
        if paid >= tot:
            paid = tot // 2
        amts = [paid] if R.random() < 0.7 or paid < 200_000 else [paid // 2, paid - paid // 2]
    else:
        amts = []
    last = min(v["issue_date"] + timedelta(days=75), REF)
    pdates = sorted(rdate(v["issue_date"], last) for _ in amts)
    for j, (a, pd) in enumerate(zip(amts, pdates), 1):
        mode = wchoice([("NEFT", 55), ("Cheque", 30), ("UPI", 10), ("Card", 5)] if corp else
                       [("UPI", 40), ("NEFT", 20), ("Cheque", 15), ("Card", 15), ("Cash", 10)])
        if mode == "Cash" and a > 19_999_900:
            mode = "UPI"
        payments.append(dict(invoice_id=i, payment_no=j, amount=a, pay_date=pd, mode=mode))
    v["status"] = st
    v["subtotal"], v["gst_amount"], v["total_amount"] = rupees(v["_sub"]), rupees(v["_gst"]), rupees(tot)
for p in payments:
    p["_paise"] = p["amount"]
    p["amount"] = rupees(p["amount"])

# --------------------------------------------------------------------------------------
# 12. Security: app_user (deterministic bcrypt salts => reproducible hashes)
# --------------------------------------------------------------------------------------
B64 = "./ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
PW_WORDS = ["Kaveri", "Nandi", "Tunga", "Mango", "Peacock", "Sandal", "Lotus", "Coffee", "Monsoon", "Jasmine",
            "Banyan", "Tiger", "Elephant", "Hampi", "Mysore", "Coorg"]


def det_hash(pw: str) -> str:
    salt = ("$2b$12$" + "".join(R.choice(B64) for _ in range(21)) + R.choice(".Oeu")).encode()
    return bcrypt.hashpw(pw.encode(), salt).decode()


users, plaintext = [], []
used_un = set()


def add_user(un, role, lid=None, cid=None):
    base, n = un, 2
    while un in used_un:
        un, n = f"{base}{n}", n + 1
    used_un.add(un)
    pw = f"{R.choice(PW_WORDS)}@{R.randint(1000, 9999)}{R.choice('!#$%')}"
    users.append(dict(user_id=len(users) + 1, username=un, password_hash=det_hash(pw), role=role, lawyer_id=lid, client_id=cid))
    plaintext.append(dict(username=un, password=pw, role=role))


add_user("admin.office", "admin")
add_user("admin.billing", "admin")
for l in lawyers:
    add_user(f"adv.{slug(l['fname'])}.{slug(l['lname'])}", "lawyer", lid=l["lawyer_id"])
for cl in clients:
    un = slug(cl["fname"])[:20] if cl["client_type"] == "Corporate" else f"{slug(cl['fname'])}.{slug(cl['lname'])}"
    add_user(un, "client", cid=cl["client_id"])

# --------------------------------------------------------------------------------------
# 13. Table definitions & invalid rows
# --------------------------------------------------------------------------------------
COLUMNS = {
    "court": ["court_id", "court_name", "court_type", "city", "state"],
    "judge": ["judge_id", "name", "designation", "court_id", "appointed_on"],
    "client": ["client_id", "fname", "lname", "email", "client_type", "street", "city", "pincode", "reg_date"],
    "client_phone": ["client_id", "phone"],
    "lawyer": ["lawyer_id", "bar_id", "fname", "lname", "email", "phone", "enrollment_date", "hourly_rate", "supervisor_id"],
    "lawyer_specialization": ["lawyer_id", "specialization"],
    "party": ["party_id", "name", "party_type", "contact"],
    "legal_case": ["case_id", "court_case_no", "title", "case_type", "status", "priority", "filing_date", "closing_date",
                   "client_id", "court_id"],
    "case_assignment": ["case_id", "lawyer_id", "role", "assigned_date"],
    "case_party": ["case_id", "party_id", "party_role", "engagement_date"],
    "case_note": ["note_id", "case_id", "lawyer_id", "note_type", "content", "created_on"],
    "hearing": ["case_id", "hearing_no", "hearing_date", "purpose", "outcome", "next_date", "judge_id"],
    "document": ["doc_id", "case_id", "hearing_no", "title", "doc_type", "file_format", "upload_date", "file_path",
                 "analysis_status", "content_text", "file_name", "file_size_bytes"],
    "time_entry": ["entry_id", "case_id", "lawyer_id", "work_date", "hours", "description"],
    "invoice": ["invoice_id", "case_id", "client_id", "period_start", "period_end", "issue_date", "due_date", "subtotal",
                "gst_amount", "total_amount", "status"],
    "payment": ["invoice_id", "payment_no", "amount", "pay_date", "mode"],
    "app_user": ["user_id", "username", "password_hash", "role", "lawyer_id", "client_id"],
}
LOAD_ORDER = list(COLUMNS)
PK = {"court": ("court_id",), "judge": ("judge_id",), "client": ("client_id",), "client_phone": ("client_id", "phone"),
      "lawyer": ("lawyer_id",), "lawyer_specialization": ("lawyer_id", "specialization"), "party": ("party_id",),
      "legal_case": ("case_id",), "case_assignment": ("case_id", "lawyer_id"), "case_party": ("case_id", "party_id"),
      "case_note": ("note_id",), "hearing": ("case_id", "hearing_no"), "document": ("doc_id",),
      "time_entry": ("entry_id",), "invoice": ("invoice_id",), "payment": ("invoice_id", "payment_no"),
      "app_user": ("user_id",)}
UNIQUE = {"client": ["email"], "lawyer": ["bar_id", "email"], "legal_case": ["court_case_no"], "app_user": ["username"],
          "document": ["file_path"]}
DATA = {"court": courts, "judge": judges, "client": clients, "client_phone": client_phones, "lawyer": lawyers,
        "lawyer_specialization": lawyer_specs, "party": parties, "legal_case": cases, "case_assignment": assignments,
        "case_party": case_parties, "case_note": notes, "hearing": hearings, "document": documents,
        "time_entry": time_entries, "invoice": invoices, "payment": payments, "app_user": users}

c0, l0, k0, inv0 = clients[0], lawyers[-1], cases[0], invoices[0]
closed0 = next(C for C in cases if C["status"] == "Closed")
civil0 = next(C for C in cases if C["case_type"] == "Civil")
unassigned = next(l for l in lawyers if l["lawyer_id"] not in ASSIGNED[k0["case_id"]])
bad_judge = next(j for j in judges if j["court_id"] != k0["court_id"])
fut_h = next(h for h in hearings if h["outcome"] is None)
open0 = next(C for C in cases if C["status"] != "Closed" and len(ASSIGNED[C["case_id"]]) < len(lawyers))
unassigned_o = next(l for l in lawyers if l["lawyer_id"] not in ASSIGNED[open0["case_id"]])
PLACEHOLDER_TEXT = "Placeholder document text used only for the validation demo."
INVALID = {
    "client": [
        dict(client_id=9001, fname="Ramesh", lname="Kumar", email="ramesh.kumar@@gmail", client_type="Individual",
             street="No. 5, 2nd Cross, Jayanagar", city="Bengaluru", pincode="560041", reg_date="2024-03-10",
             violation="malformed email address"),
        dict(client_id=9002, fname="Sunitha", lname="Rao", email="sunitha.rao77@gmail.com", client_type="Individual",
             street="No. 18, 4th Main Road, Gokulam", city="Mysuru", pincode="57002", reg_date="2024-05-02",
             violation="pincode has 5 digits"),
        dict(client_id=9003, fname="Malnad Agro LLP", lname="", email="legal@malnadagro.example", client_type="Partnership",
             street="No. 2, Kadri", city="Mangaluru", pincode="575002", reg_date="2025-01-15",
             violation="client_type not in {Individual, Corporate}"),
        dict(client_id=c0["client_id"], fname="Duplicate", lname="Client", email=c0["email"], client_type="Individual",
             street="No. 1, 1st Cross, Hebbal", city="Bengaluru", pincode="560024", reg_date="2024-02-01",
             violation="duplicate client_id (PK) and duplicate email"),
    ],
    "client_phone": [
        dict(client_id=9999, phone="+919845012345", violation="FK to non-existent client 9999"),
        dict(client_id=c0["client_id"], phone="+9198450123", violation="phone has 8 digits after +91"),
        dict(client_id=c0["client_id"], phone="9845012345", violation="missing +91 country code"),
    ],
    "lawyer": [
        dict(lawyer_id=9001, bar_id=lawyers[0]["bar_id"], fname="Arun", lname="Shetty", email="arun.shetty@legalcms.example",
             phone="+919900112233", enrollment_date="2016-07-01", hourly_rate=3000, supervisor_id=1,
             violation="duplicate bar_id"),
        dict(lawyer_id=9002, bar_id="KAR/7777/2019", fname="Meera", lname="Joshi", email="meera.joshi@legalcms.example",
             phone="+919900112234", enrollment_date="2019-03-01", hourly_rate=0, supervisor_id=2,
             violation="hourly_rate not > 0"),
        dict(lawyer_id=9003, bar_id="KAR/7778/2001", fname="Vikram", lname="Pai", email="vikram.pai@legalcms.example",
             phone="+919900112235", enrollment_date="2001-03-01", hourly_rate=9000, supervisor_id=l0["lawyer_id"],
             violation="supervisor enrolled later than the supervisee"),
        dict(lawyer_id=9004, bar_id="KAR-7779-2020", fname="Neha", lname="Kini", email="neha.kini#legalcms",
             phone="+919900112236", enrollment_date="2020-08-01", hourly_rate=2000, supervisor_id=1,
             violation="bad bar_id format and bad email"),
    ],
    "lawyer_specialization": [
        dict(lawyer_id=1, specialization="Taxation", violation="specialization not in allowed set"),
        dict(lawyer_id=9999, specialization="Civil", violation="FK to non-existent lawyer"),
        dict(lawyer_id=2, specialization="civil", violation="specialization not in allowed set (case-sensitive enum)"),
    ],
    "court": [
        dict(court_id=9001, court_name="Consumer Disputes Redressal Commission", court_type="Tribunal", city="Bengaluru",
             state="Karnataka", violation="court_type not in allowed set"),
        dict(court_id=1, court_name="Duplicate Court", court_type="High Court", city="Bengaluru", state="Karnataka",
             violation="duplicate court_id (PK)"),
        dict(court_id=9002, court_name="", court_type="District Court", city="Udupi", state="Karnataka",
             violation="empty court_name"),
    ],
    "judge": [
        dict(judge_id=9001, name="Harini Desai", designation="District Judge", court_id=99, appointed_on="2020-01-01",
             violation="FK to non-existent court"),
        dict(judge_id=9002, name="Prakash Angadi", designation="Civil Judge", court_id=3, appointed_on="2027-06-01",
             violation="appointed_on in the future"),
        dict(judge_id=9003, name="", designation="Magistrate", court_id=7, appointed_on="2019-01-01",
             violation="empty judge name"),
    ],
    "party": [
        dict(party_id=9001, name="Tunga Logistics Pvt. Ltd.", party_type="Company", contact="+919812345678",
             violation="party_type not in {Individual, Organization, State}"),
        dict(party_id=9002, name="", party_type="Individual", contact="+919812345679", violation="empty party name"),
        dict(party_id=1, name="Duplicate Party", party_type="Individual", contact="+919812345670",
             violation="duplicate party_id (PK)"),
    ],
    "legal_case": [
        dict(case_id=9001, court_case_no="O.S. 9001/2024", title="Ghost vs Nobody", case_type="Civil", status="Open",
             priority="Low", filing_date="2024-02-02", closing_date=None, client_id=9999, court_id=3,
             violation="FK to non-existent client 9999"),
        dict(case_id=9002, court_case_no="O.S. 9002/2024", title="A vs B", case_type="Civil", status="Closed",
             priority="Medium", filing_date="2024-06-10", closing_date="2024-03-01", client_id=1, court_id=3,
             violation="closing_date before filing_date"),
        dict(case_id=9003, court_case_no="M.C. 9003/2025", title="C vs D", case_type="Family", status="Open",
             priority="High", filing_date="2025-01-10", closing_date=None, client_id=ind_ids[0], court_id=7,
             violation="Family case filed in a Magistrate Court"),
        dict(case_id=9004, court_case_no=k0["court_case_no"], title="E vs F", case_type="Civil", status="Pending",
             priority="Low", filing_date="2025-02-10", closing_date=None, client_id=1, court_id=3,
             violation="duplicate court_case_no and status not in allowed set"),
    ],
    "case_assignment": [
        dict(case_id=k0["case_id"], lawyer_id=unassigned["lawyer_id"], role="Lead",
             assigned_date=k0["filing_date"].isoformat(), violation="case would have two Lead lawyers"),
        dict(case_id=k0["case_id"], lawyer_id=unassigned["lawyer_id"], role="Associate",
             assigned_date=(k0["filing_date"] - timedelta(days=10)).isoformat(), violation="assigned_date before filing_date"),
        dict(case_id=k0["case_id"], lawyer_id=unassigned["lawyer_id"], role="Senior",
             assigned_date=k0["filing_date"].isoformat(), violation="role not in {Lead, Associate}"),
    ],
    "case_party": [
        dict(case_id=k0["case_id"], party_id=STATE_ID, party_role="Judge", engagement_date=k0["filing_date"].isoformat(),
             violation="party_role not in allowed set"),
        dict(case_id=k0["case_id"], party_id=9999, party_role="Witness", engagement_date=k0["filing_date"].isoformat(),
             violation="FK to non-existent party"),
        dict(case_id=k0["case_id"], party_id=STATE_ID, party_role="Witness",
             engagement_date=(k0["filing_date"] - timedelta(days=30)).isoformat(),
             violation="engagement_date before filing_date"),
    ],
    "case_note": [
        dict(note_id=9001, case_id=open0["case_id"], lawyer_id=unassigned_o["lawyer_id"], note_type="Research",
             content="Looked up precedents.", created_on=REF.isoformat(), violation="lawyer not assigned to the case"),
        dict(note_id=9002, case_id=open0["case_id"], lawyer_id=open0["lead"], note_type="Strategy", content="Plan.",
             created_on=(open0["filing_date"] - timedelta(days=5)).isoformat(), violation="created_on before assigned_date"),
        dict(note_id=9003, case_id=open0["case_id"], lawyer_id=open0["lead"], note_type="Gossip", content="Chit-chat.",
             created_on=REF.isoformat(), violation="note_type not in allowed set"),
    ],
    "hearing": [
        dict(case_id=k0["case_id"], hearing_no=99, hearing_date=(k0["filing_date"] - timedelta(days=3)).isoformat(),
             purpose="First Hearing", outcome="Adjourned", next_date=None, judge_id=COURT_JUDGES[k0["court_id"]][0],
             violation="hearing before filing_date"),
        dict(case_id=k0["case_id"], hearing_no=1, hearing_date=REF.isoformat(), purpose="Evidence", outcome="Adjourned",
             next_date=None, judge_id=COURT_JUDGES[k0["court_id"]][0], violation="duplicate (case_id, hearing_no)"),
        dict(case_id=k0["case_id"], hearing_no=98, hearing_date=REF.isoformat(), purpose="Arguments", outcome="Adjourned",
             next_date=None, judge_id=bad_judge["judge_id"], violation="judge does not sit in the case's court"),
        dict(case_id=fut_h["case_id"], hearing_no=97, hearing_date=(REF + timedelta(days=200)).isoformat(),
             purpose="Arguments", outcome="Decreed", next_date=None, judge_id=fut_h["judge_id"],
             violation="outcome recorded for a future hearing"),
    ],
    "document": [
        dict(doc_id=9001, case_id=civil0["case_id"], hearing_no=None, title="FIR on a civil case", doc_type="FIR",
             file_format="pdf", upload_date=REF.isoformat(), file_path="documents/9001.txt", analysis_status="Pending", content_text=PLACEHOLDER_TEXT, file_name=None, file_size_bytes=None,
             violation="FIR attached to a Civil case"),
        dict(doc_id=9002, case_id=k0["case_id"], hearing_no=None, title="Early upload", doc_type="Affidavit",
             file_format="pdf", upload_date=(k0["filing_date"] - timedelta(days=9)).isoformat(),
             file_path="documents/9002.txt", analysis_status="Pending", content_text=PLACEHOLDER_TEXT, file_name=None, file_size_bytes=None, violation="upload_date before filing_date"),
        dict(doc_id=9003, case_id=k0["case_id"], hearing_no=None, title="Executable", doc_type="Affidavit",
             file_format="exe", upload_date=REF.isoformat(), file_path="documents/9003.txt", analysis_status="Pending", content_text=PLACEHOLDER_TEXT, file_name=None, file_size_bytes=None,
             violation="file_format not in {pdf, docx, txt}"),
    ],
    "time_entry": [
        dict(entry_id=9001, case_id=open0["case_id"], lawyer_id=open0["lead"], work_date=REF.isoformat(), hours=25,
             description="Marathon drafting", violation="hours above 24"),
        dict(entry_id=9002, case_id=open0["case_id"], lawyer_id=open0["lead"], work_date=REF.isoformat(), hours=0.3,
             description="Quick call", violation="hours not a multiple of 0.5"),
        dict(entry_id=9003, case_id=open0["case_id"], lawyer_id=open0["lead"], work_date=REF.isoformat(), hours=-2,
             description="Negative time", violation="negative hours"),
        dict(entry_id=9004, case_id=open0["case_id"], lawyer_id=unassigned_o["lawyer_id"], work_date=REF.isoformat(), hours=2,
             description="Unassigned work", violation="lawyer not assigned to the case"),
    ],
    "invoice": [
        dict(invoice_id=9001, case_id=k0["case_id"], client_id=k0["client_id"], period_start="2025-02-01", period_end="2025-02-28", issue_date="2025-03-02",
             due_date="2025-04-01", subtotal="-5000.00", gst_amount="-900.00", total_amount="-5900.00", status="Unpaid",
             violation="negative amount"),
        dict(invoice_id=9002, case_id=k0["case_id"], client_id=k0["client_id"], period_start="2025-02-01", period_end="2025-02-28", issue_date="2025-03-02",
             due_date="2025-04-01", subtotal="10000.00", gst_amount="1200.00", total_amount="11200.00", status="Unpaid",
             violation="gst_amount is not 18% of subtotal"),
        dict(invoice_id=9003, case_id=k0["case_id"], client_id=k0["client_id"], period_start="2025-02-01", period_end="2025-02-28", issue_date="2025-03-02",
             due_date="2025-03-20", subtotal="10000.00", gst_amount="1800.00", total_amount="11800.00", status="Unpaid",
             violation="due_date is not issue_date + 30"),
        dict(invoice_id=9004, case_id=k0["case_id"], client_id=9999, period_start="2025-02-01", period_end="2025-02-28", issue_date="2025-03-02",
             due_date="2025-04-01", subtotal="10000.00", gst_amount="1800.00", total_amount="11800.00", status="Unpaid",
             violation="FK to non-existent client (and not the case's client)"),
    ],
    "payment": [
        dict(invoice_id=inv0["invoice_id"], payment_no=99, amount=rupees(inv0["_tot"] + 100_000),
             pay_date=inv0["issue_date"].isoformat(), mode="NEFT", violation="payment exceeds invoice total"),
        dict(invoice_id=inv0["invoice_id"], payment_no=98, amount="-1500.00", pay_date=inv0["issue_date"].isoformat(),
             mode="UPI", violation="negative amount"),
        dict(invoice_id=inv0["invoice_id"], payment_no=97, amount="100.00",
             pay_date=(inv0["issue_date"] - timedelta(days=5)).isoformat(), mode="UPI",
             violation="pay_date before issue_date"),
        dict(invoice_id=inv0["invoice_id"], payment_no=96, amount="100.00", pay_date=inv0["issue_date"].isoformat(),
             mode="Bitcoin", violation="mode not in allowed set"),
    ],
    "app_user": [
        dict(user_id=9001, username=users[0]["username"], password_hash=users[0]["password_hash"], role="admin",
             lawyer_id=None, client_id=None, violation="duplicate username"),
        dict(user_id=9002, username="root", password_hash=users[0]["password_hash"], role="superuser", lawyer_id=None,
             client_id=None, violation="role not in {admin, lawyer, client}"),
        dict(user_id=9003, username="adv.mixup", password_hash=users[0]["password_hash"], role="lawyer", lawyer_id=1,
             client_id=1, violation="lawyer user also linked to a client"),
        dict(user_id=9004, username="plain.text", password_hash="password123", role="client", lawyer_id=None, client_id=2,
             violation="password_hash is not a bcrypt hash"),
    ],
}


# --------------------------------------------------------------------------------------
# 14. Row-level validator (used on main rows AND to prove each invalid row is invalid)
# --------------------------------------------------------------------------------------
def as_date(v):
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


def as_num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


IDX = {t: {tuple(r[c] for c in PK[t]): r for r in rows} for t, rows in DATA.items()}
LEAD_OF = {a["case_id"]: a["lawyer_id"] for a in assignments if a["role"] == "Lead"}
PAID_SUM = defaultdict(int)
for p in payments:
    PAID_SUM[p["invoice_id"]] += p["_paise"]


def row_problems(t, r, external=False):
    P = []

    def need(cond, msg):
        if not cond:
            P.append(msg)

    def fk(table, *vals):
        return tuple(vals) in IDX[table]

    def dt(col, allow_future=False):
        d = as_date(r[col])
        need(d is not None, f"{col} not a valid date")
        if d and not allow_future:
            need(d <= REF, f"{col} in the future")
        return d

    if external:
        need(tuple(r[c] for c in PK[t]) not in IDX[t], "duplicate primary key")
        for u in UNIQUE.get(t, []):
            need(r[u] not in {x[u] for x in DATA[t]}, f"duplicate {u}")
    if t == "court":
        need(bool(r["court_name"]), "empty court_name")
        need(r["court_type"] in COURT_TYPES, "bad court_type")
    elif t == "judge":
        need(bool(r["name"]), "empty name")
        need(fk("court", r["court_id"]), "court FK")
        dt("appointed_on")
    elif t == "client":
        need(bool(EMAIL_RE.match(str(r["email"]))), "bad email")
        need(bool(PIN_RE.match(str(r["pincode"]))), "bad pincode")
        need(r["client_type"] in CLIENT_TYPES, "bad client_type")
        need((r["client_type"] == "Corporate") == (not r["lname"]), "lname must be empty iff Corporate")
        d = dt("reg_date")
        need(d is None or d >= START, "reg_date before range")
    elif t == "client_phone":
        need(fk("client", r["client_id"]), "client FK")
        need(bool(PHONE_RE.match(str(r["phone"]))), "bad phone")
    elif t == "lawyer":
        m = BAR_RE.match(str(r["bar_id"]))
        need(bool(m), "bad bar_id")
        need(bool(EMAIL_RE.match(str(r["email"]))), "bad email")
        need(bool(PHONE_RE.match(str(r["phone"]))), "bad phone")
        e = dt("enrollment_date")
        need(m is None or e is None or int(m.group(1)) == e.year, "bar_id year != enrollment year")
        hr = as_num(r["hourly_rate"])
        need(hr is not None and hr > 0, "hourly_rate not > 0")
        if r["supervisor_id"] is not None:
            need(fk("lawyer", r["supervisor_id"]), "supervisor FK")
            sup = IDX["lawyer"].get((r["supervisor_id"],))
            need(sup is None or e is None or sup["enrollment_date"] < e, "supervisor not senior")
    elif t == "lawyer_specialization":
        need(fk("lawyer", r["lawyer_id"]), "lawyer FK")
        need(r["specialization"] in SPECS, "bad specialization")
    elif t == "party":
        need(bool(r["name"]), "empty name")
        need(r["party_type"] in PARTY_TYPES, "bad party_type")
    elif t == "legal_case":
        need(fk("client", r["client_id"]), "client FK")
        need(fk("court", r["court_id"]), "court FK")
        need(r["case_type"] in CASE_TYPES and r["status"] in CASE_STATUS and r["priority"] in PRIORITIES, "bad enum")
        f_ = dt("filing_date")
        need(f_ is None or f_ >= START, "filing before range")
        if r["closing_date"] is not None:
            c_ = dt("closing_date")
            need(c_ is None or f_ is None or c_ >= f_, "closing before filing")
        need((r["status"] == "Closed") == (r["closing_date"] is not None), "closing_date iff Closed")
        ct = COURT.get(r["court_id"], {}).get("court_type")
        need(ct in ALLOWED_COURT.get(r["case_type"], set()), "court does not fit case type")
    elif t == "case_assignment":
        need(fk("legal_case", r["case_id"]) and fk("lawyer", r["lawyer_id"]), "FK")
        need(r["role"] in ROLES, "bad role")
        d = dt("assigned_date")
        C = CASE.get(r["case_id"])
        need(C is None or d is None or d >= C["filing_date"], "assigned before filing")
        if external and r["role"] == "Lead":
            need(r["case_id"] not in LEAD_OF, "second Lead for case")
    elif t == "case_party":
        need(fk("legal_case", r["case_id"]) and fk("party", r["party_id"]), "FK")
        need(r["party_role"] in PARTY_ROLES, "bad party_role")
        d = dt("engagement_date")
        C = CASE.get(r["case_id"])
        need(C is None or d is None or d >= C["filing_date"], "engagement before filing")
    elif t == "case_note":
        need(r["note_type"] in NOTE_TYPES, "bad note_type")
        ad = ASSIGNED.get(r["case_id"], {}).get(r["lawyer_id"])
        need(ad is not None, "lawyer not assigned")
        d = dt("created_on")
        need(ad is None or d is None or d >= ad, "note before assignment")
        need(bool(str(r["content"]).strip()), "empty content")
    elif t == "hearing":
        C = CASE.get(r["case_id"])
        need(C is not None, "case FK")
        need(r["purpose"] in PURPOSES, "bad purpose")
        need(r["outcome"] is None or r["outcome"] in OUTCOMES, "bad outcome")
        d = dt("hearing_date", allow_future=True)
        need(C is None or d is None or d > C["filing_date"], "hearing not after filing")
        need(d is None or (r["outcome"] is None) == (d > REF), "outcome must be NULL iff future")
        if r["next_date"] is not None:
            nd = dt("next_date", allow_future=True)
            need(nd is None or d is None or nd > d, "next_date not after hearing_date")
        J = JUDGE.get(r["judge_id"])
        need(J is not None and C is not None and J["court_id"] == C["court_id"], "judge not of the case's court")
    elif t == "document":
        C = CASE.get(r["case_id"])
        need(C is not None, "case FK")
        need(r["doc_type"] in DOC_TYPES and r["file_format"] in FILE_FORMATS and r["analysis_status"] in ANALYSIS, "bad enum")
        need(C is None or C["case_type"] in DOC_CASE_RULE.get(r["doc_type"], CASE_TYPES), "doc type not allowed for case type")
        d = dt("upload_date")
        need(C is None or d is None or d >= C["filing_date"], "upload before filing")
        need((r["hearing_no"] is not None) == (r["doc_type"] in ("Order", "Judgment")), "hearing_no iff Order/Judgment")
        if r["hearing_no"] is not None:
            need(fk("hearing", r["case_id"], r["hearing_no"]), "hearing FK")
        need(r["file_path"] == f"documents/{r['doc_id']}.txt", "file_path pattern")
    elif t == "time_entry":
        h = as_num(r["hours"])
        need(h is not None and 0.5 <= h <= 24 and abs(h * 2 - round(h * 2)) < 1e-9, "hours not in 0.5..24 step 0.5")
        ad = ASSIGNED.get(r["case_id"], {}).get(r["lawyer_id"])
        need(ad is not None, "lawyer not assigned")
        d = dt("work_date")
        need(ad is None or d is None or d >= ad, "work before assignment")
        C = CASE.get(r["case_id"])
        need(C is None or d is None or C["closing_date"] is None or d <= C["closing_date"], "work after closing")
    elif t == "invoice":
        ps_, pe_ = as_date(r["period_start"]), as_date(r["period_end"])
        need(ps_ is not None and pe_ is not None and ps_ <= pe_, "bad billing period")
        C = CASE.get(r["case_id"])
        need(C is not None and fk("client", r["client_id"]), "FK")
        need(C is None or C["client_id"] == r["client_id"], "client is not the case's client")
        i_, d_ = dt("issue_date"), dt("due_date", allow_future=True)
        need(i_ is None or d_ is None or d_ == i_ + timedelta(days=30), "due_date != issue_date + 30")
        s, g, tt = to_paise(r["subtotal"]), to_paise(r["gst_amount"]), to_paise(r["total_amount"])
        need(s >= 0 and g >= 0 and tt >= 0, "negative amount")
        need(g == (s * 18 + 50) // 100, "gst != 18%")
        need(tt == s + g, "total != subtotal + gst")
        need(r["status"] in INV_STATUS, "bad status")
    elif t == "payment":
        inv = IDX["invoice"].get((r["invoice_id"],))
        need(inv is not None, "invoice FK")
        a = to_paise(r["amount"])
        need(a > 0, "non-positive amount")
        d = dt("pay_date")
        need(inv is None or d is None or d >= inv["issue_date"], "paid before issue")
        need(r["mode"] in PAY_MODES, "bad mode")
        if inv is not None:
            need(a <= inv["_tot"], "payment exceeds invoice total")
            if external:
                need(PAID_SUM[r["invoice_id"]] + a <= inv["_tot"], "payments would exceed invoice total")
    elif t == "app_user":
        need(r["role"] in USER_ROLES, "bad role")
        need(bool(BCRYPT_RE.match(str(r["password_hash"]))), "not a bcrypt hash")
        ok = ((r["role"] == "admin" and r["lawyer_id"] is None and r["client_id"] is None) or
              (r["role"] == "lawyer" and r["lawyer_id"] is not None and r["client_id"] is None and fk("lawyer", r["lawyer_id"])) or
              (r["role"] == "client" and r["client_id"] is not None and r["lawyer_id"] is None and fk("client", r["client_id"])))
        need(ok, "role / FK mismatch")
    return P


# --------------------------------------------------------------------------------------
# 15. Write outputs
# --------------------------------------------------------------------------------------
def cell(v):
    if v is None:
        return ""
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return f"{v:.1f}"
    return v


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")       # LF on every OS (csv's default is \r\n)
        w.writerow(cols)
        for r in rows:
            w.writerow([cell(r.get(c)) for c in cols])


OUT.mkdir(exist_ok=True)
HAND_WRITTEN = {"nlp_robustness", "nlp_robustness.jsonl"}   # not generated: the NLP robustness set
for child in OUT.iterdir():          # clear contents (not the folder itself: it may be open / the cwd)
    if child.name in HAND_WRITTEN:
        continue
    shutil.rmtree(child) if child.is_dir() else child.unlink()
for sub in ("csv", "documents", "invalid_rows"):
    (OUT / sub).mkdir(parents=True)
for i, txt in DOC_TEXT.items():
    (OUT / "documents" / f"{i}.txt").write_text(txt, encoding="utf-8", newline="\n")   # LF, not Windows CRLF
for e in time_entries:
    e["hours"] = float(e["hours"])
for t in LOAD_ORDER:
    write_csv(OUT / "csv" / f"{t}.csv", COLUMNS[t], DATA[t])
    write_csv(OUT / "invalid_rows" / f"{t}.csv", COLUMNS[t] + ["violation"], INVALID[t])
with open(OUT / "nlp_gold.jsonl", "w", encoding="utf-8", newline="\n") as fh:
    for g in gold:
        fh.write(json.dumps(g, ensure_ascii=False) + "\n")
write_csv(OUT / "users_plaintext.csv", ["username", "password", "role"], plaintext)

# data/load.sql is no longer generated: schema = db/01_schema.sql, loading = scripts/load_data.sh

# --------------------------------------------------------------------------------------
# 16. SELF-CHECK  (fails loudly)
# --------------------------------------------------------------------------------------
failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)


# 16.1 volumes
for t, n in {"client": 60, "lawyer": 18, "court": 8, "judge": 16, "legal_case": 100, "party": 150}.items():
    check(len(DATA[t]) == n, f"{t}: expected {n} rows, got {len(DATA[t])}")
for t, (lo, hi) in {"hearing": (300, 420), "case_note": (200, 300), "document": (120, 185), "time_entry": (500, 720),
                    "invoice": (95, 150), "payment": (110, 190)}.items():
    check(lo <= len(DATA[t]) <= hi, f"{t}: {len(DATA[t])} rows outside ~{lo}-{hi}")
check(Counter(C["case_type"] for C in cases) == Counter({"Civil": 35, "Criminal": 30, "Property": 20, "Family": 15}), "case mix")
check(sum(C["status"] == "Closed" for C in cases) == 30, "30% closed")

# 16.2 PK / UNIQUE / every row passes the row validator (enums, formats, FKs, row-level dates)
for t, rows in DATA.items():
    keys = [tuple(r[c] for c in PK[t]) for r in rows]
    check(len(keys) == len(set(keys)), f"{t}: duplicate PK")
    for u in UNIQUE.get(t, []):
        check(len({r[u] for r in rows}) == len(rows), f"{t}: duplicate {u}")
    for r in rows:
        for p in row_problems(t, r):
            failures.append(f"{t} {tuple(r[c] for c in PK[t])}: {p}")

# 16.3 clients / lawyers
ph = Counter(p["client_id"] for p in client_phones)
check(all(1 <= ph[c["client_id"]] <= 3 for c in clients), "1-3 phones per client")
for C in cases:
    check(CLIENT[C["client_id"]]["reg_date"] <= C["filing_date"], f"case {C['case_id']}: client registered after filing")
check(all(any(C["client_id"] == c["client_id"] for C in cases) for c in clients), "every client has a case")
check(sum(l["supervisor_id"] is None for l in lawyers) == 3, "exactly 3 senior partners")
by_enr = sorted(lawyers, key=lambda l: l["enrollment_date"])
check(all(a["hourly_rate"] >= b["hourly_rate"] for a, b in zip(by_enr, by_enr[1:])), "rate rises with seniority")
check(all(1500 <= l["hourly_rate"] <= 12000 for l in lawyers), "hourly_rate within INR 1,500-12,000 (data spec)")
check(all(0.5 <= e["hours"] <= 8 for e in time_entries), "time entries 0.5-8 hours (data spec)")
sc_ = Counter(s["lawyer_id"] for s in lawyer_specs)
check(all(1 <= sc_[l["lawyer_id"]] <= 3 for l in lawyers), "1-3 specializations per lawyer")

# 16.4 assignments
match = 0
for C in cases:
    A = [a for a in assignments if a["case_id"] == C["case_id"]]
    check(sum(a["role"] == "Lead" for a in A) == 1, f"case {C['case_id']}: exactly one Lead")
    check(sum(a["role"] == "Associate" for a in A) <= 2, f"case {C['case_id']}: 0-2 Associates")
    match += C["case_type"] in SPEC_OF[C["lead"]]
check(match >= 85, f"lead specialization match {match}% < 85%")

# 16.5 hearings & status logic
up7 = 0
for C in cases:
    H = sorted((h for h in hearings if h["case_id"] == C["case_id"]), key=lambda h: h["hearing_no"])
    check([h["hearing_no"] for h in H] == list(range(1, len(H) + 1)), f"case {C['case_id']}: hearing numbering")
    check(all(a["hearing_date"] < b["hearing_date"] for a, b in zip(H, H[1:])), f"case {C['case_id']}: dates increase")
    check(all(a["next_date"] == b["hearing_date"] for a, b in zip(H, H[1:])) and (not H or H[-1]["next_date"] is None),
          f"case {C['case_id']}: next_date chain")
    pastH = [h for h in H if h["hearing_date"] <= REF]
    futH = [h for h in H if h["hearing_date"] > REF]
    finals = [h for h in H if h["outcome"] in FINAL_OUTCOMES]
    if C["status"] == "Closed":
        check(bool(H) and not futH and H[-1]["outcome"] in FINAL_OUTCOMES and len(finals) == 1,
              f"case {C['case_id']}: closed case must end with a final outcome")
        check(C["closing_date"] == H[-1]["hearing_date"], f"case {C['case_id']}: closing_date = last hearing")
    else:
        check(not finals and C["closing_date"] is None and len(futH) == 1, f"case {C['case_id']}: open case shape")
        if C["status"] == "Open":
            check(not pastH, f"case {C['case_id']}: Open => no past hearing")
        elif C["status"] == "Adjourned":
            check(bool(pastH) and pastH[-1]["outcome"] == "Adjourned", f"case {C['case_id']}: Adjourned logic")
        else:
            check(bool(pastH) and pastH[-1]["outcome"] in ("Interim Relief Granted", "Order Reserved"),
                  f"case {C['case_id']}: In Progress logic")
        up7 += any(REF < h["hearing_date"] <= REF + timedelta(days=7) for h in futH)
n_open = sum(C["status"] != "Closed" for C in cases)
check(0.07 <= up7 / n_open <= 0.13, f"{up7}/{n_open} open cases with a hearing in the next 7 days (~10% expected)")

# 16.6 notes
for n in notes:
    check(n["created_on"] <= (CASE[n["case_id"]]["closing_date"] or REF), f"note {n['note_id']} after closing")

# 16.7 documents & text-to-row consistency & gold
near = 0
for d, g in zip(documents, gold):
    C = CASE[d["case_id"]]
    p = OUT / d["file_path"]
    check(p.exists(), f"doc {d['doc_id']}: file missing")
    text = p.read_text(encoding="utf-8")
    n_w = wc(text)
    check(300 <= n_w <= 900, f"doc {d['doc_id']} ({d['doc_type']}): {n_w} words")
    check(d["content_text"] == text, f"doc {d['doc_id']}: content_text != documents/<doc_id>.txt")
    check(g["doc_id"] == d["doc_id"] and g["doc_type"] == d["doc_type"] and g["case_type"] == C["case_type"],
          f"doc {d['doc_id']}: gold header mismatch")
    case_party_names = {PARTY[cp["party_id"]]["name"] for cp in case_parties if cp["case_id"] == C["case_id"]}
    check(len(g["parties"]) >= 1, f"doc {d['doc_id']}: no parties")
    for nm in g["parties"]:
        check(nm in case_party_names, f"doc {d['doc_id']}: party '{nm}' not a party of case {C['case_id']}")
        check(nm in text, f"doc {d['doc_id']}: party '{nm}' missing in text")
    ctx = doc_specs[d["doc_id"] - 1]["ctx"]
    recorded = {dd.isoformat() for dd, s in ctx.dates if s in text}
    found = set()
    for m_ in DATE_RE_NUM.finditer(text):
        found.add(date(int(m_.group(3)), int(m_.group(2)), int(m_.group(1))).isoformat())
    for m_ in DATE_RE_LONG.finditer(text):
        found.add(date(int(m_.group(3)), MONTHS.index(m_.group(2)) + 1, int(m_.group(1))).isoformat())
    check(found == set(g["dates"]) == recorded, f"doc {d['doc_id']}: dates in text {sorted(found ^ set(g['dates']))} not in gold")
    check(set(CITE_RE.findall(text)) == set(g["citations"]), f"doc {d['doc_id']}: citation mismatch")
    for s in g["sections"]:
        check(s in text, f"doc {d['doc_id']}: section '{s}' missing")
    for c in g["clauses"]:
        check(c in CLAUSES and c.upper() in text, f"doc {d['doc_id']}: clause '{c}' missing")
    if d["doc_type"] in ("Contract", "Sale Deed", "Lease Agreement"):
        check(len(g["clauses"]) >= 3 and "notice" in text.lower(), f"doc {d['doc_id']}: clauses / notice period")
        check(bool(re.search(r"Rs\. [\d,]+/-", text)), f"doc {d['doc_id']}: consideration in INR")
    if d["doc_type"] == "FIR":
        check(any("IPC" in s or "BNS" in s for s in g["sections"]), f"doc {d['doc_id']}: FIR without IPC/BNS section")
        check(C["facts"]["fir_no"] in text and C["facts"]["ps"] in text, f"doc {d['doc_id']}: FIR no / PS")
    if d["doc_type"] in ("Order", "Judgment", "Affidavit", "Petition"):
        check(C["court_case_no"] in text, f"doc {d['doc_id']}: case number missing")
    if d["doc_type"] in ("Order", "Judgment"):
        H = IDX["hearing"][(d["case_id"], d["hearing_no"])]
        check(JUDGE[H["judge_id"]]["name"] in text, f"doc {d['doc_id']}: judge name missing")
        check(H["hearing_date"].isoformat() in g["dates"], f"doc {d['doc_id']}: hearing date missing")
        check((H["outcome"] in FINAL_OUTCOMES) == (d["doc_type"] == "Judgment"), f"doc {d['doc_id']}: order/judgment vs outcome")
        check(len(g["citations"]) >= 1, f"doc {d['doc_id']}: no citation")
        check(d["upload_date"] >= H["hearing_date"], f"doc {d['doc_id']}: uploaded before the hearing")
    if g["deadline_date"]:
        dl = date.fromisoformat(g["deadline_date"])
        check(g["deadline_date"] in g["dates"], f"doc {d['doc_id']}: deadline not in text")
        diff = (dl - d["upload_date"]).days
        near += 0 <= diff <= 14
        check(g["urgency_flag"] == (0 <= diff <= 7), f"doc {d['doc_id']}: urgency flag")
    else:
        check(g["urgency_flag"] is False, f"doc {d['doc_id']}: urgency without deadline")
check(0.17 <= near / len(documents) <= 0.23, f"{near}/{len(documents)} docs with deadline within 14 days (~20% expected)")
check(sum(1 for l in open(OUT / "nlp_gold.jsonl", encoding="utf-8")) == len(documents), "gold line count")

# 16.8 billing
groups = defaultdict(int)
for e in time_entries:
    groups[(e["case_id"], e["work_date"].year, e["work_date"].month)] += fee_paise(e)
billed = set()
for v in invoices:
    pm = v["issue_date"] - timedelta(days=v["issue_date"].day)          # billing month = month before issue
    key = (v["case_id"], pm.year, pm.month)
    check(key in groups and groups[key] == v["_sub"], f"invoice {v['invoice_id']}: subtotal != SUM(hours*rate) of billing month")
    check(key not in billed, f"invoice {v['invoice_id']}: billing month invoiced twice")
    check(v["period_start"] == date(pm.year, pm.month, 1) and v["period_end"] == pm,
          f"invoice {v['invoice_id']}: billing period != month before issue_date")
    billed.add(key)
    paid = PAID_SUM[v["invoice_id"]]
    check(paid <= v["_tot"], f"invoice {v['invoice_id']}: overpaid")
    exp = ("Paid" if paid == v["_tot"] else "Partially Paid" if paid > 0 else
           "Overdue" if v["due_date"] < REF else "Unpaid")
    check(v["status"] == exp, f"invoice {v['invoice_id']}: status {v['status']} != {exp}")
check({k for k in groups if (k[1], k[2]) < (REF.year, REF.month)} == billed, "every past billing month invoiced exactly once")
pn = defaultdict(list)
for p in payments:
    pn[p["invoice_id"]].append(p["payment_no"])
check(all(sorted(v) == list(range(1, len(v) + 1)) for v in pn.values()), "payment_no sequence")

# 16.9 users
rc = Counter(u["role"] for u in users)
check(rc == Counter({"admin": 2, "lawyer": 18, "client": 60}), f"user roles {rc}")
check({u["lawyer_id"] for u in users if u["lawyer_id"]} == set(LAWYER), "one user per lawyer")
check({u["client_id"] for u in users if u["client_id"]} == set(CLIENT), "one user per client")
for pt, u in list(zip(plaintext, users))[:6]:
    check(bcrypt.checkpw(pt["password"].encode(), u["password_hash"].encode()), f"bcrypt verify {u['username']}")

# 16.10 invalid rows are genuinely invalid and absent from main CSVs
for t, rows in INVALID.items():
    check(3 <= len(rows) <= 5, f"invalid_rows/{t}: {len(rows)} rows")
    main_rows = {tuple(cell(r.get(c)) for c in COLUMNS[t]) for r in DATA[t]}
    for r in rows:
        check(tuple(cell(r.get(c)) for c in COLUMNS[t]) not in main_rows, f"invalid {t} row present in main CSV")
        check(bool(row_problems(t, r, external=True)), f"invalid {t} row not detected: {r['violation']}")

# 16.11 LF line endings on every OS: the repository stores LF (.gitattributes), so CRLF output (Windows text
# mode, csv's default \r\n) would show every generated file as modified after each `make seed`
crlf = [str(p.relative_to(OUT)) for p in OUT.rglob("*") if p.is_file()
        and p.parent.name != "nlp_robustness" and p.name not in HAND_WRITTEN and b"\r" in p.read_bytes()]
check(not crlf, f"{len(crlf)} generated file(s) contain CR characters, e.g. {crlf[:3]}")

# --------------------------------------------------------------------------------------
# 17. README + summary
# --------------------------------------------------------------------------------------
counts = {t: len(DATA[t]) for t in LOAD_ORDER}
readme = f"""# Synthetic dataset - Legal Case Management & Document Analysis System

Generated by `scripts/generate_data.py` (seed 42). **Everything is fictional**: people, companies,
judges, case numbers and citations. Reference date ("today") = {REF.isoformat()}.

## Row counts

| table | rows | DFD store |
|---|---:|---|
""" + "\n".join(f"| {t} | {n} | {s} |" for (t, n), s in zip(counts.items(), [
    "D5", "D5", "D1", "D1", "D3", "D3", "D2", "D2", "D2", "D2", "D2", "D4", "D6", "D9", "D9", "D9", "security"])) + f"""

Plus: `documents/` ({len(documents)} raw texts, D7), `nlp_gold.jsonl` ({len(gold)} lines, D8 ground truth),
`invalid_rows/` (3-5 bad rows per table), `users_plaintext.csv` (demo logins).

## Layout

```
data/csv/<table>.csv          one CSV per table, header row, ISO dates, empty cell = NULL
data/documents/<doc_id>.txt   full document text (file_format column = original format of the upload)
data/nlp_gold.jsonl           gold annotations - YOUR NLP PIPELINE MUST NOT READ THIS FILE
data/invalid_rows/*.csv       deliberately bad rows + 'violation' column (validation demo)
data/users_plaintext.csv      username,password for demo logins only
```

## How to load (PostgreSQL)

From the project root: `make reset && make seed`. `scripts/load_data.sh` copies every CSV in foreign-key
order inside one transaction as the table owner (all validation triggers fire; auditing is suspended for
the bulk load), then resets every identity sequence. `tests/db/validation_demo.sql` replays
`invalid_rows/*.csv` row by row and shows the exact error each one raises.

## Rules guaranteed (asserted by the generator's self-check)

* Exactly 3 senior partners (supervisor_id NULL); every other lawyer is supervised by someone enrolled
  earlier; hourly_rate (INR 1,500-12,000) never decreases with seniority; bar_id year = enrollment year.
* Case mix 35 Civil / 30 Criminal / 20 Property / 15 Family; 30 Closed. Court fits case type
  (Family -> Family Court; Criminal -> Magistrate / Sessions (District) / High Court).
* Exactly one Lead per case, 0-2 Associates, assigned_date >= filing_date; Lead's specialization matches
  the case type in {match}% of cases.
* Notes and time entries are written only by lawyers assigned to the case, on/after their assigned_date.
* Hearings: numbered 1..n, strictly increasing dates, all after filing_date; next_date of n = date of n+1;
  outcome is NULL exactly for future hearings; Closed cases end with a final outcome and
  closing_date = last hearing_date. Status logic: Open = no past hearing; Adjourned = last past outcome
  Adjourned; In Progress = last past outcome Interim Relief Granted / Order Reserved. {up7} of {n_open}
  open cases have a hearing between {(REF + timedelta(days=1)).isoformat()} and {(REF + timedelta(days=7)).isoformat()}.
* Documents: FIR only on Criminal, Sale Deed / Lease only on Property, Petition (divorce / custody) only on
  Family, Contract only on Civil; Orders / Judgments carry the hearing_no that produced them;
  upload_date >= filing_date. Every text is 300-900 words; every party name, date, section, citation and
  clause in nlp_gold.jsonl appears verbatim in the text, and every date in the text is in the gold.
  {near} of {len(documents)} documents ({100 * near / len(documents):.0f}%) contain a deadline within 14 days of upload;
  urgency_flag = deadline within 7 days of upload.
* Billing: invoice covers the calendar month before issue_date (period_start..period_end) (issued on day 1-5 of the next month);
  subtotal = SUM(hours x lawyer.hourly_rate) of that case's time entries in that month; gst = 18%;
  total = subtotal + gst; due_date = issue_date + 30. Work done in {MONTHS[REF.month - 1]} {REF.year} is not yet billed.
  SUM(payments) <= total; status = Paid / Partially Paid / Overdue (nothing paid, due_date < {REF.isoformat()}) / Unpaid.
* app_user: 2 admins, one user per lawyer, one per client; bcrypt hashes (cost 12, deterministic salts
  so the output is reproducible - do not reuse this salting scheme in production).

## nlp_gold.jsonl schema

`{{doc_id, case_type, doc_type, parties[], dates[] (ISO), sections[], citations[], clauses[],
deadline_date (ISO or null), urgency_flag}}` - sections and citations are the exact surface strings,
e.g. "Section 420 IPC", "Section 318 BNS", "(2019) 4 SCC 123".
"""
(OUT / "README.md").write_text(readme, encoding="utf-8", newline="\n")

print(f"\n{'table':<24}{'rows':>8}")
print("-" * 32)
for t, n in counts.items():
    print(f"{t:<24}{n:>8}")
print("-" * 32)
print(f"{'documents/*.txt':<24}{len(documents):>8}")
print(f"{'nlp_gold.jsonl':<24}{len(gold):>8}")
print(f"{'invalid_rows (total)':<24}{sum(len(v) for v in INVALID.values()):>8}")
print(f"\nlead-spec match {match}% | open cases with hearing in next 7 days {up7}/{n_open} | "
      f"docs with deadline <=14 days {near}/{len(documents)} | output: {OUT}")
if failures:
    print(f"\nSELF-CHECK FAILED: {len(failures)} problem(s)", file=sys.stderr)
    for f_ in failures[:60]:
        print("  - " + f_, file=sys.stderr)
    sys.exit(1)
print("\nSELF-CHECK PASSED: all rules hold.")
