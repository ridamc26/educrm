"""What a student's message asks, and which line of the programme sheet answers it.

A line counts as an answer only when it deals with every word that matters in the
question. "Is hostel compulsory in first year?" fits the hostel line. "Is there wifi
in the hostel?" does not, because that line says nothing about wifi. So the draft
points out that the question is still open, instead of answering a different one.

It works from word lists, in English, Hindi, and Hindi typed in English letters. When
in doubt it calls a question open: one flagged by mistake costs a glance, and one
passed over in silence can cost a student.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

LETTER = r"[\w\u0900-\u097f]"  # \w leaves out the vowel signs of Hindi


def _same(text: str) -> str:
    """One form for each letter. Hindi letters with a dot below can be typed in two ways."""
    return unicodedata.normalize("NFKC", text)


def _list(text: str) -> re.Pattern:
    """A word list as one pattern. "compulsor*" stands for every word that begins that way."""
    return re.compile("|".join(sorted({re.escape(w).replace(r"\*", rf"{LETTER}*") for w in _same(text).split()}, key=len, reverse=True)))


# Words that say nothing about the subject: grammar, politeness, people, days, and the course itself.
PLAIN = _list("""
a an the this that these those it its is are was were be been being am do does did done doing can could will would shall should may might must have has had having got get gets getting
i im ive me u ur my mine we us our ours you your yours he she they them their his her him myself sir sirs madam maam mam mr ms miss ji please pls plz plss kindly thank thanks thankyou hi hii hello hey dear morning evening afternoon
what whats which who whom whose when whens where wheres why how hows if whether and or but also too so then than there here any some all every each both other another well time more most much many few lot lots just
of for to in on at by from with as per up out over near during till until between within into about regarding re like else etc one two three four first st nd rd th 0
know tell say ask asked asking want wants wanted wanna need needs let see give gives given gave take takes taken taking make send sent share provide provides offer offers offered look looking find wish hope hoping think told
now today tomorrow yesterday tonight next last this week weeks month months day days soon year
course courses programme program programmes programs college institute university campus admission admissions admit join joining joined study studying studies student students class people person someone anyone everyone kid child ward
mba bba bca mcom bcom pgdm business analytics honours hons commerce science arts stream background ug pg degree graduation graduate graduates postgraduate undergraduate btech bsc bcomm ba be msc diploma
detail details info information question questions query queries doubt doubts possible able okay ok yes yeah no not dont really actually only even still already again exactly approximately approx roughly normally usually generally currently
father mother parents parent dad mom mum papa mummy brother sister uncle aunt son daughter family friend friends guardian wife husband
call calls calling talk speak phone chat contact reply message help guide assist explain clarify confirm check guidance
kya kyaa kaun kaunsa kaunse kaunsi konsa konse kab kahan kaha kaise kaisa kaisi kyun kyu kitna kitni kitne hai hain hey h he ho hota hoti hote hoga hogi hoge honge hongi tha thi the raha rahi rahe
ka ki ke ko se me mein mai main par pe tak aur ya bhi hi to toh nahi nahin mat na haan ha han liye lie saath sath baare bare wala wale wali
aap ap aapka aapke aapki aapko mera mere meri mujhe mujhko hum humko hume hame hamara hamare unka unke unko koi kuch thoda thodi kuchh sab sabhi yeh ye yah woh wo voh us isme usme iska uska apna apni apne
karo karna karne karke kar karu karun karoon kiya karte karti karta karenge sakta sakti sakte hu hoon hun chahiye chahte chahta chahti chahie batao bataiye bataye batayein batana bata bataiyega dijiye dijie dena de do dein den dedo diya dete dega deta
milega milegi milenge milta milti milte mil jayega jaega jayegi jayenge jaye jata jati bhej bhejo bhejiye bhejna bhejdo lena lene lagta lagte lagti lage lagega lagegi lagenge aata aate aati aayega aayegi aana aa rehta rehti rahta
bhai didi bhaiya namaste namaskar dhanyavaad shukriya theek thik accha acha gaya gayi gaye deni dene abhi aaj kal saal agle jaankari jankari
क्या है हैं हो होगा होगी होंगे होता होती होते था थी थे का की के को से में मे पर तक और या भी ही तो नहीं ना न हाँ हां जी आप आपका आपके आपकी आपको मेरा मेरे मेरी मुझे मैं हम हमें हमारा हमारे कोई कुछ सब सभी यह ये वह वो इस उस इसका इसकी इसके उसका
कौन कौनसा कौनसे कौनसी सा सी से कब कहाँ कहां कैसे कैसा कैसी क्यों कितना कितनी कितने किस किसी करें करना करने कर करो करते करता करती पाऊँगा कृपया धन्यवाद नमस्ते सर मैडम एक दो तीन अभी आज कल अगले साल लिए साथ बारे जानकारी
सकता सकती सकते हूँ हूं चाहिए चाहता चाहती चाहते बताइए बताइये बताएं बताओ बताना बता दीजिए दें देना दे देते देता मिलेगा मिलेगी मिलेंगे मिलता मिलती मिलते मिल जाएगा जाएगी जाएंगे भेज भेजिए भेजें लेना लेने लगता लगेगा लगेगी लगेंगे लगते आएगा आएगी आता आती आते आ
कॉलेज कैंपस कोर्स कार्यक्रम एडमिशन प्रवेश छात्र पढ़ाई पढ़ना एमबीए बीबीए बीसीए बीकॉम एमकॉम पिता माता पापा मम्मी विवरण डिटेल डिटेल्स
""")

# Questions are of different kinds, and a line that says how much does not say when or why.
KINDS = {name: re.compile(_same(pattern)) for name, pattern in {
    "when": r"\b(?:when|kab)\b|कब", "where": r"\b(?:where|wheres|kahan|kaha)\b|कहाँ|कहां", "who": r"\bwhom?\b", "why": r"\b(?:why|kyun?|kyon)\b|क्यों",
    "status": r"^(?:did|have|has) (?:you|u|my|the)\b|\breceived\b|\bstatus\b|\bmil gay[ai]\b", "special": r"\bonly for\b|\bhelp (?:with|for|in) (?:\w+ )?fees?\b", "if": r"\bwhat if\b|^if i\b|\bagar\b|अगर", "way": r"\bhow (?:do|can|to|should|shall|will|would|did)\b|\bkaise\b|कैसे", "good": r"\bhow(?:s| is| are| was| were)\b|\bkais[ai]\b|कैसा|कैसी"}.items()}


@dataclass(frozen=True)
class Line:
    """One line of the programme sheet, and what it can answer."""
    names: re.Pattern  # words or phrases that name its subject: one of them must be there
    covers: re.Pattern  # what else the line deals with
    kinds: frozenset  # which KINDS of question it can answer

    @staticmethod
    def of(names: str, covers: str, kinds: str = "") -> "Line":
        return Line(re.compile(f"(?:{_same(names)}){LETTER}*"), _list(covers), frozenset(kinds.split()))

    def beyond(self, text: str) -> list[str]:
        """The words of a tidy question that this line says nothing about."""
        return [w for w in self.names.sub(" ", text).split() if not _plain(w) and not self.covers.fullmatch(w)]

    def answers(self, text: str) -> bool:
        return bool(self.names.search(text)) and kinds(text) <= self.kinds and not self.beyond(text)


PAID = "fee fees cost* charge* price* amount expens* spend* money tuition kharch* paisa paise rent pay paying paid rupee* rs inr lakh* total full whole entire complete overall annual* yearly annum sum फीस फ़ीस शुल्क खर्च* ख़र्च* पैसा पैसे रुपये रुपए लाख कुल पूरी पूरा सालाना प्रति वर्ष"
NEEDED = "required requir* needed necessary compulsor* compulsar* mandator* must zaroori zaruri jaruri jaroori ज़रूरी जरूरी अनिवार्य"
# In this order, because "hostel fee" is about the hostel, and "discount on the fee" is about scholarships.
LINES = {
    "visit": Line.of(r"\bvisit\w*|\btours?\b|\b(?:come|coming|came|drop in|walk ?ins?|aa sakt\w+)\b|\bsee (?:the |your |my )?(?:campus|college|place|hostel|rooms?)\b|\blook around\b|\bdekhn\w+|\bmeet\b|देखने|मिलने|आ सकत\w*|आएँ|आएं",
                     "around walk* drop* tour see look counsellor* counselor* before after am pm monday tuesday wednesday thursday friday saturday sunday weekend* शनिवार रविवार सोमवार पहले appointment* place person face allowed without book* slot* apply", "when"),
    "hostel": Line.of(r"\bhostel\w*|\baccomm?odation\w*|\blodging\b|\bboarding\b|\bstay\b|\blive\b|\brehne\b|\brahne\b|\bmeals?\b|\bmess\b|\bfood\b|\bkhana\b|हॉस्टल|होस्टल|छात्रावास|रहने|खाना",
                      f"{PAID} {NEEDED} stay* live living optional without bina outside pg instead place available availab* facilit* suvidha arrangement* option* food khana include* included separate separately alag together day scholar* outstation उपलब्ध सुविधा खाना भोजन मेस शामिल"),
    "scholarship": Line.of(r"scholarship\w*|\bdiscounts?\b|\bconcessions?\b|\bwaiv\w+|\bfinancial (?:aid|help)\b|\bmoney off\b|\bpercent\w* off\b|\btoppers?\b(?=(?: \w+)* pay\b)|\b(?:fees?|tuition)\b(?=(?: \w+)* (?:kam|less)\b)|\breduc\w+|\blower\w*|\bkam (?:ho|kar)\w*|छात्रवृत्ति|स्कॉलरशिप|छूट|फीस (?:\S+ )?कम",
                           f"{PAID} merit mark marks score* scored percent* percentile* cat mat xat cmat test exam* entrance criteria criterion slab* topper* top bright well good high higher based basis eligib* qualify off less kam reduc* lower* available how अंक अंकों अच्छे प्रतिशत मापदंड पात्रता कैट", "way"),
    "loan": Line.of(r"\bloans?\b|\bbanks?\b|लोन|ऋण|बैंक", f"{PAID} {NEEDED} education educational bank* apply process available facilit* tie ties tieup* ups work partner* paper* document* support* approv* through application* शिक्षा मदद कागज* दस्तावेज* सुविधा", "way"),
    "documents": Line.of(r"\bdocuments?\b|\bdocs\b|\bcertificates?\b|\bmark ?sheets?\b|\btranscripts?\b|\bpaper ?works?\b|\bpapers\b|\bkaga[zj]\w*|\bphotos?\b|\bid proof\b|\bbring\b|\bcarry\b|\bsubmit\b|\bupload\b|\baadh?aar\b|दस्तावेज|मार्कशीट|कागज|डॉक्यूमेंट|प्रमाण ?पत्र",
                         f"{NEEDED} upload* submit* before keep ready list passport id proof identity along accepted application form apply applying copies school board अपलोड सूची लिस्ट तैयार फोटो फ़ोटो आवेदन फॉर्म", "where"),
    "placements": Line.of(r"\bplace(?:ment|d)s?\b|\bpackages?\b|\brecruit\w*|(?<!with a )(?<!with my )(?<!with )\bjobs?\b(?! in\b)|\bsalar\w+|\bctc\b|\bnaukri\b|\bcompanies\b|प्लेसमेंट|नौकरी(?! के साथ)|पैकेज|वेतन|कंपनि",
                          "average avg highest lowest median maximum minimum top topper* big good record* report* company visit* come came hire* support* guarantee* start* expect* percent* rate kind statistic* stats years after बाद baad औसत अधिकतम रिपोर्ट गारंटी", "good who way"),
    "deadline": Line.of(r"\bdeadline\w*|\bdates?\b|\b(?:last|final|closing|starting|joining) days?\b|\bapply by\b|\b(?:by|till|until) when\b|\bwhen\b(?=(?: \w+)* (?:clos\w+|end|start|begin|commence|open|join)\b)|\bkab tak\b|\bkab (?:se )?(?:shuru|start)\b|\bclass(?:es)? kab\b"
                        r"|\b(?:admissions?|applications?|forms?|registrations?)\b(?=(?: \w+)* (?:open|closed?|closing|over)\b)|\b(?:open|closed?)\b(?=(?: \w+)* (?:admissions?|applications?)\b)|\blate\b|\bhow (?:much time|many days)\b(?=(?: \w+)* apply\b)"
                        r"|\bcan i (?:still )?apply(?: now| today| tomorrow| next \w+| this \w+)?$|तिथि|तारीख|डेट(?!\w)|कब तक|कब (?:से )?शुरू|आवेदन कर सक|(?:एडमिशन|प्रवेश|आवेदन)(?=(?: \S+)* (?:खुल|बंद))",
                        "apply applying application* form* fill* bhar* submit* submission open* clos* end over late start* begin* commence* session* classes batch window new left time important chalega shuru nikal* passed gone आवेदन अंतिम आखिरी आख़िरी फॉर्म फ़ॉर्म भर भरने लास्ट क्लास कक्षाएँ सत्र खुला खुले शुरू", "when"),
    "eligibility": Line.of(r"\beligib\w+|\bcriteria\b|\bcut ?offs?\b|\bqualif\w+|\brequirements?\b|\bpercent\w*|\bmarks\b|\b(?:cat|xat|mat|cmat)\b|\bwho can apply\b|\bget in\b|\bget admission\b|\b(?:admission|mba|bba|bca|mcom|bcom) mil\w*|\b(?:mba|bba|bca|mcom|bcom) kar sakt\w*|\bmaths?\b|\bstream\b|\bdegree is\b|\bentrance\b|\benough\b|\bexams?\b|\bwith 0\b"
                           r"|\bcan\b(?=(?: \w+)* students?\b)|\bcan i (?:do|take|join) (?:mba|bba|bca|mcom|bcom|\w+ mba|\w+ bba)\b|योग्यता|पात्रता|प्रतिशत|कट ?ऑफ|कैट|अंक|कौन (?:\S+ )?आवेदन|0 (?:\S+ )?(?:प्रवेश|एडमिशन)",
                           f"{NEEDED} score* scored minimum min maximum accept* exam exams test tests apply applying enter without maths math computer chance* after baad बाद न्यूनतम आवेदन गणित परीक्षा", "who"),
    "fees": Line.of(r"\bfees?\b|\bcost\w*|\bcharges?\b|\bprice\w*|\brates?\b|\btuition\b|\bexpens\w+|\bkharch\w*|\bpais[ae]\b|\bmoney\b|\bpay\b|\bpaying\b|\bspend\b|\bamount\b|\bhow much\b(?! time)|\bset (?:\w+ )?back\b|\bkitna\b|फीस|शुल्क|खर्च|पैस[ाे]|कितना",
                    f"{PAID} structure breakup break high low cheap afford* exact years टोटल स्ट्रक्चर"),
    "duration": Line.of(r"\bduration\b|\blength\b|\bhow long\b|\bhow many (?:years|semesters)\b|\bkitne saal\b|\b(?:is|are)\b(?=(?: \w+)* (?:one|two|three|four|0) years?\b)|अवधि|कितने (?:साल|वर्ष)", "years total long time वर्ष"),
}

# ---- taking a message apart ------------------------------------------------------

_END = r"(?![\w\u0900-\u097f])"
STARTS = re.compile(_same(  # how a question begins, with or without a question mark
    r"^(?:(?:hi|hello|hey|sir|mam|maam|madam|ji|ok|okay|so|and|then|bhaiya|didi|bhai|dear|सर|मैडम) )*(?:is|are|was|do|does|did|can|could|what|whats|when|where|wheres|which|who|why|how|hows|if|whether|kya|kab|kitn[aie]|kaise|kaun\w*|kahan|please|pls|also|any|(?:till|by|at|in|for|on|from|to) (?:when|what|which|how)|tell me|tell us|send|share|let me know"
    r"|(?:am|will|would|should|shall|may|has|have) (?:i|we|you|the|there|my|it|they|this|that|any|he|she)|क्या|कब|कितन\S*|कैसे|कौन|कहाँ|कहां)" + _END))
ASKING = re.compile(_same(  # what makes any other sentence a question or a request
    r"\b(?:kya|kab|kitn[aie]|kaise|kais[ai]|kaun\w*|kahan|chahiye|bata\w*|bhej\w*|tell me|send|share|explain|confirm|need|details?|info\w*|dekhna|please|pls|plz|kindly)\b"
    r"|\b(?:like|wish) to (?:know|ask|see|visit|understand|check)\b|\bwant to (?!study|join|do\b|be\b|become|take|pursue)\w+|\bwant (?:an? |the )?(?!to\b)\w+|\b(?:doubts?|quer(?:y|ies)|questions?) (?:about|on|regarding|in|related)\b|क्या|कब|कितन|कैस|कौन|कहाँ|कहां|चाहिए|बता|भेज"))
TROUBLE = re.compile(r"\bnot (?:opening|working|loading|able|received|coming|showing|getting|going|accepting)\b|\b(?:failed|fails|error|stuck|deducted|unable|cannot|cant)\b|\bnahi (?:ho|aa|khul|chal|mil) ")
SMALL_TALK = re.compile(r"\b(?:call|phone|talk|speak|help|contact|reply|chat)\b|^kaise h")
YES_NO = re.compile(r"^(?:is|are|do|does|did|can|could|will|would|has|have|kya)\b(?!.*\b(?:send|share|tell|give|explain|provide)\b)")
HELLO = re.compile(r"^(?:hi+|hello|hey|dear|good|sorry|namaste|thanks?|नमस्ते)\b")
DAYS = _list("monday tuesday wednesday thursday friday saturday sunday weekend after before pm am oclock baad शाम सुबह शनिवार रविवार सोमवार बाद पहले")
GREETING = re.compile(r"^(?:hi |hello )?(?:how are you|are you (?:there|free|available|busy|online)|can you hear|is anyone there|anyone there)\b")
STATEMENT = re.compile(_same(r"^(?:i|im|ive|my|we|our|mera|meri|mere|maine|mujhe|main|मेरा|मेरी|मेरे|मैंने|मैं|मुझे)" + _END))
TO_ME = re.compile(_same(r"^(?:mujhe|mujhko|hume|hame|मुझे|हमें)" + _END))
BACK = re.compile(_same(  # "is that ok?" points back to what was said before it
    r"^(?:(?:is|will|would|can|does|do|if|kya|that|this|it|be|ok|okay|fine|a|any|problem|issue|allowed|possible|alright|matter|work|chalega|theek|hai|na|right)(?: |$))+$|^(?:क्या )?(?:यह )?(?:चलेगा|ठीक है)(?: क्या)?$"
    r"|^(?:(?:so|now|then) )?(?:what|how) (?:should|can|do|shall) (?:i|we) do(?: now)?$|^kya kar\w*(?: \w+)?$|^(?:please |pls |kindly )*help(?: me| us)?$"))
BARE = {"apply", "eligible", "allowed", "join", "chance", "chances", "applying", "still", "admission"}  # says nothing without the sentence before it
WITH_HOSTEL = re.compile(r"\b(?:with|including|incl|plus|and) (?:the )?(?:hostel|food|mess|meals)\b|\bhostel (?:included|ke sa+th|sahit)\b")
LEAD_IN = re.compile(r"^(?:(?:and|also|so|then|plus|but|aur|or|ok|okay|hi+|hello|hey|sir|ma.?am|mam|madam|और)\b[\s,]*)+", re.I)
ENDS = re.compile(r"([?!\n;।|]+|\.{1,}(?=\s|$))")
PART = re.compile(r".{1,400}(?:\s|$)|.{400}", re.S)  # a sentence longer than this is read in parts, so no message can keep the server busy
MOST = 20  # questions kept from one message
AHEAD = 90  # characters that show how the next part begins
JOINS = re.compile(r"\s*,\s*|\s+(?:and|aur|also|plus|but|or|और)\s+|\s*&\s*", re.I)


@dataclass(frozen=True)
class Asked:
    """One question from a message."""
    text: str  # as the student typed it
    lines: tuple = ()  # the lines of the programme sheet that answer it
    near: str | None = None  # the line on the same subject, which does not answer it
    words: tuple = ()  # what a reply has to mention to answer it


def tidy(text: str) -> str:
    """Lower case, no dots inside short forms, 0 for every number, no punctuation."""
    text = _same(text).lower().replace("\u2019", "'").replace("'", "")
    text = re.sub(r"\b(?:[a-z]\.){1,4}[a-z]*\b\.?", lambda m: m.group().replace(".", ""), text)
    text = re.sub(r"\bgood (?:morning|afternoon|evening|day)\b|\d+(?:[.,]\d+)*\s*(?:st|nd|rd|th|k|lakhs?|%)?", lambda m: " " if m.group()[0] == "g" else " 0 ", text)
    return " ".join(re.sub(r"[^\w\u0900-\u097f]+", " ", text).split())


@lru_cache(maxsize=2048)
def _plain(word: str) -> bool:
    return bool(PLAIN.fullmatch(word))


def kinds(text: str) -> frozenset:
    return frozenset(name for name, pattern in KINDS.items() if pattern.search(text))


def matters(text: str) -> list[str]:
    """The words of a tidy question that say what it is about."""
    return [w for w in text.split() if w != "0" and not _plain(w)]


def about(text: str) -> list[str]:
    return [name for name, line in LINES.items() if line.names.search(text)]


def _pieces(sentence: str) -> list[str]:
    """Split "fees, hostel and is there wifi" where each part can stand by itself."""
    out, start, joints, last = [], 0, list(JOINS.finditer(sentence)), None
    for i, joint in enumerate(joints):
        rest = sentence[joint.end():]
        part = tidy(rest[:joints[i + 1].start() - joint.end()] if i + 1 < len(joints) else rest)
        ahead = tidy(rest[:AHEAD])
        begins = STARTS.search(ahead) or len(rest) <= AHEAD and BACK.search(ahead)
        subjects, words, again, last = set(about(part)), matters(part), part == last, part
        if not begins and (again or not subjects and not words):  # nothing new, so do not read everything before it once more
            continue
        left = tidy(sentence[start:joint.start()])
        before = about(left)
        line = next((LINES[n] for n in before if LINES[n].answers(left)), None)
        new = subjects - set(before) or words and (not matters(left) or line and line.beyond(part))
        whole = joint.group().strip().lower() == "or" or YES_NO.search(left) and not before  # "are boys and girls in the same hostel"
        if left and (begins or new and not whole):
            out.append(sentence[start:joint.start()])
            start = joint.end()
    return [*out, sentence[start:]]


def read(message: str) -> list[Asked]:
    """Every question in a message, in the order it was asked."""
    out: list[Asked] = []
    parts = [bit for i, part in enumerate(ENDS.split(message)) for bit in (_in_parts(part) if i % 2 == 0 else [part])]
    before = ""  # the statement that a question may point back to
    for sentence, mark in zip(parts[::2], [*parts[1::2], ""]):
        pieces = [p for p in (piece.strip(" ,.-:\u2013\u2014") for piece in _pieces(sentence)) if tidy(p)]
        wants = any(ASKING.search(tidy(p)) for p in pieces[1:])  # "mujhe fees aur hostel ke baare me batao"
        list_of = False  # inside "send me the fees, the hostel charges and the syllabus"
        for i, piece in enumerate(pieces):
            text, marked = tidy(piece), "?" in mark and i == len(pieces) - 1
            if GREETING.search(text):
                continue
            list_of = marked or _asks(text) or wants and bool(TO_ME.search(text) and about(text)) or _short_for_a_question(text, list_of, "?" in mark)
            if not list_of:
                before = piece if matters(text) or "0" in text.split() else before
                continue
            if out and not before and BACK.search(text):  # "What should I do?" after a question adds nothing
                continue
            back = before and (BACK.search(text) or set(matters(text)) <= BARE)
            found = _ask(f"{before}, {piece}" if back else piece, "?" if marked else "", back=bool(BACK.search(text)) and bool(before))
            before = ""
            if found:
                out.append(found)
        if len(out) >= MOST:
            break
    return out[:MOST]


def _asks(text: str) -> bool:
    return bool(STARTS.search(text) or ASKING.search(text) or TROUBLE.search(text))


def _short_for_a_question(text: str, list_of: bool, before_a_mark: bool) -> bool:
    """"MBA fees", or "hostel" in "fees, hostel, placement?". Not "I paid the fee" or "Hi Priya"."""
    if STATEMENT.search(text):
        return False
    length = len(text.split())
    return list_of or not HELLO.search(text) and bool(length <= 6 and about(text) or before_a_mark and length <= 3 and matters(text))


def _in_parts(sentence: str) -> list[str]:
    """Usually the sentence itself. A very long one comes back as part, nothing, part, so that it looks like several."""
    if len(sentence) <= 400:
        return [sentence]
    return [bit for part in PART.findall(sentence) for bit in (part, "")][:-1]


def _ask(question: str, mark: str, back: bool = False) -> Asked | None:
    question = LEAD_IN.sub("", question) or question
    question, text = question[0].upper() + question[1:], tidy(question)
    subjects, words = about(text), matters(text)
    if not back:
        if "fees" in subjects and LINES["fees"].answers(WITH_HOSTEL.sub(" ", text)) and WITH_HOSTEL.search(text):
            return Asked(question + mark, ("fees", "hostel"))
        line = next((n for n in subjects if LINES[n].answers(text)), None)
        if line:
            return Asked(question + mark, (line,))
    if not subjects and all(DAYS.fullmatch(w) for w in words):
        if SMALL_TALK.search(text):  # "Can you call me after 5?"
            return None
        if not words and (len(text.split()) < 3 or not (mark or kinds(text) or YES_NO.search(text))):  # "I want details of MBA"
            return None
    near = min(subjects, key=lambda n: len(LINES[n].beyond(text)), default=None)
    beyond = [w for w in (LINES[near].beyond(text) if near and not back else words) if w != "0" and not (back and w in BARE)]
    return Asked(question + mark, (), near, tuple(dict.fromkeys(beyond)))
