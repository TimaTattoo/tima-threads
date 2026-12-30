"""Розбирає коментар без токенів: наскільки він теплий, якою мовою, який розділ бази підходить і чи можна автовідповідь."""
import re

from rules import (CLIENT, DELICATE, EXPERT, OFFER, QUESTION, TATTOO, TATTOO_TALK, TALK, clean, classify, delicate)

HEAT = {CLIENT: 0, TALK: 1, OFFER: 2, EXPERT: 3, QUESTION: 4, TATTOO_TALK: 5, DELICATE: 6}

PL_WORDS = (r"\b(?:nie|tak|w|z|jest|mam|jak|to|na|się|sie|dla|tylko|już|juz|ale|czy|dziar\w*|tatua\w*|moj\w*|chc\w*|bardzo|dzi[eę]k\w*|dok[lł]adnie|super|"
            r"jaki|jaka|ile|gdzie|kiedy|oczywi\w*|zostan\w*|własne|rękaw|praca|kanapa|jednak)\b")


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


# Порядок важливий: перший збіг перемагає. (розділ бази, слова в коментарі)
SECTIONS = [
    ("догляд", r"заж[иі]в|загоє|загою|\bgoi\b|goje|догляд|уход за|pielęgn|мазь|крем|саун|плівк|пленк|\bfoli"),
    ("ціна", r"скільки (?:кошту|буде|візьм)|сколько (?:сто|будет|возьм)|ile (?:kosztuj|za|by|bierze)|почому|прайс|\bцін[аиу]\b|\bцен[аыу]\b|\bcen(?:a|y|nik)\b|how much|\bprice"),
    ("гроші", r"(?:нема|немає|нет|без|ні|nie mam|brak).{0,12}(?:грош|денег|деньг|kasy|pieni)|(?:грош|деньг|kas).{0,8}(?:нема|нет|ні\b|brak)|бомж|як буде гроші|jak będzie kasa"),
    ("перекриття", r"перекри|перебит|перероб|передел|cover|zakry|обнов(?:ити|лю|ить)|оновит|poprawi"),
    ("розіграш", r"розіграш|розыгрыш|конкурс|\bумови\b|\bусловия\b|losowan|konkurs|giveaway|беру участь|участвую|biorę udział"),
    ("стиль", r"стил(?:і|ь|е|ях).{0,25}(?:працю|робиш|робите|работа|делае|бʼ|б'єш)|(?:працю|работа|делае|робиш|robisz|pracuj).{0,25}(?:стил|styl)|jakim stylu"),
    ("місто", r"^(?:а |і |и |a )?(?:ви |ти |вы |ты )?(?:де|звідки|в якому місті|з якого міста|где|откуда|в каком городе|из какого города|gdzie|sk[aą]d|w jakim mie[sś]cie|z jakiego miasta)\b(?!.*(?:бол|наб|boli|tatua)).{0,45}\?|варшаві працю|варшаве работа"),
    ("далеко", r"(?:далек|шкода|жаль|niestety|szkoda|daleko|не с |не з ).{0,40}(?:варшав|warszaw|польщ|польш)|(?:варшав|warszaw).{0,40}(?:далек|шкода|жаль|niestety|szkoda|daleko)|живу (?:далеко|в |у |не)"),
    ("дірект", r"(?:в|у|на|до|do|na|w)\s+(?:приват|лічк|личк|дірект|директ|direct|priv|dm\b|інстаграм|инстаграм|insta)|\bдм\b|напиш[іи]ть мені|napisz do mnie"),
    ("запис", r"запис(?:ат|ь?с|и на|ь на)|вільн\w* (?:дат|місц|час)|свободн\w* (?:дат|мест|врем|окош)|um[oó]wi[cć]|\bwoln\w+ termin|zapisa[cć]|\bbook(?:ing)?\b|напросила?с[ья]"),
    ("біль", r"\bбол(?:ить|ит|яче|ьно|ю|ь|и|і)\b|біль|боюс|боїш|страшно|\bboli\b|\bból|boj[eę] si|boles"),
    ("ескіз", r"ескіз|эскиз|szkic|projekt\b|референс|referenc"),
    ("рукав", r"рукав|на всю спин|вся спин|на спин.{0,20}(?:та|і|и) |r[eę]kaw|całych plec|całe plecy|\bsleeve"),
    ("партак", r"партак|партач|портак"),
    ("не шкодує", r"не (?:шкоду|жале)|nie żału|жодно(?:ї|го) не|ні про що не"),
    ("сенс", r"сенс|смысл|зміст|\bsens\b|znaczeni|истори[яюй]|історі|histori"),
    ("думає", r"не знаю|nie wiem|думаю|вагаю|сомнева|вибира|выбира|waham|zastanawia|потом придумаю"),
    ("свіжа", r"(?:щойно|вчора|сьогодні|недавно|нарешті|наконец-то|вчера|сегодня|только что|wczoraj|dzisiaj|właśnie|świeżutk).{0,30}(?:наби|зроби|сдела|татуї|zrobi|dziar|tatua)|забивають прямо|\bbʼє а я"),
    ("вже має", r"(?:маю|є|имею|есть|mam)\s+(?:вже |уже |już )?(?:\d+|одн|дв|три|чотир|четыр|пʼят|пять|jeden|dwa|trzy|kilka|більше|кілька|несколько)|вже\s+\d+|уже\s+\d+|już\s+\d+|\b\d+\s*(?:тату|татух|tatua|dziar)|всього одне"),
    ("ідея", r"\bхоч(?:у|ется|еться)\b.{6,}|\bchc[eę]\b.{6,}|chcia[lł].{6,}|хотіл.{6,}|хотел.{6,}|планую|планирую|planuj"),
    ("хоче", r"\bхоч(?:у|ется|еться)\b|\bchc[eę]\b|мрію|мечтаю|marz"),
]
TOPICS = [  # прості розмови: дивимось і на коментар, і на пост над ним
    ("кава", r"\bкав[аиуоі]|\bкоф|енергетик|энергетик|\bча[йюя]\b|чаю|\bkaw|herbat|energetyk", r"кава|кофе|енергетик|энергетик|kawa|energetyk"),
    ("тварини", r"\bкіт\b|\bкот\b|кішк|кошк|собак|\bпес\b|\bpies|\bkot\b|psem|psa\b", r"собак|кіт|\bpies|\bkot\b"),
    ("дім", r"диван|спати|спать|\bсон\b|вдома|дома\b|kanap|\bspa[cć]\b|w domu|łóżk", r"диван|kanapa|спати|спать"),
    ("авто", r"\bавто|машин|мотоц|байк|метро|такс|\bbolt\b|\buber|\bauto\b|motocyk|metro", r"taxi|такс|uber|bolt|метро|rower|велосипед"),
    ("музика", r"музик|музык|трек|пісн|песн|альбом|muzyk|piosenk|spotify|подкаст", r"трек|пісн|песн|muzyk|piosenk|utwór|track"),
    ("кіно", r"фільм|фильм|серіал|сериал|сери[яюй]|аніме|аниме|книг|film|serial|książk|anime|netflix", r"фільм|фильм|серіал|сериал|film|serial"),
    ("їжа", r"кебаб|шаурм|піц|пицц|суші|суши|борщ|kebab|pizza|sushi|burger|їсти|jedzeni", r"кебаб|їжа|еда\b|kebab|jedzeni|ресторан"),
]
SIMPLE = [
    ("дякую", r"^(?:дуже |большое |щиро |bardzo |wielkie )?(?:дякую|спасиб\w*|dzi[eę]k\w*|thx|thanks)\b.{0,15}$"),
    ("згода", r"^(?:так|да|ага|угу|точно|згод(?:ен|на|ний|ні)|согласн?\w*|звісно|конечно|звичайно|tak(?! jak)|dok[lł]adnie|oczywi\w*|pewnie|jasne|zgadza\w*|100|\+|факт|это факт|yes)\b.{0,18}$|^\+$|^100\s*%?$"),
    ("ні", r"^(?:ні|нет|не|неа|нє|nie|no|nope|ніколи|никогда|nigdy)$"),
    ("жиза", r"жиз[аы]|жизнен|знайом[аео]|знаком|\bріл\b|\bрил\b|\breal\b|є таке|есть такое|samo życie|znam to"),
    ("похвала", r"\bклас\b|класно|классно|крут[оьяі]|топ\b|супер|кайф|гарно|красиво|вогонь|огонь|мощно|потужно|идеальн|ідеальн|\bsuper\b|świetn|pięk|sztos|zajebi|ładn|nice\b|\bcool\b"),
    ("сміх", r"^(?:[ахвпa-hх]*(?:ах|ха|хах|haha|xd)\w*)[\s!).]*$|\bxd+\b|ах[ах]{2,}|ха[ха]{2,}|\bhaha"),
]
NEGATIVE = (r"спам|\bбот\w*\b|реклам|задовб|заеба|заїба|заєба|отъеб|від'їб|відпис|отпис|блок(?:ую|ну)|кринж|гівно|говно|бред|маячн|дурн|тупо|жах|ужас|лох|розвод|scam|spam|żenad|głup|beznadz|wariac")
MASTER = r"tattoo|tatuaz|dziary|_ink\b|\.ink\b"
BODY = r"\bлоб|плеч|\bрук[аиуі]\b|\bног[аиуі]\b|спин|\bше[яюії]|ребр|стегн|бедр|литк|\bікр|\bикр|голен|груд|живот|кист|пал(?:ець|ец|ьц)|лікт|локт|колін|колен|зап.?яст|запяст|передпліч|предплеч|ключиц|вух|\bух[оа]\b|ramię|ramien|\bręk|\bnog|plec|szyj|żebr|\budo|udzie|łydk|brzuch|nadgarst|kostk|przedram"
MOTIF = r"\b(?:дракон|череп|змі[яїю]|зме[яюи]|роз[аиу]\b|напис|надпис|лео|вовк|волк|сакур|квіт|цвет(?:ы|ок)|павук|паук|кинджал|кинжал|хрест|крест|серце|сердц|метелик|бабочк|ангел|демон|самура|маск|браслет|аніме|анимеш|тигр|\bлев\b|\bлис|smok|czaszk|wąż|węż|róż[aeyę]|napis|kwiat|pająk|serc|motyl|anio[lł]|wilk|orzeł)"
ABOUT_POST = r"тату|татух|наби|рукав|ескіз|эскиз|сеанс|майст|мастер|tatua|dziar|rękaw|szkic|череп|наб[ʼ'ь]"


ASKS = r"(?:а |і |и |a )?(?:де|як|чому|коли|хто|скільки|навіщо|где|как|почему|когда|кто|сколько|зачем|gdzie|jak|dlaczego|kiedy|ile)\b(?! (?:раз|же|завжди|всегда|zawsze|i |и |і |на мене|по мне|dla mnie))"
GIVEAWAY = r"розіграш|розыгрыш|закріп|закреп|przypięt|безкоштовн|бесплатн|za darmo|получит от меня тату|одарува"
IDEA_POST = (r"що б .{0,20}наб|что бы .{0,25}(?:наб|бил)|набил бы|co (?:by[sś]|wydziara)|wydziara[lł]|wymarzon|мрії|мечты|тату на (?:памят|згадк)|яке тату|какое тату|"
             r"jaki tatuaż|выбирай|обирай|опиши|фразу, котор|для тату")


def words(text):
    return re.findall(r"[^\W\d_]{2,}|\d+", text)


def is_tattoo_post(parent):
    return bool(re.search(ABOUT_POST, clean(parent).lower()))


def section(comment, parent="", user=""):
    """Розділ бази для коментаря або None, якщо шаблон тут не годиться."""
    t, low = clean(comment).lower(), clean(parent).lower()
    n = len(words(t))
    if n > 45 or not n:                          # довга історія заслуговує на живу відповідь
        return None
    bare = re.sub(r"[^\w\s%+]+", " ", t).strip()    # без смайлів і дужок у кінці
    for name, rx in SIMPLE[:3]:                  # короткі «так», «ні», «дякую»
        if re.search(rx, bare):
            return name
    for name, rx in SECTIONS:
        if re.search(rx, t):
            return name
    asks = "?" in t
    if is_tattoo_post(parent) and n <= 14 and not asks or re.search(TATTOO, t):
        if re.search(MOTIF, t):
            return "мотив"
        if re.search(BODY, t):
            return "місце"
    if not asks and not re.search(r"переоцін|переоцен|przecenion|непопулярн|niepopularn", low):
        for name, mine, post in TOPICS:
            if n <= 12 and re.search(post, low) and (re.search(mine, t) or n <= 4 and name in ("авто", "музика", "їжа", "кіно", "кава")):
                return name
    if n <= 10:
        for name, rx in SIMPLE[3:]:
            if re.search(rx, t):
                return "згода" if name == "похвала" and "?" in low else name
    return None


def analyse(comment, parent="", user="", talk=False, direct=False):
    """direct=True: коментар стоїть прямо під нашим постом.
    talk=True: ми цій людині вже відповідали, вона пише далі."""
    cat, why = classify(comment, parent, about_post=ABOUT_POST, body=BODY, motif=MOTIF)
    low = clean(comment).lower()
    if talk and cat in (None, TATTOO_TALK, QUESTION) and why not in ("схоже на рекламу або збір", "лише емодзі"):
        cat, why = TALK, "відписали тобі"
    sit = None if cat == DELICATE else section(comment, parent, user)
    if why in ("схоже на рекламу або збір", "лише емодзі", "без тексту"):
        return {"cat": cat, "why": why, "sit": None, "lang": language(comment, parent)}
    if why == "про іншого майстра":
        sit = "свій майстер"
    tattoo = is_tattoo_post(parent) or bool(re.search(TATTOO, low))
    if tattoo and re.fullmatch(r"(?:я |вже |уже |ju[zż] )*(?:знаю|шукаю|ищу|wiem|szukam|я|хочу|беру участь|участвую)\W*", low):
        cat, why, sit = cat if cat == TALK else CLIENT, "відгукується на пост", "хоче"
    if cat is None and tattoo and sit in ("гроші", "хоче", "ідея", "запис", "ціна", "далеко", "перекриття", "рукав") or (
            cat is None and tattoo and re.search(r"боюс|страшно|boj[eę] si|strach", low)):
        cat, why = CLIENT, "говорить, що хоче або що заважає"
    elif cat is None and tattoo and sit in ("свіжа", "вже має", "партак", "сенс", "не шкодує", "місце", "мотив", "ескіз", "біль",
                                            "свій майстер", "думає"):
        cat, why = TATTOO_TALK, "говорить про тату"
    if sit is None and cat in (None, TATTOO_TALK) and "?" not in low and (
            re.search(MASTER, user.lower()) or re.search(r"(?:теж|тоже|też) (?:роблю|бʼю|б'ю|бью|robię|майстер|мастер)", low)):
        sit, cat, why = "колега", TATTOO_TALK, "схоже, колега"
    if cat is None and re.match(ASKS, low):
        cat, why = QUESTION, "питання без знака питання"
    if cat is None and direct and "?" not in low and words(low):
        post = clean(parent).lower()
        if re.search(GIVEAWAY, post):
            cat, why = TATTOO_TALK, "відгук на розіграш"
        elif re.search(IDEA_POST, post) and sit is None and not re.search(r"нічого|ничего|ніде|нигде|жодн", low):
            cat, why, sit = TATTOO_TALK, "називає свою ідею", "ідея" if len(words(low)) <= 12 else None
        elif sit is None and "?" in post and len(words(low)) <= 6:
            sit = "коротка відповідь"
    return {"cat": cat, "why": why, "sit": sit, "lang": language(comment, parent)}


def can_auto(info, comment, bank, direct):
    """Автовідповідь лише прямо під нашим постом і лише для коротких простих реплік: не про тату, без питання, без негативу й посилань."""
    low = clean(comment).lower()
    return bool(direct and info["cat"] is None and info["sit"] and bank.is_auto(info["sit"]) and "?" not in comment
                and "@" not in comment and "http" not in low and len(words(low)) <= 12
                and not re.search(NEGATIVE, low) and not delicate(low))
