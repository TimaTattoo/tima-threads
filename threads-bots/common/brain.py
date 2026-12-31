"""Розбирає коментар без токенів: мова, тригери, який розділ бази підходить і що з ним робити.

Маршрут коментаря (route):
  card    є слово-тригер: картка в Telegram, відповідь лише після підтвердження, підписка на людину
  auto    тригерів немає: бот відповідає сам (шаблоном або через Claude)
  wait    делікатне, агресивне або незрозуміле: сам не відповідає, лежить у «Чекають на тебе»
  ignore  реклама і спам
"""
import re

from themes import BODY, GIVEAWAY, MOTIF, SECTIONS, SIMPLE, TOPICS, has

LONG = 20                     # стільки слів і більше = обʼємний коментар, на нього відповідає Claude
SPAM = (r"https?://(?!(?:www\.)?(?:threads|instagram)\.)|\bt\.me/|\bмонобанк|\bмоно\b.{0,5}\d{4}|\b\d{4}\s?\d{4}\s?\d{4}\s?\d{4}|(?:бер[ауіи]|на)\s+збір|\bзбір\b.{0,20}(?:на|для)|донат|zrzutk|"
        r"репост|криптовалют|\bcrypto|казино|casino|ставки на спорт|заробіток|заработок|zarobek|просування|продвижени[ея]|потрібен сайт|"
        r"бухгалтер|мастер на час|майстер на годину|złota rączka|сантехні|ремонт квартир|застосунок для|наші послуги|наши услуги|nasza oferta|підписуйтесь|подписывайтесь|\+?\d[\d\s()-]{8,}\d")
# Хвороба, втрата, війна, абʼюз, політика: шаблон і автовідповідь тут недоречні
SENSITIVE = (r"болі[юєв]\w* сильно|болею|хвор(?:і|ію|ію|а|ий|об)|лікуван|лечени|онколог|\bрак(?:у|ом)?\b(?! ?(?:й|і|и) )|інвалід|инвалид|інсулін|инсулин|диабет|діабет|депрес|"
             r"помер|умер|загину|погиб|похорон|вже немає|уже нет в|втрат(?:ила|ив|а)\b|потерял[аи]? (?:мам|пап|муж|брат|сестр|друг|ребен)|самогуб|суицид|самотн|одиночеств|"
             r"\bзсу\b|бригад|на фронті|на фронте|полон[іу]?\b.{0,10}(?:рос|рус)|обстріл|обстрел|балістик|баллистик|ракет|шахед|стріляють|стреляют|сирен|тривог[аиу]|тревог|вибух|взрыв|бомб|\bвійн|войн|мобіліз|мобилиз|"
             r"за вікном.{0,25}(?:херач|гуп|бах)|путін|путин|\bputin|трамп|\btrump|зеленськ|зеленск|umar[lł]|śmier[cć]|\bzmar[lł]|chorob|choruj|\brak(?:a|iem)?\b|depresj|niepełnospraw|wojn|розлучен|развод\b|rozwód|rozwod")
NEGATIVE = (r"спам|\bбот\w*\b|реклам|задовб|заеба|заїба|заєба|отъеб|від'їб|відпис|отпис|блок(?:ую|ну)|кринж|гівно|говно|бред|маячн|дурн|тупо|жах|ужас|лох|розвод|scam|spam|żenad|głup|beznadz|wariac|"
            r"негативн|ненавид|nienawid|шахрай|мошен|oszust")
PL_WORDS = (r"\b(?:nie|tak|w|z|jest|mam|jak|to|na|się|sie|dla|tylko|już|juz|ale|czy|dziar\w*|tatua\w*|moj\w*|chc\w*|bardzo|dzi[eę]k\w*|dok[lł]adnie|super|"
            r"jaki|jaka|ile|gdzie|kiedy|oczywi\w*|zostan\w*|własne|rękaw|praca|kanapa|jednak)\b")
COLLEAGUE = r"tattoo|tatto_|tatuaz|dziary|_ink\b|\.ink\b"
TATTOO_POST = r"тату|татух|наби|рукав|ескіз|эскиз|сеанс|майстр|мастер|tatua|dziar|rękaw|szkic|наб[ʼ'ь]"
ABOUT_TATTOO = {"свій майстер", "біль", "партак", "не шкодує", "сенс", "думає", "свіжа", "вже має"}
TALK_OK = ("дякую", "згода", "ні", "сміх", "похвала", "жиза")      # у розмові шаблоном лише це, решта потребує розуміння


def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("ʼ", "'").replace("’", "'")).strip()


def words(text):
    return re.findall(r"[^\W\d_]{2,}|\d+", text)


def delicate(low):
    return has(SENSITIVE, low)


def language(comment, parent=""):
    c = clean(comment).lower()
    if re.search(r"[іїєґ]", c):
        return "uk"
    if re.search(r"[ыэёъ]", c):
        return "ru"
    if re.search(r"[ąćęłńóśźż]", c):
        return "pl"
    if re.search(r"[а-я]", c):
        if re.search(r"\b(?:да|нет|что|как|уже|ещё|еще|только|хочу бы|спасибо|хорошо|очень|если|тебя|меня|мне|люблю|сделать|один раз|она|или|и)\b", c):
            return "ru"
        if re.search(r"\b(?:так|що|як|вже|ще|тільки|дякую|дуже|якщо|тебе|мене|зробити|або|та|й|де|теж)\b", c):
            return "uk"
        p = language(parent) if parent else "uk"
        return p if p != "pl" else "uk"
    if re.search(PL_WORDS, c):
        return "pl"
    return language(parent) if parent else "pl"


def section(theme, comment, parent="", known=None):
    """Розділ бази для коментаря або None, якщо шаблон тут не годиться."""
    t, low = clean(comment).lower(), clean(parent).lower()
    n = len(words(t))
    if n > 45:                                   # довга історія заслуговує на живу відповідь
        return None
    if not n:
        return "емодзі" if t else None
    bare = re.sub(r"[^\w\s%+]+", " ", t).strip()    # без смайлів і дужок у кінці
    for name, rx in SIMPLE[:3]:                  # короткі «так», «ні», «дякую»
        if re.search(rx, bare):
            return name
    asks = "?" in t
    if theme == "cars" and "nfs" not in low and has(r"need for speed|underground|most wanted", low) and n <= 6 and not asks:
        return "ігри"
    for name, rx in SECTIONS[theme]:
        if name == "моя тачка" and not has(dict(SECTIONS["cars"])["тачка"], t):
            continue
        if name in ABOUT_TATTOO and not (has(TATTOO_POST, low) or has(TATTOO_POST, t)):
            continue                             # «не знаю» під постом про каву не стосується тату
        if re.search(rx, t):
            return name
    if theme == "tattoo" and not asks and n <= 14 and has(TATTOO_POST, low):
        if re.search(MOTIF, t):
            return "мотив"
        if re.search(BODY, t):
            return "місце"
    if theme == "cars" and not asks and re.fullmatch(r"(?:десь |около |~|ok\.? )?\d[\d\s.,]*\+?(?: (?:раз\w*|шт\w*|razy))?", bare):
        return "цифра"
    if not asks and not re.search(r"переоцін|переоцен|przecenion|непопулярн|niepopularn", low):
        for name, mine, post in TOPICS:
            if name == "авто" and theme == "cars":
                continue
            if n <= 12 and re.search(post, low) and (re.search(mine, t) or n <= 4 and name in ("авто", "музика", "їжа", "кіно", "кава")):
                return name
    if n <= 10:
        for name, rx in SIMPLE[3:]:
            if re.search(rx, t):
                return "згода" if name == "похвала" and "?" in low else name
    return None


def analyse(acc, comment, parent, trigs, talk=False, direct=False, user=""):
    """direct=True: коментар стоїть прямо під нашим постом. talk=True: ми цій людині вже відповідали, вона пише далі."""
    t = clean(comment)
    low, n = t.lower(), len(words(t))
    lang = language(comment, parent)
    out = {"lang": lang if lang in acc.langs else acc.fallback, "sit": None, "trig": trigs, "long": n >= LONG, "human": False, "cat": None}
    if has(SPAM, low):
        return {**out, "route": "ignore", "why": "схоже на рекламу або збір", "trig": []}
    soft = delicate(low)
    if not soft:
        out["sit"] = section(acc.theme, comment, parent)
    if trigs:
        return {**out, "route": "card", "human": soft, "cat": "🎯 " + ", ".join(trigs), "why": "тригер"}
    if soft:
        return {**out, "route": "wait", "human": True, "cat": "🤍 Делікатне", "why": "особиста або болюча тема"}
    if not t:
        return {**out, "route": "wait", "human": True, "cat": "📷 Фото без тексту", "why": "фото або відео"}
    if has(NEGATIVE, low):
        return {**out, "route": "wait", "human": True, "cat": "⚠️ Негатив або сумнів", "why": "негатив"}
    if "@" in t or "http" in low:
        return {**out, "route": "wait", "human": True, "cat": "👥 Згадує іншу людину", "why": "згадка або посилання"}
    if out["sit"] is None and acc.theme == "tattoo" and direct and "?" not in t and has(COLLEAGUE, user.lower()):
        out["sit"] = "колега"
    if out["sit"] is None and direct and "?" not in t and n <= 6 and "?" in (parent or "") and not has(GIVEAWAY, parent.lower()):
        out["sit"] = "коротка відповідь"
    return {**out, "route": "auto", "cat": "💬 Без тригера", "why": "без тригера"}


def template_ok(it, bank):
    """Чи можна відповісти готовою фразою без людини й без Claude."""
    s = it.get("sit")
    if it["route"] != "auto" or it["human"] or not s or not bank.is_auto(s) or it["long"] or "?" in it["comment"] or len(words(it["comment"])) > 12:
        return False
    if it.get("talk"):
        return s in TALK_OK
    return bool(it.get("direct"))
