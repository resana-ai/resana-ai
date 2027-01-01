"""Generate the public Persian intake benchmark inside the isolated benchmark job."""

import argparse
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import random
import re
import shutil
import stat
from statistics import NormalDist
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


SEEDS = {
    "development": "dc7d35a190df40d78e9855647a02a18e",
    "holdout": "83e21cb487b34c959a0d62fde65a3b14",
    "confirmation": "2f9b631f00f074118ab0f84935e860df",
}
KINDS = ("pdf", "docx", "scan")
FONTS = ("Noto Naskh Arabic", "DejaVu Sans", "FreeSerif")
LATIN_FONT = "Liberation Sans"
ROOT = Path("/work")
OUTPUT = ROOT / "bench/cases"
AS_OF = 1405


def check_job(output: Path) -> None:
    """Use the same lease and task evidence as the isolated launcher."""
    marker = ROOT / ".resana-opensandbox"
    receipt = ROOT / "output/runtime.json"
    if (
        sys.platform != "linux"
        or sys.version_info[:2] != (3, 14)
        or os.getuid() != 0
        or Path.cwd() != ROOT
        or Path(__file__).resolve() != ROOT / "job/corpus.py"
        or output != OUTPUT
        or output.resolve() != OUTPUT
        or Path("/var/run/docker.sock").exists()
        or any(os.environ.get(k) for k in ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_ACTIONS"))
    ):
        raise RuntimeError
    for file in (marker, receipt):
        info = file.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o077:
            raise RuntimeError
    lease = marker.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", lease):
        raise RuntimeError
    runtime = json.loads(receipt.read_text(encoding="utf-8"))
    if runtime.get("task") != "benchmark" or not runtime.get("opensandbox"):
        raise RuntimeError
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise FileExistsError


def stream(split: str, key: str) -> random.Random:
    digest = sha256(f"{SEEDS[split]}/{key}".encode()).digest()
    return random.Random(int.from_bytes(digest, "big"))


# Given names may recur across families. Each split has its own family names.
GIVEN = (
    ("نیلوفر", "niloofar"), ("بهار", "bahar"), ("علیرضا", "alireza"),
    ("سینا", "sina"), ("الهام", "elham"), ("کیوان", "keyvan"),
    ("پریسا", "parisa"), ("امیرحسین", "amir"), ("نرگس", "narges"),
    ("رضا", "reza"), ("فرزانه", "farzaneh"), ("داریوش", "dariush"),
    ("شبنم", "shabnam"), ("حامد", "hamed"), ("فاطمه‌زهرا", "zahra"),
    ("محمدجواد", "javad"), ("مرجان", "marjan"), ("پویا", "pouya"),
    ("مینا", "mina"), ("سامان", "saman"), ("آیدا", "ayda"),
    ("کیان", "kian"), ("مهسا", "mahsa"), ("محمدرضا", "mreza"),
    ("آتنا", "atena"), ("آرش", "arash"), ("سارا", "sara"),
    ("بهنام", "behnam"), ("مریم", "maryam"), ("مجتبی", "mojtaba"),
)
FAMILIES = {
    "development": (
        ("میرزایی", "mirzaei"), ("زارعی", "zarei"), ("نیک‌خواه", "nikkhah"),
        ("بهرامی", "bahrami"), ("صفری", "safari"), ("شریفی", "sharifi"),
        ("شکیبا", "shakiba"), ("حیدری", "heydari"), ("سلیمی", "salimi"),
        ("کیانی", "kiani"), ("نجفی", "najafi"), ("میرحسینی", "mirhosseini"),
        ("علی‌پور", "alipour"), ("فیروزی", "firoozi"), ("پناهی", "panahi"),
        ("قاسمی", "ghasemi"), ("شفیعی", "shafiei"), ("کریمیان", "karimian"),
        ("کوهی", "kouhi"), ("نوری", "noori"), ("صابری", "saberi"),
    ),
    "holdout": (
        ("طاهری", "taheri"), ("نیک‌نژاد", "niknejad"), ("حسینی", "hoseini"),
        ("پارسایی", "parsaei"), ("عبدی", "abdi"), ("جعفری", "jafari"),
        ("فرهادی", "farhadi"), ("اکبری", "akbari"), ("کاظمی", "kazemi"),
        ("خلیلی", "khalili"), ("سعیدی", "saeedi"), ("معینی", "moeini"),
        ("قدیری", "ghadiri"), ("خسروی", "khosravi"), ("نعمتی", "nemati"),
        ("باقری", "bagheri"), ("مهدی‌زاده", "mehdizadeh"), ("شاکری", "shakeri"),
        ("حمیدی", "hamidi"), ("شجاعی", "shojaei"), ("رحیمی", "rahimi"),
    ),
    "confirmation": (
        ("رضایی", "rezaei"), ("دادگر", "dadgar"), ("مجیدی", "majidi"),
        ("معصومی", "masoumi"), ("عظیمی", "azimi"), ("فلاحی", "fallahi"),
        ("بختیاری", "bakhtiari"), ("جمالی", "jamali"), ("اکرم‌پور", "akrampour"),
        ("عباس‌زاده", "abbaszadeh"), ("آشتیانی", "ashtiani"), ("وثوقی", "vosoughi"),
        ("انصاری", "ansari"), ("خشایار", "khashayar"), ("زاهدی", "zahedi"),
        ("شهبازی", "shahbazi"), ("راستگو", "rastgoo"), ("زمانی", "zamani"),
        ("ابراهیمی", "ebrahimi"), ("میرزاپور", "mirzapour"), ("مهرابی", "mehrabi"),
    ),
}
CITIES = ("تهران", "کرج", "اصفهان", "مشهد", "شیراز", "تبریز", "ساری", "قزوین",
          "یزد", "اهواز", "رشت", "کاشان", "گرگان", "کرمان", "همدان", "اراک")
STUDIOS = ("اندیشه", "فردای", "گسترش", "سازندگان", "گروه", "راهکارهای", "آفرینش", "توسعه")
BRANDS = ("آوند", "نقش", "آوای", "پرتو", "موج", "گوی", "چکاد", "سپند", "نگار", "آفاق")
BRANCHES = ("نیلی", "زرین", "دانا", "سبز", "روشن", "ماندگار", "سحر", "مهر", "کوهستان")


@dataclass(frozen=True)
class Career:
    role: str
    major: str
    skills: str
    focus: str
    result: str


CAREERS = (
    Career("کارشناس کنترل کیفیت", "مهندسی صنایع", "نمونه‌برداری، کنترل فرایند و تحلیل ریشه خطا",
           "بازرسی اقلام ورودی و بررسی علت برگشت سفارش‌ها",
           "برای ثبت ایرادهای تکراری فرم مشترکی با تیم تولید طراحی کردم."),
    Career("طراح محصول", "طراحی صنعتی", "تحقیق کاربر، نمونه‌سازی و طراحی تعاملی",
           "بازطراحی مسیر خرید و آزمون کاربردپذیری",
           "پس از مصاحبه با خریداران، مراحل ثبت نشانی را کوتاه‌تر کردم."),
    Career("برنامه‌نویس وب", "مهندسی کامپیوتر", "پایتون، پایگاه داده و آزمون خودکار",
           "توسعه سامانه پیگیری سفارش و نگهداری سرویس‌های داخلی",
           "برای تغییر وضعیت سفارش‌ها آزمون‌های خودکار نوشتم و مستندات را به‌روز کردم."),
    Career("حسابدار", "حسابداری", "مغایرت‌گیری، تهیه تراز و کار با اکسل",
           "رسیدگی به اسناد فروش و تطبیق حساب‌های بانکی",
           "گزارش مطالبات سررسیدشده را برای نشست‌های هفتگی مالی آماده کردم."),
    Career("کارشناس منابع انسانی", "مدیریت منابع انسانی", "مصاحبه رفتاری، آموزش و برنامه‌ریزی",
           "هماهنگی مصاحبه و برنامه ورود همکاران تازه",
           "با مشارکت سرپرستان، برنامه آشنایی کارکنان با واحدهای سازمان را تدوین کردم."),
    Career("تحلیلگر داده", "آمار", "تحلیل آماری، مصورسازی و طراحی گزارش",
           "بررسی روند سفارش‌ها و سنجش عملکرد شعب",
           "گزارش فروش روزانه را با همکاری تیم عملیات به داشبورد تعاملی تبدیل کردم."),
    Career("مهندس برق", "مهندسی برق", "نقشه‌خوانی، برق صنعتی و عیب‌یابی",
           "کنترل تابلوهای توزیع و بازبینی نقشه‌های اجرایی",
           "فهرست کنترل دوره‌ای تجهیزات را به همراه تکنسین‌های کارگاه تکمیل کردم."),
    Career("کارشناس فروش", "مدیریت بازرگانی", "مذاکره، ارائه محصول و مدیریت ارتباط با مشتری",
           "نیازسنجی خریداران سازمانی و پیگیری پیشنهادهای فروش",
           "برای هر گروه از مشتریان راهنمای انتخاب محصول تهیه کردم."),
    Career("کارشناس پشتیبانی", "فناوری اطلاعات", "پاسخ‌گویی تلفنی، مستندسازی و رفع اشکال",
           "بررسی درخواست‌های فنی و پیگیری خرابی تا زمان رفع مشکل",
           "پاسخ پرسش‌های پرتکرار را با استفاده از تجربه همکاران شیفت عصر بازنویسی کردم."),
    Career("برنامه‌ریز تولید", "مهندسی صنایع", "کنترل موجودی، زمان‌بندی و برآورد ظرفیت",
           "تنظیم برنامه تولید و کنترل موجودی مواد اولیه",
           "زمان تقریبی تحویل هر سفارش را با در نظر گرفتن ظرفیت خط محاسبه کردم."),
    Career("کارشناس تولید محتوا", "زبان و ادبیات فارسی", "ویرایش، گزارش‌نویسی و بهینه‌سازی محتوا",
           "برنامه‌ریزی تقویم انتشار و ویرایش متن معرفی محصولات",
           "برای یکدست شدن نوشته‌های تحریریه، شیوه‌نامه ویرایش تهیه کردم."),
    Career("مسئول تدارکات", "مدیریت صنعتی", "استعلام قیمت، عقد قرارداد و ارزیابی تأمین‌کننده",
           "تهیه اقلام مصرفی و مقایسه پیشنهادهای تأمین‌کنندگان",
           "تقویم سفارش‌گذاری اقلام ضروری را بر اساس سابقه مصرف کارگاه تنظیم کردم."),
    Career("کارشناس شبکه", "مهندسی کامپیوتر", "لینوکس، مجازی‌سازی و نگهداری زیرساخت",
           "پایش ارتباط شعب و رسیدگی به درخواست‌های دسترسی",
           "راهنمای راه‌اندازی تجهیزات شعب را برای استفاده تیم پشتیبانی محلی نوشتم."),
    Career("طراح گرافیک", "ارتباط تصویری", "صفحه‌آرایی، تصویرسازی و آماده‌سازی چاپ",
           "طراحی هویت بصری و آماده‌سازی کاتالوگ محصولات",
           "برای انتشار نسخه دیجیتال کاتالوگ، قالبی مناسب نمایشگرهای کوچک طراحی کردم."),
    Career("کارشناس آزمایشگاه", "شیمی کاربردی", "کنترل مواد، کالیبراسیون و تحلیل نتایج",
           "بررسی مشخصات مواد اولیه و ثبت نتایج آزمون‌ها",
           "نمونه‌های خارج از محدوده را شناسایی و علت اختلاف را با تیم فنی بررسی کردم."),
    Career("هماهنگ‌کننده ارسال", "مدیریت بازرگانی", "مسیریابی، کنترل بارنامه و برنامه‌ریزی توزیع",
           "هماهنگی رانندگان و برنامه‌ریزی ارسال به شعب",
           "وضعیت تحویل محموله‌های دیررس را تا رسیدن به مقصد به خریداران گزارش دادم."),
)


@dataclass(frozen=True)
class Person:
    identity: str
    name: str
    mobile: str
    email: str
    city: str
    company: str
    career: Career
    start: int


def population(split: str) -> list[Person]:
    rng = stream(split, "people")
    names = rng.sample([(g, s) for g in GIVEN for s in FAMILIES[split]], 216)
    # Eight namesakes of paired people, sixteen of singletons. Different contacts
    # always denote different people, including when their work histories match.
    twins = rng.sample(range(60), 8) + rng.sample(range(60, 216), 16)
    rng.shuffle(twins)
    numbers = rng.sample(range(10_000, 100_000), 240)
    mail_tags = rng.sample(range(100, 1000), 240)
    prefix = {"development": "090005", "holdout": "090006", "confirmation": "090007"}[split]
    people = []
    for i, number in enumerate(numbers):
        source = twins[i - 216] if i >= 216 else i
        (first, latin), (last, family) = names[source]
        email = rng.choice((latin, latin[0])) + rng.choice((".", "_", "")) + family
        email += str(mail_tags[i]) + "@" + rng.choice(("baran", "abr", "nama", "post")) + ".test"
        city = rng.choice(CITIES)
        company = " ".join(rng.choice(pool) for pool in (STUDIOS, BRANDS, BRANCHES))
        career, start = rng.choice(CAREERS), rng.randint(1396, AS_OF - 1)
        if i >= 228:
            peer = people[source]
            city, company, career, start = peer.city, peer.company, peer.career, peer.start
        people.append(Person(f"{rng.getrandbits(96):024x}", f"{first} {last}", prefix + str(number),
                             email, city, company, career, start))
    return people


def assignments(split: str) -> list[tuple[int, int, str]]:
    # Each unordered combination occurs twenty times. Shuffle the intake order
    # independently of the names, contact details, layouts and scan treatment.
    rows = [(i, edition, KINDS[(i + edition) % 3])
            for i in range(240) for edition in range(2 if i < 60 else 1)]
    stream(split, "order").shuffle(rows)
    return rows


@dataclass(frozen=True)
class Line:
    style: str
    text: str
    contact: str = ""


@dataclass(frozen=True)
class Page:
    font: str
    layout: str
    color: str
    name: str
    personal: list[Line]
    main: list[Line]


def digits(text: str, style: int) -> str:
    alphabet = ("0123456789", "۰۱۲۳۴۵۶۷۸۹", "٠١٢٣٤٥٦٧٨٩")[style]
    return text.translate(str.maketrans("0123456789", alphabet))


def mobile_form(number: str, variant: int) -> str:
    a, b, c = number[:4], number[4:7], number[7:]
    return (number, f"{a} {b} {c}", f"{a}-{b}-{c}", f"+98 {a[1:]} {b} {c}",
            "+98" + number[1:], f"0098 {a[1:]} {b} {c}")[variant]


def compose(split: str, person: Person, edition: int) -> Page:
    style = stream(split, person.identity + "/design")
    choice = stream(split, f"{person.identity}/wording/{edition}").choice
    layout = ("classic", "center", "columns")[(style.randrange(3) + edition) % 3]
    font = FONTS[(style.randrange(3) + edition) % 3]
    color = choice(("164D61", "573F70", "164F43", "354461", "643D31"))
    name = person.name
    if edition:
        name = name.replace("ی", "ي").replace("ک", "ك").replace("‌", choice(("", " ")))
    number = mobile_form(person.mobile, (style.randrange(6) + edition * 3) % 6)
    number = digits(number, (style.choice((0, 0, 1, 1, 2)) + edition) % 3)
    local, domain = person.email.split("@")
    email = local + "@" + (domain.upper() if edition else domain)
    dates = choice((f"{person.start} تا {AS_OF}", f"از {person.start} تا {AS_OF}",
                    f"{person.start} – {AS_OF}"))
    career = person.career
    personal = [
        Line("heading", choice(("اطلاعات تماس", "راه‌های ارتباطی", "تماس با من"))),
        Line("body", choice(("شماره همراه", "تلفن همراه", "موبایل", "شماره تماس")) + ":", number),
        Line("body", choice(("رایانامه", "ایمیل", "پست الکترونیکی")) + ":", email),
        Line("body", choice(("محل سکونت", "شهر", "ساکن")) + ": " + person.city),
    ]
    work = [
        Line("heading", choice(("تجربه کاری", "سوابق شغلی", "سابقه کار", "مسیر حرفه‌ای"))),
        Line("strong", choice(("عنوان شغلی", "سمت", "نقش")) + ": " + career.role),
        Line("body", choice(("شرکت", "محل کار", "کارفرما")) + ": " + person.company),
        Line("body", choice(("مدت همکاری", "بازه زمانی", "سال‌های فعالیت")) + ": "
             + digits(dates, choice((0, 1, 1, 1, 2)))),
        Line("body", choice(("مسئولیت اصلی من ", "محور فعالیت من ")) + career.focus + " است."),
        Line("body", career.result),
    ]
    education = [Line("heading", choice(("تحصیلات", "پیشینه تحصیلی", "تحصیلات دانشگاهی"))),
                 Line("body", "کارشناسی " + career.major)]
    skills = [Line("heading", choice(("مهارت‌ها", "توانمندی‌ها", "تخصص‌های من"))),
              Line("body", career.skills)]
    if layout == "columns":
        personal += education
        main = work + skills
    elif layout == "center":
        main = skills + work + education
    else:
        main = work + education + skills
    return Page(font, layout, color, name, personal, main)


def html_lines(lines: list[Line]) -> str:
    parts = []
    for line in lines:
        value = escape(line.text)
        if line.contact:
            value += f' <span lang="en" dir="ltr">{escape(line.contact)}</span>'
        parts.append(f'<p class="{line.style}">{value}</p>')
    return "".join(parts)


def pdf_page(page: Page, fonts) -> bytes:
    from weasyprint import HTML

    # No file names, external assets, scripts or remote fonts in the document.
    style = f"""
        @page {{ size: A4; margin: 19mm 17mm; }}
        body {{ margin: 0; color: #222; font: 13pt/1.65 "{page.font}"; }}
        h1 {{ font-size: 23pt; color: #{page.color}; margin: 0 0 8pt;
              border-bottom: 1.5pt solid; padding-bottom: 4pt; }}
        p {{ margin: 0 0 5pt; }}
        .heading {{ font-size: 15pt; color: #{page.color}; margin: 12pt 0 5pt;
                    border-bottom: 0.6pt solid #a2acbc; }}
        .heading, .strong {{ font-weight: bold; }}
        span {{ font-family: "{LATIN_FONT}"; font-size: 12pt; unicode-bidi: isolate; }}
        .center h1, .center aside {{ text-align: center; }}
        .center .heading {{ padding: 2pt 6pt; background: #edf1f4; border: 0; }}
        .columns .content {{ display: table; table-layout: fixed; width: 100%; }}
        .columns aside, .columns main {{ display: table-cell; vertical-align: top; }}
        .columns aside {{ width: 38%; padding: 0 7pt 12pt; background: #edf1f4; }}
        .columns span {{ display: block; font-size: 10pt; text-align: right; }}
        .columns main {{ padding-right: 12pt; }}
    """
    html = (
        f'<html lang="fa" dir="rtl"><head><style>{style}</style></head>'
        f'<body class="{page.layout}"><h1>{escape(page.name)}</h1><div class="content">'
        f'<aside>{html_lines(page.personal)}</aside><main>{html_lines(page.main)}</main>'
        '</div></body></html>'
    )
    document = HTML(string=html).render(font_config=fonts)
    if len(document.pages) != 1:
        raise ValueError
    return document.write_pdf()


def word_page(page: Page) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_DIRECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt, RGBColor

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = Mm(17)
    section.top_margin = section.bottom_margin = Mm(19)
    properties = document.core_properties
    properties.author = properties.last_modified_by = properties.comments = ""
    properties.created = properties.modified = datetime(2025, 1, 1, tzinfo=UTC)

    def fill(paragraph, line, centered=False):
        paragraph._p.get_or_add_pPr().append(OxmlElement("w:bidi"))
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if centered else WD_ALIGN_PARAGRAPH.RIGHT
        paragraph.paragraph_format.line_spacing = 1.22
        paragraph.paragraph_format.space_before = Pt(10 if line.style == "heading" else 0)
        paragraph.paragraph_format.space_after = Pt(5)
        size = {"title": 22, "heading": 15}.get(line.style, 13)
        emphasized = line.style != "body"
        run = paragraph.add_run(line.text)
        run.font.name = page.font
        run.font.size = Pt(size)
        run.font.bold = run.font.cs_bold = emphasized
        run.font.rtl = True
        if line.style in ("title", "heading"):
            run.font.color.rgb = RGBColor.from_string(page.color)
        attrs = run._r.get_or_add_rPr()
        attrs.rFonts.set(qn("w:cs"), page.font)
        cs_size = OxmlElement("w:szCs")
        cs_size.set(qn("w:val"), str(2 * size))
        attrs.append(cs_size)
        if line.contact:
            narrow = page.layout == "columns"
            contact = paragraph.add_run(("\n" if narrow else " ") + line.contact)
            contact.font.rtl = False
            contact.font.name = LATIN_FONT
            contact.font.size = Pt(10 if narrow else 12)

    center = page.layout == "center"
    fill(document.add_paragraph(), Line("title", page.name), center)
    if page.layout == "columns":
        table = document.add_table(rows=1, cols=2)
        table.table_direction = WD_TABLE_DIRECTION.RTL
        table.autofit = False
        for i, (width, lines) in enumerate(((70, page.personal), (106, page.main))):
            cell = table.cell(0, i)
            table.columns[i].width = cell.width = Mm(width)
            if i == 0:
                shade = OxmlElement("w:shd")
                shade.set(qn("w:fill"), "EDF1F4")
                cell._tc.get_or_add_tcPr().append(shade)
            for j, line in enumerate(lines):
                fill(cell.add_paragraph() if j else cell.paragraphs[0], line)
    else:
        for line in page.personal:
            fill(document.add_paragraph(), line, center)
        for line in page.main:
            fill(document.add_paragraph(), line)

    # Strip ZIP wall-clock timestamps without changing any Word part.
    original, result = BytesIO(), BytesIO()
    document.save(original)
    with ZipFile(original) as source, ZipFile(result, "w") as target:
        for name in sorted(source.namelist()):
            entry = ZipInfo(name, (2025, 1, 1, 0, 0, 0))
            target.writestr(entry, source.read(name), compress_type=ZIP_DEFLATED)
    return result.getvalue()


def tool(argv: list[str], payload: bytes = b"") -> bytes:
    return subprocess.run(argv, input=payload, capture_output=True, check=True, timeout=30).stdout


def scan(pdf: bytes, severity: int, rng: random.Random) -> bytes:
    from PIL import Image, ImageChops, ImageFilter

    dpi = rng.choice((165, 180, 200))
    raw = tool(["pdftoppm", "-singlefile", "-gray", "-r", str(dpi), "-"], pdf)
    with Image.open(BytesIO(raw)) as source:
        image = source.convert("L")
    if severity:
        angle = rng.choice((-1, 1)) * rng.uniform(0.35, 0.85 if severity == 1 else 1.6)
        image = image.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
        image = image.filter(ImageFilter.GaussianBlur(0.35 if severity == 1 else 0.6))
    if severity == 2:
        # A slightly gray paper background and reproducible, low-amplitude grain.
        image = image.point([12 + round(value * 0.92) for value in range(256)])
        noise = NormalDist(mu=128, sigma=3.5)
        lookup = bytes(round(noise.inv_cdf((x + 0.5) / 256)) for x in range(256))
        samples = rng.randbytes(image.width * image.height).translate(lookup)
        image = ImageChops.add(image, Image.frombytes("L", image.size, samples), offset=-128)
    output = BytesIO()
    image.save(output, format="JPEG", quality=(90, 85, 82)[severity], dpi=(dpi, dpi))
    return output.getvalue()


def validate(rows: list[dict]) -> None:
    counts = Counter(row["identity"] for row in rows)
    if (
        Counter(row["kind"] for row in rows) != {"pdf": 100, "docx": 100, "scan": 100}
        or Counter(counts.values()) != {1: 180, 2: 60}
        or len({row["sha256"] for row in rows}) != 300
        or len({row["mobile"] for row in rows}) != 240
        or len({row["email"] for row in rows}) != 240
    ):
        raise ValueError
    pairs = Counter()
    first = {}
    for row in rows:
        prior = first.setdefault(row["identity"], row)
        if prior is row:
            continue
        if any(prior[k] != row[k] for k in ("mobile", "email", "work")):
            raise ValueError
        pairs[frozenset((row["kind"], prior["kind"]))] += 1
    if pairs != {frozenset(KINDS) - {kind}: 20 for kind in KINDS}:
        raise ValueError


def generate(split: str, destination: Path) -> None:
    check_job(OUTPUT)
    if destination.resolve().parent != OUTPUT.parent or not destination.name.startswith(".corpus-"):
        raise RuntimeError
    from weasyprint.text.fonts import FontConfiguration

    for family in (*FONTS, LATIN_FONT):
        if family not in tool(["fc-match", "-f", "%{family}", family]).decode().split(","):
            raise RuntimeError
    fonts = FontConfiguration()
    people = population(split)
    if Counter(Counter(person.name for person in people).values()) != {1: 192, 2: 24}:
        raise ValueError
    treatments = [0] * 40 + [1] * 35 + [2] * 25
    stream(split, "scanners").shuffle(treatments)
    rows = []
    for position, (i, edition, kind) in enumerate(assignments(split), 1):
        person = people[i]
        page = compose(split, person, edition)
        key = f"cv-{position:03}"
        filename = key + (".jpg" if kind == "scan" else "." + kind)
        if kind == "docx":
            data = word_page(page)
        else:
            data = pdf_page(page, fonts)
            if kind == "scan":
                data = scan(data, treatments.pop(), stream(split, key + "/grain"))
            elif not tool(["pdftotext", "-", "-"], data).strip():
                raise ValueError
        if not 0 < len(data) < 10 * 1024 * 1024:
            raise ValueError
        (destination / filename).write_bytes(data)
        rows.append({
            "id": key, "filename": filename, "kind": kind, "identity": person.identity,
            "name": page.name, "mobile": person.mobile, "email": person.email,
            "work": [{"role": person.career.role, "company": person.company,
                      "start": person.start, "end": AS_OF}],
            "sha256": sha256(data).hexdigest(),
        })
    validate(rows)
    index = {"version": 1, "split": split, "seed": SEEDS[split], "cases": rows}
    (destination / "index.json").write_text(json.dumps(index, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=SEEDS)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    check_job(args.directory)
    OUTPUT.parent.mkdir(mode=0o700, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".corpus-", dir=OUTPUT.parent))
    try:
        generate(args.split, staging)
        staging.replace(OUTPUT)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    print(f"{args.split} corpus ready, 300 documents, 240 identities, 60 duplicate pairs")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"Corpus preparation failed ({type(exc).__name__}). No case data logged.")
