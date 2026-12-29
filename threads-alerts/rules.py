"""Вирішує без токенів і без інтернету, чи вартий коментар уваги майстра.

classify(текст) -> (категорія, причина) або (None, причина пропуску).
Слова можна дописувати: частина слова ловить усі закінчення (укр, рос, польська, англ).
"""
import re

OFFER = "💼 Пропозиція"
CLIENT = "🖤 Хоче тату"
EXPERT = "🎓 Потрібна порада майстра"
QUESTION = "❓ Питання до тебе"

TATTOO = (r"тату|татух|партак|наби(?:т|в|л|ю)|\bби(?:ти|ть)\b|перебит|перекри|рукав|ескіз|эскиз|блекворк|леттер|"
          r"tatua|\btatt|dziar|r[eę]kaw|szkic|wzór|blackwork|letter|cover")
WANT = (r"(?<!не )\bхоч(?:у|етьс?я|ется|емо|ем)\b|хотіл|хотел|хотів|планую|планирую|мрію|мечтаю|думаю (?:наб|зроб|сдел)|"
        r"\bchc[eę]\b|chcia[lł]|planuj[eę]|marz[eęy]|\bi want\b|\bwanna\b")

RULES = [
    (OFFER, "пише про приватні повідомлення", r"(?:в|у|на|до|do|na|w)\s+(?:приват|лічк|личк|дірект|директ|direct|priv|dm\b|інстаграм|инстаграм|insta)|\bдм\b|напиш[іи]ть мені|napisz do mnie"),
    (OFFER, "пропонує щось або співпрацю", r"співпрац|сотруднич|wsp[oó][lł]prac|кол+аб|coll?ab|бартер|barter|пропоную|предлагаю|proponuj[eę]|надішлю|пришлю|скину|замовити рекламу|"
                                         r"запрошу(?:ю|ємо)|приглаша(?:ю|ем)|zaprasza(?:m|my)"),
    (CLIENT, "питає про ціну", r"скільки (?:кошту|буде|візьм)|сколько (?:сто|будет|возьм)|ile (?:kosztuj|za|by|bierze)|почому|прайс|\bцін[аиу]\b|\bцен[аыу]\b|\bcen(?:a|y|nik)\b|how much|\bprice"),
    (CLIENT, "питає про запис", r"запис(?:ат|ь?с|и на|ь на)|як (?:до вас|до тебе) (?:потрап|запис)|как к (?:вам|тебе) (?:попас|запис)|вільн\w* (?:дат|місц|час)|свободн\w* (?:дат|мест|врем|окош)|"
                                r"um[oó]wi[cć]|\bwoln\w+ termin|zapisa[cć] si[eę]|\bbook(?:ing)?\b|напросила?с[ья]"),
    (CLIENT, "показує ідею або місце", r"(?:тут|сюди|сюда|tutaj|tu)\b.{0,25}(?:вмістити|набити|набить|поместить|zmie[sś]ci)"),
    (CLIENT, "має готовий ескіз", r"(?:ескіз|эскиз|szkic|projekt)\w* (?:уже |вже |ju[zż] )?(?:готов|gotow|є\b|есть\b)"),
    (CLIENT, "думає про тату", r"(?:думаю|забива|збираюсь|собираюсь).{0,40}(?:наби(?:ти|ть)|рукав|тату)|рукав (?:в|у) стил"),
    (CLIENT, "зупиняє відстань до Варшави", r"(?:далек|шкода|жаль|niestety|szkoda|daleko).{0,40}(?:варшав|warszaw)|(?:варшав|warszaw).{0,40}(?:далек|шкода|жаль|niestety|szkoda|daleko)"),
]

SPAM = (r"https?://(?!(?:www\.)?(?:threads|instagram)\.)|\bt\.me/|\bмонобанк|\bмоно\b.{0,5}\d{4}|\b\d{4}\s?\d{4}\s?\d{4}\s?\d{4}|(?:бер[ауіи]|на)\s+збір|\bзбір\b.{0,20}(?:на|для)|донат|zrzutk|"
        r"репост|криптовалют|\bcrypto|казино|casino|ставки на спорт|заробіток|заработок|zarobek|просування|продвижени[ея]|потрібен сайт")
OTHER_MASTER = r"записал[аи]?с[ья].{0,12}(?:мастер|майстр)|(?:мій|мой|моя|m[oó]j) (?:майстер|мастер|tatua)"


def clean(text):
    return re.sub(r"\s+", " ", (text or "").replace("ʼ", "'").replace("’", "'")).strip()


def classify(text):
    t = clean(text)
    low = t.lower()
    if not t or low in ("вам ответили", "вам відповіли"):
        return None, "без тексту"
    words = re.findall(r"[^\W\d_]{2,}", low)
    if re.search(SPAM, low):
        return None, "схоже на рекламу або збір"
    if not words:
        return None, "лише емодзі"
    if re.search(OTHER_MASTER, low) and "?" not in low:
        return None, "про іншого майстра"
    for cat, why, rx in RULES:
        if re.search(rx, low):
            return cat, why
    about = re.search(TATTOO, low)
    asks = "?" in t and len(words) >= 2
    if re.search(WANT, low) and (about or len(words) >= 5):
        return CLIENT, "каже, що хоче"
    if asks and (about or re.search(r"стил|styl|заж[иі]в|загоє|goj|goi|догляд|уход|pielęgn|болить|боліт|болит|болет|boli|bole|алерг|фарб|краск|\btusz|рубц|шрам|blizn|саун|мазь|крем", low)):
        return EXPERT, "питання про тату"
    if about and re.search(r"відмов|отказ|odm[oó]wi|не знаю|nie wiem|боюс|boj[eę] si|переробит|переделат|poprawi", low):
        return EXPERT, "має сумнів або проблему"
    if asks:
        return QUESTION, "питання"
    return None, "звичайна реакція"
