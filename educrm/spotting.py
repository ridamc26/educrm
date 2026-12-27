"""Spot contact details in a message, however they are written.

`hide_contacts` blacks out what a student typed, before anyone in the office reads it.
`outgoing_leak` stops a counsellor moving a student to a personal phone or inbox, also when
the number is in words, in another script, dressed up with symbols or split into halves.
"""
from __future__ import annotations

import itertools
import re
import unicodedata
from dataclasses import dataclass
from typing import NamedTuple

from .contacts import DOT, mask_text, normalise_email, normalise_phone

HIDDEN = DOT * 8


class Spot(NamedTuple):
    start: int
    end: int
    kind: str  # phone, email, name (a social media name), id (Aadhaar, PAN, bank card)
    value: str  # empty when it should be hidden but not kept


# ---- reading digits ---------------------------------------------------------

_DIGIT_WORDS = {
    "0": "zero oh shunya sunya shunno शून्य ज़ीरो जीरो", "1": "one ek एक", "2": "two do dui दो", "3": "three teen tin तीन", "4": "four char chaar चार",
    "5": "five panch paanch पाँच पांच", "6": "six chhe chhah chah choy chhoy छह छः छे", "7": "seven saat sat shat सात", "8": "eight aath aat ath आठ", "9": "nine nau noy नौ"}
_TWO_DIGIT_WORDS = """\
10 ten दस das dus, 11 eleven ग्यारह gyarah gyaarah, 12 twelve बारह barah baarah, 13 thirteen तेरह terah, 14 fourteen चौदह chaudah chauda, 15 fifteen पंद्रह पन्द्रह pandrah pandra,
16 sixteen सोलह solah sola, 17 seventeen सत्रह satrah satra, 18 eighteen अठारह अट्ठारह atharah athara, 19 nineteen उन्नीस unnis unnees, 20 twenty बीस bees bis, 21 इक्कीस ikkis ikkees,
22 बाईस बाइस bais baais, 23 तेईस तेइस teis teees, 24 चौबीस chaubis chaubees, 25 पच्चीस pachchis pachees pachis, 26 छब्बीस chhabbis chabbis chhabbees, 27 सत्ताईस सत्ताइस sattais sattaees,
28 अट्ठाईस अट्ठाइस अठ्ठाईस attais atthais atthaees, 29 उनतीस उन्तीस untis unatis untees, 30 thirty तीस tees tis, 31 इकतीस इकत्तीस ikattis iktis ikattees, 32 बत्तीस battis battees,
33 तैंतीस taintis tetis taintees, 34 चौंतीस chauntis chautis chauntees, 35 पैंतीस paintis pentis paintees, 36 छत्तीस chhattis chattis chhattees, 37 सैंतीस saintis sentis saintees,
38 अड़तीस adtis artis adtees, 39 उनतालीस untalis unchalis untalees, 40 forty fourty चालीस chalis chalees, 41 इकतालीस iktalis iktalees, 42 बयालीस bayalis byalis bayalees,
43 तैंतालीस taintalis tetalis taintalees, 44 चौवालीस चवालीस chauvalis chavalis chauwalis, 45 पैंतालीस paintalis pentalis paintalees, 46 छियालीस chhiyalis chiyalis chhiyalees,
47 सैंतालीस saintalis sentalis saintalees, 48 अड़तालीस adtalis artalis adtalees, 49 उनचास unchas unanchas, 50 fifty पचास pachas pachaas, 51 इक्यावन ikyavan ikyawan, 52 बावन bavan bawan,
53 तिरपन तिरेपन tirpan tirepan, 54 चौवन चव्वन chauvan chauwan chavvan, 55 पचपन pachpan, 56 छप्पन chhappan chappan, 57 सत्तावन sattavan sattawan, 58 अट्ठावन अठ्ठावन atthavan atthawan attavan,
59 उनसठ unsath unsat, 60 sixty साठ saath, 61 इकसठ iksath, 62 बासठ basath baasath, 63 तिरसठ तिरेसठ tirsath tiresath, 64 चौंसठ चौसठ chausath chaunsath, 65 पैंसठ painsath pensath,
66 छियासठ chhiyasath chiyasath, 67 सड़सठ sadsath sarsath, 68 अड़सठ adsath arsath, 69 उनहत्तर unhattar, 70 seventy सत्तर sattar, 71 इकहत्तर ikhattar, 72 बहत्तर bahattar, 73 तिहत्तर tihattar,
74 चौहत्तर chauhattar, 75 पचहत्तर pachhattar pichhattar, 76 छिहत्तर chhihattar chihattar, 77 सतहत्तर satahattar sathattar, 78 अठहत्तर athhattar athattar, 79 उन्यासी उनासी unyasi unasi,
80 eighty अस्सी assi, 81 इक्यासी ikyasi, 82 बयासी bayasi, 83 तिरासी tirasi, 84 चौरासी chaurasi, 85 पचासी pachasi, 86 छियासी chhiyasi chiyasi, 87 सत्तासी satasi sattasi,
88 अट्ठासी अठासी atthasi athasi, 89 नवासी navasi, 90 ninety नब्बे nabbe navve, 91 इक्यानवे इक्यानबे ikyanve ikyanave, 92 बानवे बानबे banve baanve, 93 तिरानवे तिरानबे tiranve,
94 चौरानवे चौरानबे chauranve, 95 पचानवे पंचानवे पंचानबे pachanve panchanve, 96 छियानवे छियानबे chhiyanve chiyanve, 97 सत्तानवे सत्तानबे sattanve satanve, 98 अट्ठानवे अट्ठानबे अठानवे atthanve athanve,
99 निन्यानवे निन्यानबे ninyanve ninyanave"""
_OTHER_DIGIT_WORDS = """\
0 sonne sunna poojyam poojiyam ಸೊನ್ನೆ సున్నా பூஜ்யம் பூஜ்ஜியம் പൂജ്യം শূন্য શૂન્ય ਸਿਫ਼ਰ صفر, 1 ondu okati onnu ondru ಒಂದು ఒకటి ஒன்று ഒന്ന് এক એક ਇੱਕ ایک, 2 eradu rendu randu irandu ಎರಡು రెండు இரண்டு രണ്ട് দুই दोन બે ਦੋ دو,
3 mooru moodu moonu moonnu moondru ಮೂರು మూడు மூன்று മൂന്ന് তিন ત્રણ ਤਿੰਨ تین, 4 nalku nalugu naalu naangu ನಾಲ್ಕು నాలుగు நான்கு നാല് চার ચાર ਚਾਰ چار, 5 aidu anju aindhu anchu ಐದು ఐదు ஐந்து അഞ്ച് পাঁচ पाच પાંચ ਪੰਜ پانچ,
6 aaru ಆರು ఆరు ஆறு ആറ് ছয় सहा છ ਛੇ چھ, 7 elu edu ezhu yezhu ಏಳು ఏడు ஏழு ഏഴ് সাত સાત ਸੱਤ سات, 8 entu enimidi ettu ಎಂಟು ఎనిమిది எட்டு എട്ട് আট આઠ ਅੱਠ آٹھ,
9 ombattu tommidi onbadhu ombodhu onpathu ಒಂಬತ್ತು తొమ్మిది ஒன்பது ഒമ്പത് নয় नऊ નવ ਨੌਂ نو"""
DIGITS = {unicodedata.normalize("NFKC", w): d for d, words in [*_DIGIT_WORDS.items(), *(line.split(maxsplit=1) for line in _OTHER_DIGIT_WORDS.replace("\n", " ").split(",")), *(line.split(maxsplit=1) for line in _TWO_DIGIT_WORDS.replace("\n", " ").split(","))] for w in words.split()}
TENS = set("twenty thirty forty fourty fifty sixty seventy eighty ninety".split())  # "ninety eight" is 98
MEASURES = set("hundred thousand lakh lakhs lac lacs crore crores percent marks years year minutes days months seats हज़ार हजार लाख करोड़ सौ".split())
REPEATS = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3}
JOINERS = set("and then aur phir fir or plus dash hyphen space dot point comma n next followed by after that ke baad uske और फिर".split())

_LETTER = r"(?:[^\W\d_]|[\u0900-\u0dff])"
_TOKEN = re.compile(rf"(\d+)|({_LETTER}+)|((?:(?!\d|{_LETTER}).)+)", re.S)
_GROUPED = r"\d{1,3}(?:,\d{2,3})*,\d{3}"  # 6,20,000 or 620,000
_AMOUNT = re.compile(rf"(?<![\d,]){_GROUPED}(?:\.\d+)?(?![\d,])|\d+(?:\.\d+)?\s*(?:/-|%|percent|lakhs?\b|crores?\b|rupees\b)|(?:₹|\brs\b\.?|\binr\b)\s*\d{{1,5}}00\b")
_COMMAS = re.compile(r"(?<![\d,])\d{2},\d{3}[\s\-]+\d{2},\d{3}(?![\d,])")  # 98,765 43,210
_DATE = re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])([/.\-])(?:0?[1-9]|1[0-2])\1(?:19|20)\d\d(?!\d)|(?<!\d)20\d\d-[01]\d-[0-3]\d(?!\d)|(?<!\d)\d{1,2}[:.]\d{2}\s*(?:am|pm)\b|(?<!\d)\d{1,2}:\d{2}(?!\d)|(?<!\d)\d{1,2}\s*(?:am|pm)\b")
_LOOKALIKE = re.compile(r"(?<![^\W_])(?=(?:[^\W\d_|]*\d){3})[\doil|sbz]{4,13}(?![^\W_])")  # letters that pass for digits: 98765432IO
_AS_DIGITS = str.maketrans("oil|sbz", "0111582")


def _plain(text: str) -> tuple[str, list[int]]:
    """Lower case, ordinary digits, no invisible characters, and where each character came from."""
    out, at = [], []
    for i, ch in enumerate(text):
        if unicodedata.category(ch) in ("Cf", "Me") or ch == "\ufe0f":
            continue
        digit = unicodedata.digit(ch, None)
        for c in str(digit) if digit is not None else unicodedata.normalize("NFKC", ch).lower():
            out.append(c)
            at.append(i)
    at.append(len(text))
    return _LOOKALIKE.sub(lambda m: m.group().translate(_AS_DIGITS) if sum(c.isdigit() for c in m.group()) >= 0.6 * len(m.group()) else m.group(), "".join(out)), at


@dataclass
class _Group:
    digits: str
    start: int
    end: int
    gap: str  # what stands between this group and the one before
    words: int = 0  # how many words spell it: none for ordinary digits


def _runs(text: str, strict: bool) -> list[list[_Group]]:
    """Digits that follow one another with nothing but spaces, symbols or small joining words between."""
    fixed = [m.span() for pattern in (_AMOUNT, _DATE) for m in pattern.finditer(text)]
    fixed = [(s, e) for s, e in fixed if sum(c.isdigit() for c in text[s:e]) < 9]  # nobody quotes a nine-digit fee
    runs: list[list[_Group]] = [[]]
    gap, times, tokens = "", 1, list(_TOKEN.finditer(text))
    for k, m in enumerate(tokens):
        number, word, other = m.groups()
        if other is not None:
            gap += other
            continue
        if word is not None and word in REPEATS:
            times, gap = REPEATS[word], gap + " "
            continue
        if word is not None and word in JOINERS and len(gap) < 16:
            gap += " " + word + " "
            continue
        digits = number if word is None else DIGITS.get(word)
        if word is not None and digits and k + 2 < len(tokens) and tokens[k + 1].group().isspace() and tokens[k + 2].group(2) in MEASURES:  # "ten lakh", "ninety percent"
            digits = None
        if number and any(s <= m.start() < e for s, e in fixed):
            digits = None
        if number and len(number) <= 4:  # "10th", "A4", "2nd": part of a word, unless the word is a digit too
            for near in (tokens[k - 1] if k else None, tokens[k + 1] if k + 1 < len(tokens) else None):
                if near and near.group(2) and near.group(2) not in DIGITS and near.group(2) not in REPEATS and near.group(2) not in JOINERS:
                    digits = None
        if digits is None:
            runs.append([])
            gap, times = "", 1
            continue
        if word is not None or times > 1:
            digits = digits[0] * times + digits[1:]
        last = runs[-1][-1] if runs[-1] else None
        if last and word is not None and len(digits) == 1 and digits != "0" and gap.strip() in ("", "-") and text[last.start:last.end] in TENS:
            last.digits, last.end, last.words, gap, times = last.digits[0] + digits, m.end(), 2, "", 1
            continue
        listed = last and not strict and word is None and not last.words and re.search(r"[,;]\s|\n", gap) and len(last.digits) <= 2 and len(digits) <= 2  # "80, 90, 85": marks
        if last and (len(gap) > 24 or listed):
            runs.append([])
        runs[-1].append(_Group(digits, m.start(), m.end(), gap if runs[-1] else "", int(word is not None)))
        gap, times = "", 1
    return [r for r in runs if r]


def _phones(text: str, strict: bool) -> list[tuple[int, int, str]]:
    """(start, end, number) for each phone number. The number is empty if it is not certain enough to keep."""
    found = []
    for run in _runs(text, strict):
        i = 0
        while i < len(run):
            digits, hit = "", None
            for j in range(i, len(run)):
                digits += run[j].digits
                if len(digits) > 13:
                    break
                plus = run[i].start > 0 and text[run[i].start - 1] == "+"
                number = normalise_phone(("+" if plus else "") + digits) if len(digits) >= 10 else None
                if number:
                    hit = (run[i].start - plus, run[j].end, number, j)
                    break
            if not hit:
                i += 1
                continue
            start, end, number, j = hit
            group = run[i:j + 1]
            if len(group) > 4 and all(len(g.digits) < 3 and int(g.digits) < 32 for g in group) and any(len(g.digits) == 2 for g in group) and any("," in g.gap for g in group):
                i = j + 1  # "at 9, 10, 11, 12, 2, 3 and 4": times
                continue
            usual = not any(g.words for g in group) and all(re.fullmatch(r"[\s\-.()]*", g.gap) for g in group[1:]) and not (len(group) > 3 and all(len(g.digits) == 2 for g in group))
            if start and text[start - 1] == "(" and ")" in text[start:end]:
                start -= 1
            found.append((start, end, number if usual else ""))
            i = j + 1
    return found


# ---- email addresses, social media names, identity numbers ---------------------

_MAIL_HOSTS = r"(?:gmail|googlemail|yahoo|ymail|hotmail|outlook|rediff(?:mail)?|icloud|proton(?:mail)?|aol|zoho(?:mail)?)"
_AT = r"\s*(?:@|\(at\)|\[at\]|\{at\}|\bat the rate(?: of)?\b)\s*"
_POINT = r"\s*(?:\.|\(dot\)|\[dot\]|\bdot\b|\s)\s*"
_EMAIL = re.compile(r"[a-z0-9._%+\-]+@[a-z0-9\-]+(?:\.[a-z0-9\-]+)+")
_DISGUISED_EMAIL = re.compile(
    rf"[a-z0-9][a-z0-9._%+\-]*{_AT}{_MAIL_HOSTS}(?:{_POINT}(?:com|co|in)\b)?"  # priya at the rate gmail, priya @ gmail . com
    rf"|[a-z0-9][a-z0-9._%+\-]*\s+at\s+[a-z0-9\-]+(?:\s*(?:\(dot\)|\[dot\]|\sdot\s)\s*|\.)(?:com|in|org|net|co)\b"  # priya at gmail dot com, but not "I study at Jadavpur. In class 12"
    rf"|[a-z0-9._%+\-]*{_MAIL_HOSTS}{_POINT}com\b")  # priyagmail com
_UPI = re.compile(r"(?<![\w.])[a-z0-9._\-]{2,}@[a-z]{2,}\b(?!\.\w|@)")
_AT_NAME = re.compile(r"(?<![\w.@])@[a-z0-9_][a-z0-9_.]{2,}")
_NETWORK = r"(?:insta(?:gram)?|ig|telegram|snap(?:chat)?|facebook|fb|messenger|twitter|linkedin|discord|skype|signal|threads)"
_NETWORK_NAME = re.compile(
    rf"\b{_NETWORK}\b[^.!?\n]{{0,18}}?(?:[:\-,=]|\bid\b|\bis\b|\bas\b|\bhandle\b|\bname\b|\bpar\b|\bpe\b|\bon\b)\W*(?=[a-z0-9_.]*[\d_.])[a-z0-9][a-z0-9_.]{{3,}}[a-z0-9_]"  # insta id is priya_nair
    rf"|\b{_NETWORK}\b[\s:]+(?=[a-z0-9_.]*[\d_])[a-z0-9][a-z0-9_.]{{3,}}[a-z0-9_]"  # insta priya_nair
    rf"|\b(?:my|mera|meri|mere)\s+(?:\w+\s+)?{_NETWORK}\b"  # my insta
    rf"|\b(?:dm|add|ping|follow|message|msg|text|find)\s+(?:me|mujhe)\s+(?:on|at|over|in)\s+{_NETWORK}\b"  # message me on Telegram
    rf"|(?<![a-z]){_NETWORK}\s+(?:par|pe)\s+(?:msg|message|baat|aao|aa jao)")
_LINK = re.compile(r"(?:https?://)?((?:[a-z0-9\-]+\.)+(?:com|in|org|net|me|co|io|app|ly|link|example|gl|chat|page|site|xyz)\b)(?:/\S*)?")

_TWELVE = re.compile(r"(?<!\d)[2-9]\d{3}([\s\-]?)\d{4}\1\d{4}(?!\d)")
_PAN = re.compile(r"(?<![a-z0-9])[a-z]{3}[abcfghljpt][a-z]\d{4}[a-z](?![a-z0-9])")
_CARD = re.compile(r"(?<!\d)[3-6]\d{3}([\s\-]?)\d{4}\1\d{4}\1\d{3,4}(?!\d)")


def _emails(text: str) -> list[tuple[int, int, str]]:
    found = [(m.start(), m.end(), m.group().strip(".")) for m in _EMAIL.finditer(text)]
    taken = [(s, e) for s, e, _ in found]
    for m in _DISGUISED_EMAIL.finditer(text):
        if not any(s < m.end() and m.start() < e for s, e in taken):
            found.append((m.start(), m.end(), ""))
    return found


def _aadhaar(text: str, m: re.Match) -> bool:
    """Twelve digits in fours, or beside the word, or with the right check digit."""
    digits = re.sub(r"\D", "", m.group())
    return bool(m.group(1)) or bool(re.search(r"a+dh?a+r|आधार|\buid", text[max(0, m.start() - 40):m.end() + 20])) or _verhoeff(digits)


def _verhoeff(digits: str) -> bool:
    turn = [1, 5, 7, 6, 2, 8, 3, 0, 9, 4]
    check, power = 0, list(range(10))
    for i, c in enumerate(reversed(digits)):
        if i:
            power = [power[turn[k]] for k in range(10)] if i % 8 else list(range(10))
        a, b = check, power[int(c)]
        check = (a + b) % 5 + (0 if b < 5 else 5) if a < 5 else (5 + (a - 5 - b) % 5 if b < 5 else (a - b) % 5)
    return check == 0


def spots(text: str, own_domains: set[str] = frozenset(), own_numbers: set[str] = frozenset(), strict: bool = False, before: list[str] = ()) -> list[Spot]:
    """Every contact detail and identity number in a text, in order, without overlaps.

    `before` holds earlier messages, for a number that came in pieces.
    """
    plain, at = _plain(text)
    found = [(m.start(), m.end(), "id", "") for m in _CARD.finditer(plain)]
    found += [(m.start(), m.end(), "id", "") for m in _TWELVE.finditer(plain) if _aadhaar(plain, m) and not normalise_phone(m.group())]
    found += [(m.start(), m.end(), "id", "") for m in _PAN.finditer(plain)]
    found += [(s, e, "email", normalise_email(v) or "") for s, e, v in _emails(plain) if v.rsplit("@", 1)[-1] not in own_domains]
    whole = _phones(plain, strict) + [(m.start(), m.end(), "") for m in _COMMAS.finditer(plain) if m.group()[0] in "6789" and not re.fullmatch(r"[\d,]*00\D+[\d,]*00", m.group())]
    found += [(s, e, "phone", v) for s, e, v in whole if not (own_numbers and _number_in(plain[s:e]) in own_numbers)]
    parts = [p for p in _parts(plain) if not any(s < p[2] and p[1] < e for s, e, _ in whole)]
    earlier = [digits for t in before for digits, *_ in _parts(_plain(t)[0])]
    found += [(parts[i - len(earlier)][1], parts[i - len(earlier)][2], "phone", "") for i in _joined([*earlier, *(d for d, *_ in parts)], len(earlier), own_numbers) if i >= len(earlier)]
    found += [(s, e, "phone", "") for s, e in _half(plain)]
    found += [(m.start(), m.end(), "name", "") for pattern in (_AT_NAME, _UPI) for m in pattern.finditer(plain)]
    kinds = ("id", "email", "phone", "name")
    found.sort(key=lambda f: (f[0], kinds.index(f[2])))
    out, last = [], 0
    for start, end, kind, value in found:
        if start >= last:
            out.append(Spot(at[start], at[end - 1] + 1, kind, value))
            last = end
    return out


def earlier_pieces(text: str, before: list[str], own_numbers: set[str] = frozenset()) -> dict[int, str]:
    """Earlier messages that hold a piece of a number which this one completes, with that piece blacked out."""
    pieces = [(k, s, e, digits, at) for k, t in enumerate(before) for plain, at in [_plain(t)] for digits, s, e in _parts(plain)]
    hit = _joined([p[3] for p in pieces] + [digits for digits, *_ in _parts(_plain(text)[0])], len(pieces), own_numbers)
    out: dict[int, str] = {}
    for k, s, e, _, at in (pieces[i] for i in sorted(hit, reverse=True) if i < len(pieces)):  # from the end, so the places still fit
        t = out.get(k, before[k])
        out[k] = t[:at[s]] + HIDDEN + t[at[e - 1] + 1:]
    return out


def _number_in(text: str) -> str | None:
    return normalise_phone(re.sub(r"[^\d+]", "", text))


def hide_contacts(text: str, own_domains: set[str] = frozenset(), own_numbers: set[str] = frozenset(), before: list[str] = ()) -> tuple[str, list[tuple[str, str]]]:
    """Mask every number, address and identity number in a message. Also return the contacts worth keeping.

    The institute's own addresses and numbers are public, so they stay readable. Identity
    numbers are never kept: the message is sealed with them already blacked out.
    """
    out, last, found = [], 0, []
    for spot in spots(text, own_domains, own_numbers, before=before):
        out += [text[last:spot.start], mask_text(spot.kind, spot.value) if spot.value else HIDDEN]
        if spot.value:
            found.append((spot.kind, spot.value))
        last = spot.end
    out.append(text[last:])
    return "".join(out), found


# ---- what a counsellor may not send ---------------------------------------------

_LABELLED = re.compile(r"\b(?:form|application|registration|reg|admit|ticket|roll|ref(?:erence)?|receipt|seat|room|pin(?:code)?|ext(?:ension)?|otp|token|code|id)\b(?:\W+\w+){0,2}\W*$")
_FIRMLY = re.compile(r"\b(?:form|application|registration|admit|roll|ref(?:erence)?|receipt)\b(?:\W+\w+){0,2}\W*$")  # what a counsellor may give a number to
_AN_AMOUNT = re.compile(r"\b(?:fees?|hostel|mess|cost|costs|price|salary|package|ctc|income|rent|budget|pay|pays|paid|paying|scored?|scores|marks?|rank|percentile|total|about|around|nearly|only|rs|inr)\b(?:\W+\w+)?\W*$")
_OF_THESE = re.compile(r"\W*(?:per|a (?:year|month|semester|term)|yearly|rupees|rs|only|seats|students|marks|rank|percentile|people|km|metres|sq)\b")
_TO_CALL = re.compile(r"\b(?:my|mera|whatsapp|mobile|phone|contact|call|cell|ring|reach)\b[^\d.!?\n]{0,24}$")


def _parts(plain: str, strict: bool = False) -> list[tuple[str, int, int]]:
    """Loose groups of digits that could be part of a number: not a fee, a year, a date or a form number."""
    bare, label = not re.search(_LETTER, plain) and len(re.findall(r"\d+", plain)) < 3, _FIRMLY if strict else _LABELLED  # "10" on its own may be the last piece
    fixed = [m.span() for pattern in (_AMOUNT, _DATE) for m in pattern.finditer(plain)]
    parts: list[tuple[str, int, int]] = []
    spelled: tuple[str, int, int] | None = None  # digits written as words, one after another
    words = 0
    for first, g in ((g is run[0], g) for run in _runs(plain, True) for g in run):
        if spelled and first and len(spelled[0]) > 1:
            if words > 1:  # "das" and "saath" on their own are a name and "with"
                parts.append(spelled)
            spelled = None
        if g.words:
            spelled, words = ((spelled[0] + g.digits, spelled[1], g.end), words + g.words) if spelled else ((g.digits, g.start, g.end), g.words)
            continue
        if spelled:
            if words > 1:
                parts.append(spelled)
            spelled = None
        lead = plain[max(0, g.start - 40):g.start]
        if not bare and (any(s <= g.start < e for s, e in fixed) or len(g.digits) < 3 or re.fullmatch(r"(?:19|20)\d\d|\d+00", g.digits) or label.search(lead) or _AN_AMOUNT.search(lead) or _OF_THESE.match(plain, g.end)):
            continue
        parts.append((g.digits, g.start, g.end))
    if spelled and words > 1:
        parts.append(spelled)
    return [p for p in parts if (1 if bare else 2) <= len(p[0]) <= 9]


def _half(plain: str) -> list[tuple[int, int]]:
    """The first half of a number, when the words before it say what it is: "my number is 98765"."""
    return [(s, e) for digits, s, e in _parts(plain) if len(digits) > 4 and digits[0] in "6789" and _TO_CALL.search(plain[max(0, s - 40):s])]


def _joined(parts: list[str], fresh: int, own_numbers: set[str]) -> set[int]:
    """Which parts make a mobile number together, in order, whatever stands between them.

    Only numbers that use a part from place `fresh` on count: the ones before it were judged when they were written.
    """
    hit: set[int] = set()
    parts = list(enumerate(parts))[-60:]
    for size in range(2, 11):
        for some in itertools.combinations(parts, size) if size < 4 else zip(*(parts[k:] for k in range(size))):
            if some[-1][0] < fresh or sum(len(d) for _, d in some) != 10:
                continue
            for order in (some, some[::-1]) if size == 2 else (some,):  # "ends with 43210, starts with 98765"
                number = normalise_phone("".join(d for _, d in order)) if order[0][1][0] in "6789" else None
                if number and number not in own_numbers:
                    hit.update(i for i, _ in some)
    return hit


def outgoing_leak(text: str, own_domains: set[str], own_numbers: set[str], before: list[str] = ()) -> str | None:
    """Why this outgoing message must not be sent, or None if it is fine.

    `before` holds what this counsellor wrote to the same student in the last day, so
    a number cannot be sent one half at a time.
    """
    for spot in spots(text, own_domains, own_numbers, strict=True):
        if spot.kind == "phone":
            return "phone number"
        if spot.kind == "email":
            return "email address"
        if spot.kind == "name":
            return "social media name"
    plain, _ = _plain(text)
    if _NETWORK_NAME.search(plain):
        return "social media name"
    earlier = [digits for t in before for digits, *_ in _parts(_plain(t)[0], True)]
    if _half(plain) or _joined([*earlier, *(digits for digits, *_ in _parts(plain, True))], len(earlier), own_numbers):
        return "phone number"
    for start, end, address in sorted(_emails(plain), reverse=True):
        plain = plain[:start] + plain[end:]  # what is left of the institute's own addresses is not a link
    for m in _LINK.finditer(plain):
        if m.group() not in ("b.com", "m.com") and not any(m.group(1) == d or m.group(1).endswith("." + d) for d in own_domains):
            return "link to another site"
    return None
