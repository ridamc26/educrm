"""Spot contact details in a message, however they are written.

`hide_contacts` blacks out what a student typed, before anyone in the office reads it.
`outgoing_leak` stops a counsellor moving a student to a personal phone or inbox, also when
the number is in words, in another script, dressed up with symbols or split into halves.
"""
from __future__ import annotations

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
    "0": "zero shunya sunya shunno शून्य ज़ीरो जीरो", "1": "one ek एक", "2": "two do dui दो", "3": "three teen tin तीन", "4": "four char chaar चार",
    "5": "five panch paanch पाँच पांच", "6": "six chhe chhah chah choy chhoy छह छः छे", "7": "seven saat sat shat सात", "8": "eight aath aat ath आठ", "9": "nine nau noy नौ"}
DIGITS = {unicodedata.normalize("NFKC", w): d for d, words in _DIGIT_WORDS.items() for w in words.split()}
REPEATS = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3}
JOINERS = set("and then aur phir fir or plus dash hyphen space dot point comma n next followed by after that ke baad uske और फिर".split())

_LETTER = r"(?:[^\W\d_]|[\u0900-\u0dff])"
_TOKEN = re.compile(rf"(\d+)|({_LETTER}+)|((?:(?!\d|{_LETTER}).)+)", re.S)
_GROUPED = r"\d{1,3}(?:,\d{2,3})*,\d{3}"  # 6,20,000 or 620,000
_AMOUNT = re.compile(rf"(?<![\d,]){_GROUPED}(?:\.\d+)?(?![\d,])|\d+(?:\.\d+)?\s*(?:/-|%|percent|lakhs?\b|crores?\b|rupees\b)|(?:₹|\brs\b\.?|\binr\b)\s*\d{{1,5}}00\b")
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
    word: bool = False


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
        listed = last and not strict and re.search(r"[,;]\s|\n", gap) and len(last.digits) <= 2 and len(digits) <= 2  # "80, 90, 85": marks
        if last and (len(gap) > 24 or listed):
            runs.append([])
        runs[-1].append(_Group(digits, m.start(), m.end(), gap if runs[-1] else "", word is not None))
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
            usual = not any(g.word for g in group) and all(re.fullmatch(r"[\s\-.()]*", g.gap) for g in group[1:]) and not (len(group) > 3 and all(len(g.digits) == 2 for g in group))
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
    rf"|[a-z0-9][a-z0-9._%+\-]*\s+at\s+[a-z0-9\-]+\s*(?:\(dot\)|\[dot\]|\sdot\s|\.)\s*(?:com|in|org|net|co)\b"  # priya at gmail dot com
    rf"|[a-z0-9._%+\-]*{_MAIL_HOSTS}{_POINT}com\b")  # priyagmail com
_UPI = re.compile(r"(?<![\w.])[a-z0-9._\-]{2,}@[a-z]{2,}\b(?!\.\w|@)")
_AT_NAME = re.compile(r"(?<![\w.@])@[a-z0-9_][a-z0-9_.]{2,}")
_NETWORK = r"(?:insta(?:gram)?|ig|telegram|snap(?:chat)?|facebook|fb|messenger|twitter|linkedin|discord|skype|signal|threads)"
_NETWORK_NAME = re.compile(
    rf"\b{_NETWORK}\b[^.!?\n]{{0,18}}?(?:[:\-,=]|\bid\b|\bis\b|\bas\b|\bhandle\b|\bname\b|\bpar\b|\bpe\b|\bon\b)\W*(?=[a-z0-9_.]*[\d_.])[a-z0-9][a-z0-9_.]{{3,}}[a-z0-9_]"  # insta id is priya_nair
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


def spots(text: str, own_domains: set[str] = frozenset(), own_numbers: set[str] = frozenset(), strict: bool = False) -> list[Spot]:
    """Every contact detail and identity number in a text, in order, without overlaps."""
    plain, at = _plain(text)
    found = [(m.start(), m.end(), "id", "") for m in _CARD.finditer(plain)]
    found += [(m.start(), m.end(), "id", "") for m in _TWELVE.finditer(plain) if _aadhaar(plain, m) and not normalise_phone(m.group())]
    found += [(m.start(), m.end(), "id", "") for m in _PAN.finditer(plain)]
    found += [(s, e, "email", normalise_email(v) or "") for s, e, v in _emails(plain) if v.rsplit("@", 1)[-1] not in own_domains]
    found += [(s, e, "phone", v) for s, e, v in _phones(plain, strict) if not (own_numbers and _number_in(plain[s:e]) in own_numbers)]
    found += [(m.start(), m.end(), "name", "") for pattern in (_AT_NAME, _UPI) for m in pattern.finditer(plain)]
    kinds = ("id", "email", "phone", "name")
    found.sort(key=lambda f: (f[0], kinds.index(f[2])))
    out, last = [], 0
    for start, end, kind, value in found:
        if start >= last:
            out.append(Spot(at[start], at[end - 1] + 1, kind, value))
            last = end
    return out


def _number_in(text: str) -> str | None:
    return normalise_phone(re.sub(r"[^\d+]", "", text))


def hide_contacts(text: str, own_domains: set[str] = frozenset(), own_numbers: set[str] = frozenset()) -> tuple[str, list[tuple[str, str]]]:
    """Mask every number, address and identity number in a message. Also return the contacts worth keeping.

    The institute's own addresses and numbers are public, so they stay readable. Identity
    numbers are never kept: the message is sealed with them already blacked out.
    """
    out, last, found = [], 0, []
    for spot in spots(text, own_domains, own_numbers):
        out += [text[last:spot.start], mask_text(spot.kind, spot.value) if spot.value else HIDDEN]
        if spot.value:
            found.append((spot.kind, spot.value))
        last = spot.end
    out.append(text[last:])
    return "".join(out), found


# ---- what a counsellor may not send ---------------------------------------------

_LABELLED = re.compile(r"\b(?:form|application|roll|rank|token|ref(?:erence)?|receipt|seat|room|pin(?:code)?|ext(?:ension)?|code|otp|id)\b(?:\W+\w+){0,2}\W*$")


def _halves(text: str) -> list[str]:
    """Loose groups of 3 to 7 digits that are not a fee, a year, a date or a form number."""
    plain, _ = _plain(text)
    fixed = [m.span() for pattern in (_AMOUNT, _DATE) for m in pattern.finditer(plain)]
    out = []
    for run in _runs(plain, True):
        for g in run:
            if g.word or not any(s <= g.start < e for s, e in fixed):
                out.append((g.digits, g.word, g.start))
    joined: list[str] = []
    spelled = ""
    for digits, word, start in out:
        if word:
            spelled += digits
            continue
        if spelled:
            joined.append(spelled)
            spelled = ""
        if 3 <= len(digits) <= 7 and not re.fullmatch(r"(?:19|20)\d\d|\d+00", digits) and not _LABELLED.search(plain[max(0, start - 40):start]):
            joined.append(digits)
    if spelled:
        joined.append(spelled)
    return [d for d in joined if 2 <= len(d) <= 9]


def outgoing_leak(text: str, own_domains: set[str], own_numbers: set[str], before: list[str] = ()) -> str | None:
    """Why this outgoing message must not be sent, or None if it is fine.

    `before` holds what this counsellor wrote to the same student in the last minutes, so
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
    now_, earlier = _halves(text), [h for t in before for h in _halves(t)][-3:]
    together = [*earlier, *now_]
    for i in range(len(together)):
        for j in range(max(i + 1, len(earlier)), min(i + 4, len(together))):
            number = "".join(together[i:j + 1])
            if len(number) == 10 and normalise_phone(number) and normalise_phone(number) not in own_numbers:
                return "phone number"
    for start, end, address in sorted(_emails(plain), reverse=True):
        plain = plain[:start] + plain[end:]  # what is left of the institute's own addresses is not a link
    for m in _LINK.finditer(plain):
        if not any(m.group(1) == d or m.group(1).endswith("." + d) for d in own_domains):
            return "link to another site"
    return None
