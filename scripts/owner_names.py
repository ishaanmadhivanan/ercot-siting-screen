"""
owner_names.py  --  the owner name that may be published for a parcel

Property rolls often list people next to a company: co-owners ("Ridge Farm LLC
& Smith John"), mailing contacts ("... C/O John Smith"), trustees, and the
person a bank or the United States holds land for. public_name() keeps the
company or government name and drops the person. When the two can't be told
apart it returns "" and only the owner type is shown.

Used by scripts/web/build_parcels.py and scripts/connector/build_data.py.
"""
from __future__ import annotations

import re

# words that mark a registered business
ENTITY = (r"(?:L\.? ?L\.? ?C|L\.C|LC|L\.? ?P|L\.? ?L\.? ?P|LLLP|FLP|LTD|LIMITED|INC|INCORPORATED|CORP|CORPORATION|COMPANY|"
          r"PARTNERSHIP|PARTNERS|HOLDINGS|BANK|COOP|COOPERATIVE|ASSOCIATION|ASSN|FOUNDATION|CHURCH|PLC)")
ENTITY_RE = re.compile(rf"(?<![A-Z]){ENTITY}(?![A-Z])\.?")
CONTACT = re.compile(r"\s*(?:\bC/O\b|\bC O\b|\bATTN\b|(?<!\d)%|\bFBO\b|\bF/B/O\b|\bFOR BENEFIT OF\b).*$")
HELD_FOR = re.compile(r"\bIN TRUST\b|\bTRUST(?:EE)? FOR\b|\bTR FBO\b")
TRIBAL = re.compile(r"\b(BAND|TRIBES?|TRIBAL|INDIANS?|NATION|RESERVATION|CHOCTAW)\b")
US = re.compile(r"\b(USA|U ?S ?A|UNITED STATES)\b")
# a person's own trust, estate or retirement account, whoever administers it
PERSONAL = re.compile(r"\b(REVOCABLE|IRREVOCABLE|REVOC|REV TR(?:UST)?|IRR TR|LIVING TR(?:UST)?|TESTAMENTARY|FAM(?:ILY)? TR(?:UST)?S?|"
                      r"ESTATE OF|EST OF|LIFE EST(?:ATE)?|HEIRS OF|TRUSTEES?|TRSTEE|TRTEE|TTEE|CUSTODIAN|CUST|IRA|U/W/O|DECEASED)\b")
TRUST_WORD = re.compile(r"\b(TRUST|TR|ESTATE|HEIRS?)\b")
PUBLIC_BOARD = re.compile(r"\b(TOWNSHIP|TWP|COLLEGE|UNIVERSITY|SCHOOL|CHURCH|COUNTY|CITY|STATE OF)\b")
SEP = re.compile(r"\s*(?:&|;|,|/|\bAND\b|\+)\s*")
# words that show a name is a business or a place, not a person
BUSINESS = re.compile(r"\b(RANCH(?:ES)?|FARMS?|LANDS?|CATTLE|LIVESTOCK|TIMBER(?:LANDS?)?|OIL|GAS|COAL|MINING|MINERALS|ENERGY|POWER|PROPERT(?:Y|IES)|"
                      r"INVESTMENTS?|ENTERPRISES?|VENTURES?|RESOURCES|DEVELOPMENT|REALTY|REAL|SONS?|BROS|BROTHERS|FAMILY|GROUP|MANAGEMENT|"
                      r"SAND|GRAVEL|LUMBER|PAPER|FOREST|WATER|RIVER|CREEK|LAKE|HILLS?|VALLEY|MOUNTAIN|HUNTING|CLUB|SERVICES?|CONSTRUCTION|"
                      r"EQUIPMENT|INDUSTRIES|ELECTRIC|RAILROAD|RAILWAY|DAIRY|ORCHARDS?|NURSERY|GROVES?|PLANTATION|ACRES|ESTATES|HOMES|"
                      r"BUILDERS|CAPITAL|EQUITY|ASSOCIATES|TRADING|SUPPLY|MILLS?|GIN|FARMERS|MERCHANTS|FIRST|NATIONAL|SAVINGS|INSURANCE|LIFE)\b")
# words after the business name that are part of its legal description, not another owner
LEGAL_TAIL = re.compile(r"^(?:A|AN|THE|ET ?AL|ETAL|TX|TEXAS|DELAWARE|OHIO|LMT|LTD|PTN|GENERAL|LIMITED|LIABILITY|PARTNERSHIP|COMPANY|"
                        r"SERIES|N ?A|NA|INC|LLC|LP|CORP|OF|INT|INTEREST|UND|UNDIV|[IVX]+|\d[\d/.%]*|[()*#.\s-])+$")
# "Smith John A", "Smith John Jr": a person, not the start of a company name
PERSON = re.compile(r"^[A-Z'-]{3,} [A-Z'-]{2,}(?: [A-Z'-]{2,})? (?:[A-Z]|JR|SR|II|III|IV)$|\b(?:JR|SR)$")


def _tidy(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip(" ,;&/+-*")


def public_name(name: str, kind: str) -> str:
    """Publishable owner name; kind is the owner type code (G government, C company, others are never named)."""
    raw = re.sub(r"\s+", " ", str(name or "")).strip()
    if kind not in ("G", "C") or not raw:
        return ""
    up = raw.upper()
    if US.search(up) and HELD_FOR.search(up):
        if TRIBAL.search(up) and not re.match(r"(?!U ?S|USA|UNITED)[A-Z]", up):
            return raw
        return "Usa In Trust"
    cut = CONTACT.search(up)
    if cut:
        raw, up = _tidy(raw[:cut.start()]), up[:cut.start()].strip()
        if not up:
            return ""
    if kind == "G":
        if PERSONAL.search(up) and not PUBLIC_BOARD.search(up):
            return ""
        return _tidy(raw)

    if PERSONAL.search(up) and not (PUBLIC_BOARD.search(up) and "TRUSTEE" in up):
        return ""
    if "/" in up:                                     # some counties write people as "Smith/John & Mary/FLP"
        return ""
    hits = list(ENTITY_RE.finditer(up))
    if not hits:
        return ""
    words = up.split()
    if up.startswith("CHURCH") and all(h.group().strip(".") == "CHURCH" for h in hits) and not re.match(r"CHURCH (OF|IN|ON|AT)\b", up):
        return ""                                     # the surname Church
    if len(hits) == 1:
        h = hits[0]
        if h.group() == "L P" and len(words) <= 3:
            return ""                                 # could be a person's initials
    # drop co-owners listed after the last business name
    end = hits[-1].end()
    tail = up[end:].strip()
    if tail and SEP.match(tail) and not LEGAL_TAIL.match(SEP.sub(" ", tail).strip() or "A"):
        raw, up = raw[:end], up[:end]
    # someone listed before the business: a company name can start this way too, so don't publish either
    segs, first = [], 0
    for m in SEP.finditer(up):
        if ENTITY_RE.match(up, m.end()) and m.group().strip() == ",":
            continue                                  # "Smith Properties II, LLC": the comma belongs to the name
        segs.append(up[first:m.start()]); first = m.end()
    segs.append(up[first:])
    for seg in segs:
        t = re.sub(r"[.]", "", seg).strip()
        if ENTITY_RE.search(seg):
            continue
        if PERSON.search(t) and not BUSINESS.search(t) or TRUST_WORD.search(t):
            return ""
        if len(segs) > 1 and len(t.split()) >= 2 and not BUSINESS.search(t) and not re.search(r"\d", t):
            return ""
    out = _tidy(raw)
    return out if ENTITY_RE.search(out.upper()) else ""
