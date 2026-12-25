import argparse
import base64
import datetime
import html
import io
import json
import math
import os
import random
import re
import subprocess
import xml.etree.ElementTree as ET

import arabic_reshaper
import imageio_ffmpeg
import jdatetime
import requests
from bidi.algorithm import get_display
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, features

HAS_RAQM = features.check("raqm")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONTS_DIR = os.path.join(BASE_DIR, "fonts")
SEEN_FILE = os.path.join(BASE_DIR, "fulloption_seen.json")

TEHRAN_TZ = datetime.timezone(datetime.timedelta(hours=3, minutes=30))

WEEKDAYS_FA = {
    0: "دوشنبه",
    1: "سه‌شنبه",
    2: "چهارشنبه",
    3: "پنج‌شنبه",
    4: "جمعه",
    5: "شنبه",
    6: "یکشنبه",
}

MONTHS_FA = {
    1: "فروردین",
    2: "اردیبهشت",
    3: "خرداد",
    4: "تیر",
    5: "مرداد",
    6: "شهریور",
    7: "مهر",
    8: "آبان",
    9: "آذر",
    10: "دی",
    11: "بهمن",
    12: "اسفند",
}

# Palette: Obsidian + Electric Gold + Cyan Tech Accent
BG_DARK = (11, 15, 25)
BG_CARD = (18, 25, 40)
ACCENT_GOLD = (245, 178, 36)
ACCENT_CYAN = (34, 211, 238)
ACCENT_AUTO = (249, 115, 22)
ACCENT_AI = (168, 85, 247)
TEXT_WHITE = (248, 250, 252)
TEXT_MUTED = (165, 177, 198)
BORDER_SUBTLE = (42, 54, 80)

TECH_AUTO_FEEDS = [
    # International English feeds (auto-translated to Persian)
    ("تکنولوژی و موبایل", "The Verge", "https://www.theverge.com/rss/index.xml", "en"),
    ("موبایل", "9to5Mac", "https://9to5mac.com/feed/", "en"),
    ("موبایل", "9to5Google", "https://9to5google.com/feed/", "en"),
    ("موبایل", "MacRumors", "https://feeds.macrumors.com/MacRumors-All", "en"),
    ("موبایل", "GSMArena", "https://www.gsmarena.com/rss-news-reviews.php3", "en"),
    ("هوش مصنوعی", "TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/", "en"),
    ("هوش مصنوعی", "The Decoder", "https://the-decoder.com/feed/", "en"),
    ("هوش مصنوعی", "VentureBeat AI", "https://venturebeat.com/category/ai/feed/", "en"),
    ("هوش مصنوعی", "MIT Tech Review", "https://www.technologyreview.com/topic/artificial-intelligence/feed/", "en"),
    ("هوش مصنوعی", "Wired AI", "https://www.wired.com/feed/tag/ai/latest/rss", "en"),
    ("هوش مصنوعی", "Hugging Face", "https://huggingface.co/blog/feed.xml", "en"),
    ("تکنولوژی و موبایل", "Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab", "en"),
    ("تکنولوژی و موبایل", "Engadget", "https://www.engadget.com/rss.xml", "en"),
    # Persian feeds
    ("هوش مصنوعی", "دیجیاتو", "https://digiato.com/topic/tech/artificial-intelligence/feed", "fa"),
    ("تکنولوژی و موبایل", "زومیت", "https://www.zoomit.ir/feed/", "fa"),
    ("تکنولوژی و موبایل", "دیجیاتو", "https://digiato.com/feed", "fa"),
    ("گجت و موبایل", "گجت‌نیوز", "https://gadgetnews.net/feed/", "fa"),
    ("تکنولوژی و موبایل", "سخت‌افزارمگ", "https://sakhtafzarmag.com/feed/", "fa"),
]


def fa(text: str) -> str:
    if not text:
        return ""
    if HAS_RAQM:
        # Ensure RTL paragraph direction even when a line starts with an English brand (e.g. TSMC, CNBC)
        return "\u200f" + text if not text.startswith("\u200f") else text
    return get_display(arabic_reshaper.reshape(text))


def polish_fa_text(text: str) -> str:
    """Clean up machine-translation spacing, typos, bracketed tags, and punctuation."""
    if not text:
        return ""
    # Strip leftover RSS/editorial tags like [Images], [تصاویر], [تماشا کنید]
    text = re.sub(r"\[(images?|watch|video|update|photos?|تصاویر|ویدیو|تماشا کنید|آپدیت|به‌روزرسانی)\]", "", text, flags=re.IGNORECASE)
    # Fix common literal AI/brand translation mistakes
    text = text.replace("اپن‌آی‌ال", "اپن‌آی‌ای").replace("اپن آی ال", "اپن‌آی‌ای")
    text = text.replace("عوامل هوش مصنوعی", "ایجنت‌های هوش مصنوعی")
    text = text.replace("تالارهای گفتمان پشتیبانی مشتری", "انجمن‌های پشتیبانی")
    text = re.sub(r"\bمی\s+", "می‌", text)
    text = re.sub(r"\bنمی\s+", "نمی‌", text)
    text = re.sub(r"\s+ها\b", "‌ها", text)
    text = re.sub(r"\s+های\b", "‌های", text)
    text = re.sub(r"\s+([،.؛:؟!])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def smart_trim_summary(text: str, max_chars: int = 185) -> str:
    """Trim summary at a complete sentence boundary so it never cuts off mid-sentence."""
    text = polish_fa_text(text)
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    for sep in [".", "۔", "؛", "،"]:
        idx = cut.rfind(sep)
        if idx >= 70:
            return cut[: idx + (1 if sep in ".۔" else 0)].strip() + ("." if sep not in ".۔" else "")
    last_space = cut.rfind(" ")
    return (cut[:last_space] if last_space > 60 else cut).strip() + "..."


def to_fa_nums(val) -> str:
    return str(val).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def get_tehran_now():
    utc_now = datetime.datetime.now(datetime.timezone.utc)
    tehran_dt = utc_now.astimezone(TEHRAN_TZ)
    j_now = jdatetime.datetime.fromgregorian(datetime=tehran_dt.replace(tzinfo=None))
    date_str = f"{WEEKDAYS_FA[tehran_dt.weekday()]} {to_fa_nums(j_now.day)} {MONTHS_FA[j_now.month]} {to_fa_nums(j_now.year)}"
    time_str = to_fa_nums(tehran_dt.strftime("%H:%M"))
    return tehran_dt, date_str, time_str


def load_font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = os.path.join(FONTS_DIR, name)
    if os.path.exists(path):
        return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def wrap_fa_lines(text: str, font: ImageFont.FreeTypeFont, max_width: int, draw: ImageDraw.ImageDraw, max_lines: int = 4):
    words = text.split()
    lines = []
    current = ""
    for w in words:
        candidate = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), fa(candidate), font=font)
        if bbox[2] - bbox[0] <= max_width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = w
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    return lines


def draw_tech_grid(canvas: Image.Image, step: int = 60, color=(24, 32, 52)):
    draw = ImageDraw.Draw(canvas)
    w, h = canvas.size
    for x in range(0, w, step):
        draw.line([(x, 0), (x, h)], fill=color, width=1)
    for y in range(0, h, step):
        draw.line([(0, y), (w, y)], fill=color, width=1)


def add_glow_circle(canvas: Image.Image, center: tuple, radius: int, color: tuple, alpha: int = 45):
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    cx, cy = center
    od.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=(*color, alpha))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=radius // 2))
    base = canvas.convert("RGBA")
    combined = Image.alpha_composite(base, overlay)
    return combined.convert("RGB")


def category_color(cat: str):
    if "خودرو" in cat:
        return ACCENT_AUTO
    if "هوش" in cat:
        return ACCENT_AI
    if "موبایل" in cat or "گجت" in cat:
        return ACCENT_CYAN
    return ACCENT_GOLD


def _kw_match(t: str, kw: str) -> bool:
    if kw.isascii() and len(kw) <= 4:
        return bool(re.search(rf"\b{re.escape(kw)}\b", t))
    return kw in t


def classify_category(default_cat: str, title: str) -> str:
    t = title.lower()
    auto_kw = [
        "خودرو", "ماشین", "پژو", "تارا", "دنا", "ایران‌خودرو", "سایپا", "تویوتا", "بنز", "مرسدس",
        "بی‌ام‌و", "هیوندای", "کیا", "لامبورگینی", "پورشه", "فراری", "فولکس", "شاسی‌بلند", "الکتریکی", "تسلا",
        "نیسان", "پیکاپ", "فونیکس", "تیگو", "چانگان", "دیگنیتی", "فیدلیتی", "لاماری",
        "car", "ev", "tesla", "mercedes", "porsche", "ferrari", "bmw", "toyota", "lamborghini", "ford", "rivian", "lucid", "byd",
    ]
    ai_kw = [
        "هوش مصنوعی", "چت‌جی‌پی‌تی", "chatgpt", "openai", "جمنای", "gemini", "کلود", "claude", "مدل زبانی", "ایجنت", "ربات", "ai",
        "anthropic", "llm", "robot", "humanoid", "deepmind", "perplexity",
    ]
    mobile_kw = [
        "آیفون", "سامسونگ", "گلکسی", "پیکسل", "گوشی", "موبایل", "اندروید", "ios", "اپل", "هواوی", "آنر", "پهپاد", "لپ‌تاپ", "انویدیا",
        "iphone", "ipad", "macbook", "apple", "samsung", "galaxy", "pixel", "android", "xiaomi", "nvidia", "drone",
    ]
    if any(_kw_match(t, k) for k in auto_kw):
        return "خودرو"
    if any(_kw_match(t, k) for k in ai_kw):
        return "هوش مصنوعی"
    if any(_kw_match(t, k) for k in mobile_kw):
        return "موبایل"
    return default_cat


BLOCK_KEYWORDS = [
    "کمبود گاز", "وزیر کشور", "دادگاه", "پرونده‌ها", "تصفیه آب", "فرونشست",
    "وردپرس", "طراحی سایت", "وایس سیتی", "gta", "لیست قیمت لپ‌تاپ", "فروش فوری",
    "بانک مرکزی استرالیا", "تشکیل کارگروه", "best deals", "discount", "save $",
    "شرایط فروش", "پیش فروش", "ثبت نام خودرو",
    "physics", "quantum", "black hole", "asteroid",
    "فیزیک", "سیاهچاله", "کهکشان", "کنگره", "congress", "senate",
    "ترامپ", "trump", "بایدن", "biden", "انتخابات", "election",
    "سیاسی", "جنگ", "تحریم", "ارتباطات سلامت", "دانشگاه علامه",
    "timberlake", "documentary", "apple tv", "netflix", "movie", "series", "film",
    "area 51", "ufo", "alien", "border control", "judge", "lawsuit", "court",
    "مستند", "فیلم", "سریال", "منطقه ۵۱", "قاضی", "دادگاه", "حمله سایبری",
    # Strict permanent automotive exclusion per GROWTH_PLAN.md
    "خودرو", "ماشین", "تسلا", "ب‌ام‌و", "بی‌ام‌و", "بنز", "مرسدس", "تویوتا",
    "پورشه", "فراری", "لامبورگینی", "فولکس", "هیوندای", "کیا", "فورد", "نیسان",
    "پژو", "ایران‌خودرو", "سایپا", "شاسی‌بلند", "موتورسیکلت", "سایبرتراک",
    "tesla", "bmw", "mercedes", "porsche", "ferrari", "lamborghini", "toyota",
    "ford", "rivian", "lucid", "byd", "cybertruck", "electric vehicle", "suv",
    "sedan", "volkswagen", "hyundai", "kia", "nissan", "motor1", "electrek",
]

BOOST_KEYWORDS = [
    "ترفند", "آموزش", "مقایسه", "قابلیت", "چگونه", "چطور", "بهترین", "ابزار", "ویژگی",
    "پرامپت", "رایگان", "اپن‌سورس", "ایجنت", "هوش مصنوعی", "چت‌جی‌پی‌تی", "chatgpt",
    "gemini", "claude", "deepseek", "perplexity", "openai", "anthropic", "llm", "ai",
    "tips", "tricks", "how to", "comparison", "hidden", "features", "guide", "vs", "prompt",
    "free", "open source", "agent", "workflow",
    "گلکسی", "آیفون", "اپل", "سامسونگ", "انویدیا", "apple", "iphone", "nvidia", "samsung", "galaxy",
]


def translate_story_to_fa(title_en: str, summary_en: str) -> tuple:
    """Translate & rewrite English headline + summary together into natural journalistic Persian."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            prompt = (
                "تو سردبیر یک رسانه مدرن تکنولوژی، موبایل، خودرو و هوش مصنوعی در ایران هستی (مثل زومیت و دیجیاتو).\n"
                "تیتر و خلاصه انگلیسی زیر را به فارسی کاملاً روان، طبیعی، جذاب و ژورنالیستی ترجمه و بازنویسی کن (ترجمه ماشینی و تحت‌اللفظی ممنوع!).\n"
                "قوانین:\n"
                "1. تیتر فارسی کوتاه، قلاب‌دار و کوبنده باشد (حداکثر ۱۲ کلمه).\n"
                "2. خلاصه فارسی دقیقاً ۱ تا ۲ جمله کامل، روان و خوش‌خوان باشد (حداکثر ۱۸۰ کاراکتر).\n"
                "3. نام برندهای معروف انگلیسی (مثل Apple, iPhone, Samsung, TSMC, OpenAI, Tesla) را حفظ کن یا استاندارد بنویس.\n"
                "4. فقط یک JSON معتبر با کلیدهای \"title\" و \"summary\" برگردان.\n\n"
                f"Title: {title_en[:240]}\nSummary: {summary_en[:360]}"
            )
            gr = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4},
                },
                timeout=20,
            )
            if gr.status_code == 200:
                raw_txt = gr.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                parsed = json.loads(raw_txt)
                fa_t = polish_fa_text(parsed.get("title", ""))
                fa_s = polish_fa_text(parsed.get("summary", ""))
                if fa_t:
                    return fa_t, (fa_s or fa_t)
            else:
                print(f"Gemini translate warning: HTTP {gr.status_code} {gr.text[:120]}")
        except Exception as exc:
            print(f"Gemini translate error: {exc}")

    return translate_en_to_fa(title_en, is_title=True), translate_en_to_fa(summary_en[:260], is_title=False)


def translate_en_to_fa(text: str, is_title: bool = False) -> str:
    if not text:
        return ""
    text = text.strip()[:450]
    # 0. Optional Gemini API key for natural journalistic Persian translation
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            if is_title:
                prompt = (
                    "تو سردبیر پیج اینستاگرام تکنولوژی و خودرو @fulloption.tech هستی. "
                    "این تیتر انگلیسی را به یک تیتر فارسی کوتاه (حداکثر ۹ کلمه)، کنجکاوکننده و متوقف‌کننده اسکرول "
                    "(با لحن امروزی و جذاب اینستاگرامی، نه ترجمه خشک خبری) بازنویسی کن. "
                    "نام برندها و مدل‌های معروف (مثل Apple، Tesla، TSMC، Galaxy) را دقیق بنویس و فقط متن تیتر نهایی را برگردان:\n\n"
                    f"{text}"
                )
            else:
                prompt = (
                    "تو سردبیر پیج اینستاگرام تکنولوژی و خودرو @fulloption.tech هستی. "
                    "این متن انگلیسی را به فارسی روان، صمیمی و امروزی (مناسب کپشن و اسلاید اینستاگرام، نه ترجمه تحت‌اللفظی و کتابی) "
                    "در ۲ تا ۳ جمله کوتاه و جذاب خلاصه و بازنویسی کن. فقط متن فارسی نهایی را برگردان:\n\n"
                    f"{text}"
                )
            gr = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.3},
                },
                timeout=12,
            )
            if gr.status_code == 200:
                cand = gr.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                if cand:
                    return polish_fa_text(cand)
            else:
                print(f"Gemini translation HTTP {gr.status_code}: {gr.text[:200]}")
        except Exception as exc:
            print(f"Gemini translation error: {exc}")
    # 1. Try Google Translate GTX endpoint (fast on GitHub Actions)
    try:
        r = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "en", "tl": "fa", "dt": "t", "q": text},
            timeout=6,
        )
        if r.status_code == 200:
            data = r.json()
            out = "".join(seg[0] for seg in data[0] if seg and seg[0])
            if out:
                return polish_fa_text(out)
    except Exception:
        pass
    # 2. Fallback: MyMemory API (works reliably across networks)
    try:
        r = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": text, "langpair": "en|fa"},
            timeout=8,
        )
        if r.status_code == 200:
            out = r.json().get("responseData", {}).get("translatedText", "")
            if out and "MYMEMORY WARNING" not in out.upper():
                return polish_fa_text(out)
    except Exception:
        pass
    return ""


def is_strong_story(title: str) -> bool:
    t = title.lower()
    if any(b in t for b in BLOCK_KEYWORDS):
        return False
    # Require pure match to Auto, Flagship Mobile, or AI (no generic entertainment/misc news)
    core_check = classify_category("OTHER", title)
    return core_check in ("خودرو", "موبایل", "هوش مصنوعی")


def story_score(title: str) -> int:
    t = title.lower()
    tips_kw = ["ترفند", "آموزش", "مقایسه", "قابلیت", "چگونه", "چطور", "بهترین", "ابزار", "ویژگی", "tips", "tricks", "how to", "comparison", "hidden", "features", "guide", "vs"]
    sc = sum(5 for k in tips_kw if k in t)
    sc += sum(2 for k in BOOST_KEYWORDS if k in t and k not in tips_kw)
    return sc


def fetch_og_image(article_url: str) -> str:
    if not article_url:
        return ""
    try:
        r = requests.get(article_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code == 200:
            m = re.search(r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\'](https?://[^"\']+)["\']', r.text, re.IGNORECASE)
            if not m:
                m = re.search(r'<meta[^>]+content=["\'](https?://[^"\']+)["\'][^>]+property=["\']og:image["\']', r.text, re.IGNORECASE)
            if m:
                return m.group(1)
    except Exception:
        pass
    return ""


def extract_image_url(item: ET.Element, raw_desc: str) -> str:
    # 1. enclosure
    enc = item.find("enclosure")
    if enc is not None and enc.attrib.get("url"):
        url = enc.attrib["url"]
        if any(ext in url.lower() for ext in [".jpg", ".jpeg", ".png", ".webp"]):
            return url
    # 2. media:content or media:thumbnail
    for elem in item.iter():
        tag = elem.tag.lower()
        if tag.endswith("content") or tag.endswith("thumbnail"):
            u = elem.attrib.get("url", "")
            if u.startswith("http"):
                return u
    # 3. <img src="..."> inside description/content
    m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', raw_desc or "", re.IGNORECASE)
    if m:
        return m.group(1)
    return ""


def generate_nano_banana_hero(story: dict, timeout_sec: int = 45):
    """Generate a custom editorial hero image using Nano Banana 3 with automatic fallback to Nano Banana 2.1."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None


def generate_omni_video_clip(story: dict, out_mp4: str, timeout_sec: int = 90) -> str | None:
    """Generate a 9:16 AI video clip via Gemini Omni 1.2 Flash with a hard timeout and ffmpeg fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create an ultra-clean 8-second vertical 9:16 cinematic motion-graphic video for an AI & tech news Reel about: "
        f"{title_hint}. Dark obsidian studio aesthetic with glowing cyan and warm gold accents, smooth camera motion, "
        f"subtle ambient electronic sound, zero text, zero letters, zero watermarks."
    )
    import concurrent.futures
    from google import genai

    def _call():
        client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
        interaction = client.interactions.create(model="gemini-omni-1.2-flash", input=prompt)
        out_vid = getattr(interaction, "output_video", None)
        if out_vid and getattr(out_vid, "data", None):
            with open(out_mp4, "wb") as f:
                f.write(base64.b64decode(out_vid.data))
            return out_mp4
        return None

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            res = pool.submit(_call).result(timeout=timeout_sec)
            if res and os.path.exists(out_mp4):
                print("Generated Reel video with gemini-omni-1.2-flash")
                return out_mp4
    except Exception as exc:
        print(f"Omni 1.2 Flash video skipped (fallback to ffmpeg Reel): {exc}")
    return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create a dramatic, photorealistic 16:9 editorial technology photograph representing this {cat} news story: "
        f"{title_hint}. Sleek dark obsidian studio lighting, subtle cyan, indigo, and warm gold rim highlights, "
        f"shallow depth of field, Wired and Apple Keynote magazine aesthetic. "
        f"Zero text, zero letters, zero watermarks, zero logos."
    )
    import concurrent.futures
    from google import genai

    for model_name in ("gemini-nano-banana-3", "gemini-nano-banana-2.1"):
        def _call(m=model_name):
            client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
            interaction = client.interactions.create(model=m, input=prompt)
            out_img = getattr(interaction, "output_image", None)
            if out_img and getattr(out_img, "data", None):
                raw = base64.b64decode(out_img.data)
                return Image.open(io.BytesIO(raw)).convert("RGB")
            return None


def generate_omni_video_clip(story: dict, out_mp4: str, timeout_sec: int = 90) -> str | None:
    """Generate a 9:16 AI video clip via Gemini Omni 1.2 Flash with a hard timeout and ffmpeg fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create an ultra-clean 8-second vertical 9:16 cinematic motion-graphic video for an AI & tech news Reel about: "
        f"{title_hint}. Dark obsidian studio aesthetic with glowing cyan and warm gold accents, smooth camera motion, "
        f"subtle ambient electronic sound, zero text, zero letters, zero watermarks."
    )
    import concurrent.futures
    from google import genai

    def _call():
        client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
        interaction = client.interactions.create(model="gemini-omni-1.2-flash", input=prompt)
        out_vid = getattr(interaction, "output_video", None)
        if out_vid and getattr(out_vid, "data", None):
            with open(out_mp4, "wb") as f:
                f.write(base64.b64decode(out_vid.data))
            return out_mp4
        return None

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            res = pool.submit(_call).result(timeout=timeout_sec)
            if res and os.path.exists(out_mp4):
                print("Generated Reel video with gemini-omni-1.2-flash")
                return out_mp4
    except Exception as exc:
        print(f"Omni 1.2 Flash video skipped (fallback to ffmpeg Reel): {exc}")
    return None

        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                img = pool.submit(_call).result(timeout=timeout_sec)
                if img is not None:
                    print(f"Nano Banana hero generated with {model_name}")
                    return img
        except Exception as exc:
            print(f"Nano Banana ({model_name}) skipped: {exc}")
    return None


def generate_omni_video_clip(story: dict, out_mp4: str, timeout_sec: int = 90) -> str | None:
    """Generate a 9:16 AI video clip via Gemini Omni 1.2 Flash with a hard timeout and ffmpeg fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create an ultra-clean 8-second vertical 9:16 cinematic motion-graphic video for an AI & tech news Reel about: "
        f"{title_hint}. Dark obsidian studio aesthetic with glowing cyan and warm gold accents, smooth camera motion, "
        f"subtle ambient electronic sound, zero text, zero letters, zero watermarks."
    )
    import concurrent.futures
    from google import genai

    def _call():
        client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
        interaction = client.interactions.create(model="gemini-omni-1.2-flash", input=prompt)
        out_vid = getattr(interaction, "output_video", None)
        if out_vid and getattr(out_vid, "data", None):
            with open(out_mp4, "wb") as f:
                f.write(base64.b64decode(out_vid.data))
            return out_mp4
        return None

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            res = pool.submit(_call).result(timeout=timeout_sec)
            if res and os.path.exists(out_mp4):
                print("Generated Reel video with gemini-omni-1.2-flash")
                return out_mp4
    except Exception as exc:
        print(f"Omni 1.2 Flash video skipped (fallback to ffmpeg Reel): {exc}")
    return None


def fetch_image(url: str):
    if not url:
        return None


def generate_omni_video_clip(story: dict, out_mp4: str, timeout_sec: int = 90) -> str | None:
    """Generate a 9:16 AI video clip via Gemini Omni 1.2 Flash with a hard timeout and ffmpeg fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create an ultra-clean 8-second vertical 9:16 cinematic motion-graphic video for an AI & tech news Reel about: "
        f"{title_hint}. Dark obsidian studio aesthetic with glowing cyan and warm gold accents, smooth camera motion, "
        f"subtle ambient electronic sound, zero text, zero letters, zero watermarks."
    )
    import concurrent.futures
    from google import genai

    def _call():
        client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
        interaction = client.interactions.create(model="gemini-omni-1.2-flash", input=prompt)
        out_vid = getattr(interaction, "output_video", None)
        if out_vid and getattr(out_vid, "data", None):
            with open(out_mp4, "wb") as f:
                f.write(base64.b64decode(out_vid.data))
            return out_mp4
        return None

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            res = pool.submit(_call).result(timeout=timeout_sec)
            if res and os.path.exists(out_mp4):
                print("Generated Reel video with gemini-omni-1.2-flash")
                return out_mp4
    except Exception as exc:
        print(f"Omni 1.2 Flash video skipped (fallback to ffmpeg Reel): {exc}")
    return None
    try:
        r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code == 200 and len(r.content) > 4000:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            return img
    except Exception:
        pass
    return None


def generate_omni_video_clip(story: dict, out_mp4: str, timeout_sec: int = 90) -> str | None:
    """Generate a 9:16 AI video clip via Gemini Omni 1.2 Flash with a hard timeout and ffmpeg fallback."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        return None
    title_hint = story.get("title_en") or story.get("title", "")
    cat = story.get("category", "تکنولوژی")
    prompt = (
        f"Create an ultra-clean 8-second vertical 9:16 cinematic motion-graphic video for an AI & tech news Reel about: "
        f"{title_hint}. Dark obsidian studio aesthetic with glowing cyan and warm gold accents, smooth camera motion, "
        f"subtle ambient electronic sound, zero text, zero letters, zero watermarks."
    )
    import concurrent.futures
    from google import genai

    def _call():
        client = genai.Client(api_key=gemini_key, http_options={"timeout": timeout_sec * 1000})
        interaction = client.interactions.create(model="gemini-omni-1.2-flash", input=prompt)
        out_vid = getattr(interaction, "output_video", None)
        if out_vid and getattr(out_vid, "data", None):
            with open(out_mp4, "wb") as f:
                f.write(base64.b64decode(out_vid.data))
            return out_mp4
        return None

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            res = pool.submit(_call).result(timeout=timeout_sec)
            if res and os.path.exists(out_mp4):
                print("Generated Reel video with gemini-omni-1.2-flash")
                return out_mp4
    except Exception as exc:
        print(f"Omni 1.2 Flash video skipped (fallback to ffmpeg Reel): {exc}")
    return None


def fetch_tech_auto_news(limit: int = 12):
    stories = []
    seen_titles = set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for default_cat, source_name, url, lang in TECH_AUTO_FEEDS:
        try:
            resp = requests.get(url, timeout=8, headers=headers)
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.content)
            # Support both RSS <item> and Atom <entry> (e.g., The Verge)
            items = root.findall(".//item")[:5]
            is_atom = False
            if not items:
                items = root.findall(".//{http://www.w3.org/2005/Atom}entry")[:5]
                is_atom = True

            for it in items:
                if is_atom:
                    ns = "{http://www.w3.org/2005/Atom}"
                    title = clean_html(it.findtext(f"{ns}title", ""))
                    link_el = it.find(f"{ns}link")
                    link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
                    raw_desc = it.findtext(f"{ns}summary", "") or it.findtext(f"{ns}content", "") or ""
                    summary = clean_html(raw_desc)
                    img_url = extract_image_url(it, html.unescape(raw_desc))
                else:
                    title = clean_html(it.findtext("title", ""))
                    link = (it.findtext("link", "") or "").strip()
                    raw_desc = it.findtext("description", "") or ""
                    encoded_desc = ""
                    for child in it:
                        if child.tag.lower().endswith("encoded") and child.text:
                            encoded_desc = child.text
                            break
                    clean_d = clean_html(raw_desc)
                    clean_e = clean_html(encoded_desc)
                    summary = clean_d if len(clean_d) >= 60 else (clean_e or clean_d)
                    img_url = extract_image_url(it, html.unescape(encoded_desc + " " + raw_desc))

                summary = re.sub(r"ادامه مطلب.*", "", summary).strip()
                summary = re.sub(r"The post .*? appeared first on .*", "", summary, flags=re.IGNORECASE).strip()
                if not title or len(title) < 12 or not is_strong_story(title):
                    continue
                norm = re.sub(r"\W+", "", title)
                if norm in seen_titles:
                    continue
                seen_titles.add(norm)
                cat = classify_category(default_cat, title)
                if cat == "خودرو":
                    continue
                if not img_url and link:
                    img_url = fetch_og_image(link)
                hero_check = fetch_image(img_url)
                if hero_check is None or hero_check.width < 800:
                    continue

                sc = story_score(title)
                title_en = title if lang == "en" else ""
                rich_context = clean_e if len(clean_e) > len(summary) else summary
                if lang == "en":
                    fa_title, fa_sum = translate_story_to_fa(title, rich_context[:900])
                    if not fa_title:
                        continue
                    title = fa_title
                    summary = fa_sum or fa_title

                stories.append({
                    "category": cat,
                    "source": source_name,
                    "lang": lang,
                    "title": polish_fa_text(title),
                    "title_en": title_en,
                    "summary": smart_trim_summary(summary, max_chars=420),
                    "link": link,
                    "img_url": img_url,
                    "score": sc,
                })
        except Exception as exc:
            print(f"Feed error ({source_name}): {exc}")

    # Sort by AI priority + international priority + relevance score, keeping balanced category mix
    stories.sort(
        key=lambda s: (
            1 if s.get("category") == "هوش مصنوعی" else 0,
            1 if s.get("lang") == "en" else 0,
            s.get("score", 0),
        ),
        reverse=True,
    )
    picked = []
    used_cats = set()
    for st in stories:
        if st["category"] not in used_cats:
            picked.append(st)
            used_cats.add(st["category"])
        if len(picked) >= limit:
            break
    for st in stories:
        if st not in picked:
            picked.append(st)
        if len(picked) >= limit:
            break
    return picked


def build_profile_logo(out_path: str):
    """Prepare 1080x1080 Instagram profile logo from approved Concept A (Kinetic Indigo)."""
    approved_logo = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
    if os.path.exists(approved_logo):
        img = Image.open(approved_logo).convert("RGB").resize((1080, 1080), Image.Resampling.LANCZOS)
        img.save(out_path, quality=95)
        return out_path

    W, H = 1080, 1080
    img = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img, step=54, color=(19, 27, 45))
    img = add_glow_circle(img, (320, 320), 340, ACCENT_CYAN, alpha=50)
    img = add_glow_circle(img, (760, 760), 340, ACCENT_GOLD, alpha=55)

    draw = ImageDraw.Draw(img)

    # Outer & inner circular badge rings (safe for Instagram circular crop)
    pad = 86
    draw.ellipse([pad, pad, W - pad, H - pad], outline=ACCENT_GOLD, width=10)
    pad2 = 112
    draw.ellipse([pad2, pad2, W - pad2, H - pad2], outline=ACCENT_CYAN, width=4)

    # Geometric power/speed chevron emblem at top
    cx, cy = W // 2, 310
    draw.polygon([(cx - 75, cy + 40), (cx, cy - 55), (cx + 75, cy + 40), (cx + 35, cy + 40), (cx, cy - 8), (cx - 35, cy + 40)], fill=ACCENT_GOLD)
    draw.polygon([(cx - 45, cy + 75), (cx, cy + 15), (cx + 45, cy + 75), (cx + 18, cy + 75), (cx, cy + 46), (cx - 18, cy + 75)], fill=ACCENT_CYAN)

    # Brand Name in Persian (Vazirmatn ExtraBold)
    font_brand = load_font("Vazirmatn-ExtraBold.ttf", 118)
    brand_txt = fa("فول‌آپشن")
    b_box = draw.textbbox((0, 0), brand_txt, font=font_brand)
    bw = b_box[2] - b_box[0]
    draw.text(((W - bw) // 2, 420), brand_txt, font=font_brand, fill=TEXT_WHITE)

    # Subtitle pill
    pill_w, pill_h = 540, 78
    px = (W - pill_w) // 2
    py = 625
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=39, fill=(24, 34, 56), outline=ACCENT_GOLD, width=3)

    font_handle = load_font("Vazirmatn-Bold.ttf", 36)
    handle_txt = "FULLOPTION.TECH"
    h_box = draw.textbbox((0, 0), handle_txt, font=font_handle)
    hw = h_box[2] - h_box[0]
    hh = h_box[3] - h_box[1]
    draw.text(((W - hw) // 2, py + (pill_h - hh) // 2 - 4), handle_txt, font=font_handle, fill=ACCENT_GOLD)

    # Tagline
    font_tag = load_font("Vazirmatn-Medium.ttf", 38)
    tag_txt = fa("موبایل  •  خودرو  •  تکنولوژی")
    t_box = draw.textbbox((0, 0), tag_txt, font=font_tag)
    tw = t_box[2] - t_box[0]
    draw.text(((W - tw) // 2, 748), tag_txt, font=font_tag, fill=TEXT_MUTED)

    img.save(out_path, quality=95)
    return out_path


def paste_hero_cover(canvas: Image.Image, hero_img: Image.Image, box: tuple, radius: int = 28):
    x1, y1, x2, y2 = box
    tw, th = x2 - x1, y2 - y1
    iw, ih = hero_img.size
    scale = max(tw / iw, th / ih)
    nw, nh = int(iw * scale), int(ih * scale)
    resized = hero_img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    cropped = resized.crop((left, top, left + tw, top + th))
    cropped = ImageEnhance.Contrast(cropped).enhance(1.12)
    cropped = ImageEnhance.Color(cropped).enhance(1.16)
    cropped = ImageEnhance.Sharpness(cropped).enhance(1.18)

    # Darken bottom of hero image for readability
    grad = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for row in range(th):
        alpha = int(175 * ((row / th) ** 1.6))
        gd.line([(0, row), (tw, row)], fill=(11, 15, 25, alpha))
    cropped_rgba = Image.alpha_composite(cropped.convert("RGBA"), grad)

    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw, th], radius=radius, fill=255)
    canvas.paste(cropped_rgba.convert("RGB"), (x1, y1), mask)


def paste_mini_logo(canvas: Image.Image, pos: tuple, size: int = 58):
    logo_path = os.path.join(BASE_DIR, "fulloption_logo.jpg")
    if not os.path.exists(logo_path):
        logo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
    if not os.path.exists(logo_path):
        return False
    logo = Image.open(logo_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size, size), fill=255)
    badge = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    badge.paste(logo, (0, 0), mask)
    ImageDraw.Draw(badge).ellipse((1, 1, size - 2, size - 2), outline=(*ACCENT_CYAN, 200), width=2)
    canvas.paste(badge, pos, badge)
    return True


def build_ig_post(story: dict, date_str: str, out_path: str):
    """Build 1080x1350 (4:5) Instagram feed post card."""
    W, H = 1080, 1350
    accent = category_color(story["category"])
    bg_path = os.path.join(BASE_DIR, "assets", "bg_luxury_editorial.jpg")
    if os.path.exists(bg_path):
        img = Image.open(bg_path).convert("RGB").resize((W, H), Image.Resampling.LANCZOS)
    else:
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
    img = add_glow_circle(img, (920, 160), 280, accent, alpha=40)
    img = add_glow_circle(img, (160, 1200), 260, ACCENT_CYAN, alpha=30)

    draw = ImageDraw.Draw(img)
    margin = 60

    # Top header: Brand mini-logo + handle on left, Category pill on right
    has_logo = paste_mini_logo(img, (margin, 44), size=58)
    font_brand_sm = load_font("Vazirmatn-Bold.ttf", 30)
    handle_x = margin + (74 if has_logo else 0)
    draw.text((handle_x, 54), "@FULLOPTION.TECH", font=font_brand_sm, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 30)
    cat_txt = fa(story["category"])
    c_box = draw.textbbox((0, 0), cat_txt, font=font_cat)
    cw = c_box[2] - c_box[0]
    pill_w = cw + 64
    pill_h = 58
    px = W - margin - pill_w
    py = 44
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=29, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((px + 32, py + 8), cat_txt, font=font_cat, fill=accent)

    # Hero image area (or sleek card)
    hero_box = (margin, 132, W - margin, 650)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img, hero_img, hero_box, radius=28)
        draw.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        draw.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)
        f_mid = load_font("Vazirmatn-ExtraBold.ttf", 64)
        mid_txt = fa("فول‌آپشن")
        mb = draw.textbbox((0, 0), mid_txt, font=f_mid)
        draw.text(((W - (mb[2] - mb[0])) // 2, 345), mid_txt, font=f_mid, fill=(45, 58, 86))

    # Accent bar above headline
    draw.rounded_rectangle([W - margin - 130, 686, W - margin, 696], radius=5, fill=accent)

    # Headline (Right-aligned Persian, bold 2-line punchy cover)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 56)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, draw, max_lines=2)
    y = 716
    for line in title_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_title)
        lw = lb[2] - lb[0]
        draw.text((W - margin - lw, y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 84

    # Summary (Right-aligned Persian, kept concise for clean grid readability)
    font_body = load_font("Vazirmatn-Regular.ttf", 34)
    summary_lines = wrap_fa_lines(story["summary"], font_body, W - 2 * margin, draw, max_lines=2)
    y += 18
    for line in summary_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_body)
        lw = lb[2] - lb[0]
        draw.text((W - margin - lw, y), shaped, font=font_body, fill=TEXT_MUTED)
        y += 56

    # Bottom Engagement & Brand Bar (2 clean non-overlapping rows or well-spaced)
    bar_y1, bar_y2 = 1175, 1295
    draw.rounded_rectangle([margin, bar_y1, W - margin, bar_y2], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)

    font_cta = load_font("Vazirmatn-Bold.ttf", 28)
    cta_txt = fa("نظرت چیه؟ تو کامنت بنویس  •  ذخیره کن گم نشه")
    cb = draw.textbbox((0, 0), cta_txt, font=font_cta)
    cw_cta = cb[2] - cb[0]
    draw.text(((W - cw_cta) // 2, bar_y1 + 18), cta_txt, font=font_cta, fill=ACCENT_GOLD)

    font_date = load_font("Vazirmatn-Regular.ttf", 24)
    d_txt = fa(f"منبع: {story['source']}  |  {date_str}")
    db = draw.textbbox((0, 0), d_txt, font=font_date)
    dw_date = db[2] - db[0]
    draw.text(((W - dw_date) // 2, bar_y1 + 66), d_txt, font=font_date, fill=TEXT_MUTED)

    img.save(out_path, quality=95)
    return out_path


def build_ig_story(story: dict, date_str: str, out_path: str):
    """Build 1080x1920 (9:16) Instagram Story with safe zones for UI & stickers."""
    W, H = 1080, 1920
    accent = category_color(story["category"])
    img = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img, step=54, color=(18, 26, 44))
    img = add_glow_circle(img, (540, 420), 360, accent, alpha=45)
    img = add_glow_circle(img, (540, 1520), 320, ACCENT_CYAN, alpha=35)

    draw = ImageDraw.Draw(img)
    margin = 64

    # Top safe zone starts around y=220
    has_logo = paste_mini_logo(img, (margin, 210), size=62)
    font_brand = load_font("Vazirmatn-ExtraBold.ttf", 44)
    b_txt = fa("فول‌آپشن")
    bb = draw.textbbox((0, 0), b_txt, font=font_brand)
    draw.text((W - margin - (bb[2] - bb[0]), 205), b_txt, font=font_brand, fill=TEXT_WHITE)

    font_sub = load_font("Vazirmatn-Bold.ttf", 28)
    handle_x = margin + (78 if has_logo else 0)
    draw.text((handle_x, 224), "@FULLOPTION.TECH", font=font_sub, fill=ACCENT_CYAN)

    # Category pill
    font_cat = load_font("Vazirmatn-Bold.ttf", 30)
    cat_txt = fa(f"خبر فوری {story['category']}")
    cb = draw.textbbox((0, 0), cat_txt, font=font_cat)
    pw = (cb[2] - cb[0]) + 64
    draw.rounded_rectangle([W - margin - pw, 295, W - margin, 355], radius=30, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((W - margin - pw + 32, 304), cat_txt, font=font_cat, fill=accent)

    # Hero image
    hero_box = (margin, 395, W - margin, 960)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img, hero_img, hero_box, radius=32)
        draw.rounded_rectangle(hero_box, radius=32, outline=BORDER_SUBTLE, width=2)
    else:
        draw.rounded_rectangle(hero_box, radius=32, fill=BG_CARD, outline=accent, width=2)

    # Headline
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 50)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, draw, max_lines=3)
    y = 1005
    for line in title_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_title)
        draw.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 82

    # Summary
    font_body = load_font("Vazirmatn-Regular.ttf", 34)
    sum_lines = wrap_fa_lines(smart_trim_summary(story["summary"], max_chars=210), font_body, W - 2 * margin, draw, max_lines=4)
    y += 20
    for line in sum_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_body)
        draw.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_body, fill=TEXT_MUTED)
        y += 56

    # Sticker Safe Zone box at bottom (above Instagram reply bar)
    # Clean breathing room at bottom for optional native Instagram stickers

    img.save(out_path, quality=95)
    return out_path


def pick_reel_audio(category: str) -> str:
    assets_dir = os.path.join(BASE_DIR, "assets")
    if "خودرو" in category:
        cands = ["auto_synthwave_neon.mp3", "the_complex.mp3", "reel_beat_auto_groove.mp3"]
    elif "هوش" in category:
        cands = ["ai_future_voxel.mp3", "edm_detection_mode.mp3", "auto_synthwave_neon.mp3", "reel_beat_tech_pulse.mp3"]
    else:
        cands = ["mobile_upbeat_tech.mp3", "electrodoodle.mp3", "edm_detection_mode.mp3", "auto_synthwave_neon.mp3"]
    available = [os.path.join(assets_dir, name) for name in cands if os.path.exists(os.path.join(assets_dir, name))]
    if available:
        return random.choice(available)
    fallback = os.path.join(assets_dir, "default_reel_beat.mp3")
    return fallback if os.path.exists(fallback) else ""


def trending_audio_hint(category: str) -> str:
    if "خودرو" in category:
        return "🎵 پیشنهاد موزیک ترند اینستاگرام: Phonk / Dark Synthwave / Supercar Bass (یا صدای اصلی را روی ۰٪ بگذارید و از موزیک ترند Reels استفاده کنید)"
    if "هوش" in category:
        return "🎵 پیشنهاد موزیک ترند اینستاگرام: Cyberpunk Ambient / Future Bass / Interstellar Synth (در Reels می‌توانید با موزیک ترند جایگزین کنید)"
    return "🎵 پیشنهاد موزیک ترند اینستاگرام: Lo-Fi Tech Beat / Upbeat Electronic / Minimal Synth (در Reels می‌توانید موزیک ترند اضافه کنید)"


VIRAL_HOOKS = {
    "خودرو": [
        "قبل از اینکه ماشین بخری اینو ببین!",
        "۳ کاری که بعد از خرید ماشین باید انجام بدی",
        "ضرر می‌کنی اگه اینو ندونی...",
        "اگه دنبال ماشین اقتصادی هستی، اینو ببین",
        "هیچکس راجب این موضوع بهت نمی‌گه...",
        "شرط می‌بندم اینو نمی‌دونستی...",
    ],
    "هوش مصنوعی": [
        "قبل از اینکه اشتراک AI بخری، اینو ببین!",
        "اگه می‌خوای سریع‌تر کار کنی، اینو امتحان کن",
        "ضرر می‌کنی اگه هنوز دستی این کارو انجام میدی!",
        "راحت‌ترین راه برای استفاده رایگان از AI",
        "اگه می‌خوای جواب دقیق بگیری، این اشتباه رو نکن",
        "۳ تنظیمی که بعد از نصب AI حتماً باید انجام بدی",
        "یه ترفند باحال که کارتو جلو می‌ندازه:",
        "تو چند ثانیه می‌خوام بهت بگم چطوری...",
    ],
    "موبایل": [
        "۳ تنظیمی که بعد از آپدیت گوشیت باید انجام بدی",
        "قبل از اینکه گوشی بخری اینو ببین!",
        "ترفندهایی که راجب گوشیت نمی‌دونی!",
        "ضرر می‌کنی اگه این قابلیت مخفی رو ندونی...",
        "راحت‌ترین راه برای حل این مشکل گوشی",
        "شرط می‌بندم این قابلیتو نمی‌دونستی...",
    ],
}


def pick_viral_hook(category: str) -> str:
    for key, hooks in VIRAL_HOOKS.items():
        if key in category or (key == "هوش مصنوعی" and "هوش" in category):
            return random.choice(hooks)
    return random.choice(["شرط می‌بندم نمی‌دونستی...", "باور نمی‌کنید اگه بگم...", "ضرر می‌کنی اگه اینو ندونی..."])


def _generate_elevenlabs_tts(text: str, out_mp3: str) -> tuple[float, list[tuple[float, float, str]]]:
    """Generate multilingual Persian+English TTS via ElevenLabs with word timestamps."""
    api_key = os.getenv("ELEVENLABS_API_KEY", "").strip()
    if not api_key:
        return 0.0, []
    try:
        import base64

        voice_id = os.getenv("ELEVENLABS_VOICE_ID", "pNInz6obpgDQGcFmaJgB").strip()
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps"
        r = requests.post(
            url,
            headers={"xi-api-key": api_key, "Content-Type": "application/json"},
            json={
                "text": text,
                "model_id": "eleven_multilingual_v2",
                "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
            },
            timeout=30,
        )
        if r.status_code != 200:
            print(f"ElevenLabs TTS error {r.status_code}: {r.text[:200]}")
            return 0.0, []
        data = r.json()
        audio_b64 = data.get("audio_base64", "")
        if not audio_b64:
            return 0.0, []
        with open(out_mp3, "wb") as f:
            f.write(base64.b64decode(audio_b64))

        align = data.get("alignment") or {}
        chars = align.get("characters") or []
        starts = align.get("character_start_times_seconds") or []
        ends = align.get("character_end_times_seconds") or []

        timings = []
        curr_word = []
        w_start = None
        w_end = 0.0
        for ch, st, en in zip(chars, starts, ends):
            if ch.isspace():
                if curr_word and w_start is not None:
                    timings.append((w_start, w_end, "".join(curr_word)))
                curr_word = []
                w_start = None
            else:
                if w_start is None:
                    w_start = st
                w_end = en
                curr_word.append(ch)
        if curr_word and w_start is not None:
            timings.append((w_start, w_end, "".join(curr_word)))

        total_dur = max(ends) if ends else (timings[-1][1] if timings else 0.0)
        return float(total_dur), timings
    except Exception as exc:
        print(f"ElevenLabs TTS failed: {exc}")
        return 0.0, []


def _generate_persian_tts(text: str, out_mp3: str) -> list[tuple[float, float, str]]:
    """Generate Persian TTS voiceover via edge-tts and return [(start_sec, end_sec, word), ...]."""
    try:
        import asyncio
        import edge_tts

        async def _run():
            comm = edge_tts.Communicate(text, voice="fa-IR-DilaraNeural", rate="+5%")
            timings = []
            with open(out_mp3, "wb") as f:
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        f.write(chunk["data"])
                    elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                        st = chunk["offset"] / 10_000_000.0
                        dur = chunk["duration"] / 10_000_000.0
                        w = (chunk.get("text") or "").strip()
                        if w:
                            timings.append((st, st + max(dur, 0.2), w))
            return timings

        return asyncio.run(_run())
    except Exception as exc:
        print(f"TTS skipped (fallback to music only): {exc}")
        return []


def build_ig_reel(story: dict, date_str: str, out_mp4: str, cover_out: str = ""):
    """Build an 8-second 1080x1920 (9:16) H.264 MP4 Reel with Ken Burns motion, waveform, and music."""
    W, H = 1080, 1920
    FPS = 24
    DURATION = 8
    TOTAL_FRAMES = FPS * DURATION
    accent = category_color(story["category"])
    margin = 64

    # Prepare full-bleed dark blurred backdrop + sharp hero card (never an empty black box!)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is None:
        fallback_name = "highlight_3_ai.jpg" if "هوش" in story["category"] else ("highlight_1_auto.jpg" if "خودرو" in story["category"] else "highlight_2_mobile.jpg")
        fb_path = os.path.join(BASE_DIR, "logos", fallback_name)
        if not os.path.exists(fb_path):
            fb_path = os.path.join(BASE_DIR, "fulloption_logo.jpg")
        if os.path.exists(fb_path):
            hero_img = Image.open(fb_path).convert("RGB")
    if hero_img is not None:
        iw, ih = hero_img.size
        bg_scale = max(W / iw, H / ih)
        bg_full = hero_img.resize((int(iw * bg_scale), int(ih * bg_scale)), Image.Resampling.LANCZOS)
        left = (bg_full.width - W) // 2
        top = (bg_full.height - H) // 2
        bg_full = bg_full.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(radius=38))
        bg_full = ImageEnhance.Brightness(bg_full).enhance(0.28)
    else:
        bg_full = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(bg_full, step=54, color=(18, 26, 44))

    # Pre-render static text/UI overlays for Scene 1 (Hook), Scene 2 (Summary), Scene 3 (Outro)
    font_brand = load_font("Vazirmatn-Bold.ttf", 30)
    font_cat = load_font("Vazirmatn-Bold.ttf", 30)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 52)
    font_body = load_font("Vazirmatn-Regular.ttf", 35)
    font_outro = load_font("Vazirmatn-ExtraBold.ttf", 58)
    font_cta = load_font("Vazirmatn-Bold.ttf", 34)

    # Logo for outro / header
    logo_path = os.path.join(BASE_DIR, "fulloption_logo.jpg")
    logo_lg = None
    if os.path.exists(logo_path):
        l_raw = Image.open(logo_path).convert("RGBA").resize((360, 360), Image.Resampling.LANCZOS)
        lm = Image.new("L", (360, 360), 0)
        ImageDraw.Draw(lm).ellipse((8, 8, 352, 352), fill=255)
        logo_lg = Image.new("RGBA", (360, 360), (0, 0, 0, 0))
        logo_lg.paste(l_raw, (0, 0), lm)
        ImageDraw.Draw(logo_lg).ellipse((8, 8, 352, 352), outline=(*ACCENT_CYAN, 220), width=5)

    def render_frame(fi: int) -> Image.Image:
        t = fi / TOTAL_FRAMES
        sec = fi / FPS
        frame = bg_full.copy()

        # Hero zoom: fast Zoom Punch in first 0.5s (1.22 -> 1.04), then smooth push-in (1.04 -> 1.14)
        if hero_img is not None and sec < 6.4:
            box_w, box_h = W - 2 * margin, 620
            if sec < 0.5:
                ease = 1.0 - (1.0 - sec / 0.5) ** 2
                zoom = 1.22 - 0.18 * ease
            else:
                zoom = 1.04 + 0.10 * min(1.0, (sec - 0.5) / 5.9)
            iw, ih = hero_img.size
            sc = max(box_w / iw, box_h / ih) * zoom
            rw, rh = int(iw * sc), int(ih * sc)
            rz = hero_img.resize((rw, rh), Image.Resampling.BILINEAR)
            cx, cy = (rw - box_w) // 2, (rh - box_h) // 2
            cropped = rz.crop((cx, cy, cx + box_w, cy + box_h))
            mask = Image.new("L", (box_w, box_h), 0)
            ImageDraw.Draw(mask).rounded_rectangle([0, 0, box_w, box_h], radius=32, fill=255)
            frame.paste(cropped, (margin, 330), mask)

        draw = ImageDraw.Draw(frame)

        # Header inside IG Safe Zone (top-left logo + handle, category pill clear of top-right IG Reel icon)
        has_logo = paste_mini_logo(frame, (margin, 210), size=56)
        draw.text((margin + (72 if has_logo else 0), 220), "@FULLOPTION.TECH", font=font_brand, fill=ACCENT_CYAN)

        cat_txt = fa(story["category"])
        cb = draw.textbbox((0, 0), cat_txt, font=font_cat)
        pw = (cb[2] - cb[0]) + 52
        cat_right = W - margin - 24
        draw.rounded_rectangle([cat_right - pw, 210, cat_right, 264], radius=27, fill=(24, 34, 56), outline=accent, width=3)
        draw.text((cat_right - pw + 26, 219), cat_txt, font=font_cat, fill=accent)

        if sec < 6.4:
            # Hero border
            draw.rounded_rectangle([margin, 330, W - margin, 950], radius=32, outline=accent, width=2)
            # Headline (staggered gentle slide-up on entry)
            entry_off = int(28 * max(0.0, 1.0 - sec / 0.35))
            y = 1000 + entry_off
            for ln in wrap_fa_lines(story["title"], font_title, W - 2 * margin - 20, draw, max_lines=3):
                sh = fa(ln)
                lb = draw.textbbox((0, 0), sh, font=font_title)
                draw.text((W - margin - 12 - (lb[2] - lb[0]), y), sh, font=font_title, fill=TEXT_WHITE)
                y += 78

            if sec >= 2.4:
                # Dynamic Slide-Up Summary reveal
                sum_off = int(34 * max(0.0, 1.0 - (sec - 2.4) / 0.35))
                y += 16 + sum_off
                for ln in wrap_fa_lines(smart_trim_summary(story["summary"], max_chars=230), font_body, W - 2 * margin - 20, draw, max_lines=4):
                    sh = fa(ln)
                    lb = draw.textbbox((0, 0), sh, font=font_body)
                    draw.text((W - margin - 12 - (lb[2] - lb[0]), y), sh, font=font_body, fill=TEXT_MUTED)
                    y += 52
        else:
            # Scene 3: Brand Outro
            if logo_lg is not None:
                frame.paste(logo_lg, ((W - 360) // 2, 500), logo_lg)
            t_brand = fa("فول‌آپشن | FULLOPTION.TECH")
            bb = draw.textbbox((0, 0), t_brand, font=font_outro)
            draw.text(((W - (bb[2] - bb[0])) // 2, 920), t_brand, font=font_outro, fill=TEXT_WHITE)
            t_cta = fa("ابزار بعدی را فردا همین‌جا می‌ذارم — فالو کن!")
            cb2 = draw.textbbox((0, 0), t_cta, font=font_cta)
            draw.text(((W - (cb2[2] - cb2[0])) // 2, 1020), t_cta, font=font_cta, fill=ACCENT_CYAN)

        # Animated neon equalizer bars at bottom safe zone (y=1560)
        num_bars = 18
        bar_w = 12
        gap = 18
        total_bw = num_bars * bar_w + (num_bars - 1) * gap
        bx0 = (W - total_bw) // 2
        for bi in range(num_bars):
            amp = 18 + int(42 * abs(math.sin(fi * 0.28 + bi * 0.65)))
            col = ACCENT_CYAN if bi % 2 == 0 else accent
            x1 = bx0 + bi * (bar_w + gap)
            draw.rounded_rectangle([x1, 1590 - amp, x1 + bar_w, 1590 + amp], radius=6, fill=col)

        # Top & bottom progress bars for higher Watch Time
        draw.rounded_rectangle([margin, 155, W - margin, 162], radius=4, fill=(35, 45, 70))
        draw.rounded_rectangle([margin, 1680, W - margin, 1688], radius=4, fill=(35, 45, 70))
        prog_w = int((W - 2 * margin) * t)
        if prog_w > 8:
            draw.rounded_rectangle([margin, 155, margin + prog_w, 162], radius=4, fill=ACCENT_GOLD)
            draw.rounded_rectangle([margin, 1680, margin + prog_w, 1688], radius=4, fill=ACCENT_CYAN)

        return frame

    # Save first frame (never black!) as crisp Reel cover
    hook_txt = pick_viral_hook(story["category"])
    font_hook = load_font("Vazirmatn-Bold.ttf", 30)
    font_sub = load_font("Vazirmatn-ExtraBold.ttf", 44)

    tts_mp3 = out_mp4 + ".tts.mp3"
    word_timings = []
    has_tts = False

    def _draw_active_subtitle(fr: Image.Image, sec: float):
        if not word_timings or sec >= 9.2:
            return
        active_idx = -1
        for wi, (ws, we, _) in enumerate(word_timings):
            if ws <= sec <= we + 0.15:
                active_idx = wi
                break
        if active_idx < 0:
            return
        win_start = max(0, active_idx - 2)
        win_end = min(len(word_timings), active_idx + 3)
        chunk_words = [word_timings[k][2] for k in range(win_start, win_end)]
        d = ImageDraw.Draw(fr)
        # Render RTL: rightmost word first
        widths = []
        for w in chunk_words:
            wb = d.textbbox((0, 0), fa(w), font=font_sub)
            widths.append((wb[2] - wb[0]) + 18)
        total_w = sum(widths) + 12 * (len(chunk_words) - 1)
        x = (W + total_w) // 2
        y = 1430
        for idx_in_win, w in enumerate(chunk_words):
            ww = widths[idx_in_win]
            x -= ww
            is_curr = (win_start + idx_in_win) == active_idx
            if is_curr:
                d.rounded_rectangle([x - 6, y - 6, x + ww - 12, y + 54], radius=12, fill=ACCENT_CYAN)
                d.text((x, y), fa(w), font=font_sub, fill=(10, 14, 24))
            else:
                d.text((x, y), fa(w), font=font_sub, fill=TEXT_WHITE)
            x -= 12

    def render_frame_with_hook(fi: int) -> Image.Image:
        fr = render_frame(fi)
        sec = fi / FPS
        if sec < 4.0:
            d = ImageDraw.Draw(fr)
            hb = d.textbbox((0, 0), fa(hook_txt), font=font_hook)
            hw = (hb[2] - hb[0]) + 44
            hx = W - margin - hw
            d.rounded_rectangle([hx, 340, W - margin, 384], radius=14, fill=ACCENT_GOLD)
            d.text((hx + 22, 345), fa(hook_txt), font=font_hook, fill=(10, 14, 24))
        _draw_active_subtitle(fr, sec)
        return fr

    first_frame = render_frame_with_hook(0)
    if cover_out:
        first_frame.save(cover_out, quality=95)

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    audio_path = pick_reel_audio(story["category"])
    cmd = [
        ffmpeg_exe, "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "pipe:0",
    ]
    if has_tts and audio_path:
        cmd += [
            "-i", tts_mp3,
            "-stream_loop", "-1", "-i", audio_path,
            "-filter_complex", "[1:a]volume=1.8[v];[2:a]volume=0.10[m];[v][m]amix=inputs=2:duration=first:normalize=0[aout]",
            "-map", "0:v", "-map", "[aout]", "-c:a", "aac", "-b:a", "128k", "-shortest",
        ]
    elif has_tts:
        cmd += ["-i", tts_mp3, "-c:a", "aac", "-b:a", "128k", "-shortest"]
    elif audio_path:
        cmd += ["-stream_loop", "-1", "-i", audio_path, "-c:a", "aac", "-b:a", "128k", "-shortest"]
    cmd += [
        "-vf", "eq=contrast=1.06:saturation=1.08,fade=t=in:st=0:d=0.45,fade=t=out:st=7.5:d=0.5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "22",
        "-movflags", "+faststart", out_mp4,
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        proc.stdin.write(first_frame.tobytes())
        for fi in range(1, TOTAL_FRAMES):
            proc.stdin.write(render_frame_with_hook(fi).tobytes())
        proc.stdin.close()
    except Exception:
        pass
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed with exit code {proc.returncode}")
    return out_mp4


CAROUSEL_TOPICS = [
    {
        "category": "هوش مصنوعی",
        "badge": "ترفند کاربردی",
        "title": "۳ قابلیت مخفی هوش مصنوعی که همین امروز کارتو جلو می‌ندازه!",
        "subtitle": "فقط چت کردن نیست؛ این ۳ ترفند رو همین الان امتحان کن",
        "points": [
            ("۱. خلاصه‌سازی فوری متن‌های طولانی", "کافیه لینک مقاله یا فایل PDF رو بدی و بگی: «فقط ۵ نکته کلیدیش رو بگو»؛ تو ۵ ثانیه کل مطلب دستته."),
            ("۲. تحلیل عکس، خطا و منوها با دوربین", "از ارور خودرو، برگه مشخصات یا متن انگلیسی عکس بگیر؛ خودش ترجمه و راه‌حل دقیق رو می‌گه."),
            ("۳. ساخت دستیار صوتی بدون تایپ", "با حالت Voice موبایل موقع رانندگی یا کار، سوالت رو بپرس و جواب فوری و خلاصه بشنو."),
        ],
        "question": "کدوم یکی از این ۳ قابلیت بیشتر به کارت میاد؟\n۱. خلاصه‌سازی  |  ۲. تحلیل عکس  |  ۳. دستیار صوتی\nفقط عددشو تو کامنت بنویس 👇",
        "tags": "#هوش_مصنوعی #ترفند_موبایل #ChatGPT #تکنولوژی #فول_آپشن",
    },
    {
        "category": "خودرو",
        "badge": "مقایسه داغ",
        "title": "خودروی برقی یا بنزینی؟ کدومش واقعاً به‌صرفه‌تره؟",
        "subtitle": "مقایسه سریع و بی‌طرفانه از هزینه نگهداری تا شتاب",
        "points": [
            ("۱. شتاب و لذت رانندگی", "موتور برقی از لحظه صفر حداکثر گشتاور رو می‌ده و بی‌صداست؛ اما صدای اگزوز و حس مکانیکی بنزینی هنوز طرفدار داره."),
            ("۲. هزینه سرویس و استهلاک", "خودروی برقی روغن موتور، شمع و تسمه تایم نداره و هزینه سرویسش تا ۶۰٪ کمتره."),
            ("۳. زیرساخت و مسافت سفر", "برای سفرهای بین‌شهری و سرعت سوخت‌گیری، بنزینی هنوز بی‌رقیبه؛ برای داخل شهر، برقی برنده‌ست."),
        ],
        "question": "شما تو جاده‌های ایران کدوم رو انتخاب می‌کنید؟\n۱. خودروی برقی  |  ۲. خودروی بنزینی\nفقط عددشو تو کامنت بنویس 👇",
        "tags": "#خودرو #ماشین_برقی #مقایسه_خودرو #اخبار_خودرو #فول_آپشن",
    },
    {
        "category": "موبایل",
        "badge": "ترفند مهم",
        "title": "۴ ترفند طلایی برای اینکه باتری گوشیت ۲ برابر عمر کنه!",
        "subtitle": "این تنظیمات ساده سلامت باتری آیفون و اندروید رو نجات می‌ده",
        "points": [
            ("۱. قانون طلایی ۲۰ تا ۸۰ درصد", "نگه داشتن شارژ بین ۲۰٪ تا ۸۰٪ فشار شیمیایی روی باتری لیتیومی رو نصف می‌کنه."),
            ("۲. خاموش کردن شارژ سریع شبانه", "وقتی شب تا صبح گوشی به شارژه، Optimize Battery Charging رو روشن بذار تا باتری داغ نشه."),
            ("۳. دشمن اصلی باتری: گرما!", "موقع شارژ شدن گوشی بازی سنگین نکن و اگر قاب ضخیم داری، تو شارژ سریع درش بیار."),
        ],
        "question": "شما معمولاً گوشی رو تا چند درصد شارژ می‌کنید؟\n۱. تا ۸۰٪  |  ۲. همیشه تا ۱۰۰٪\nتو کامنت بنویس 👇",
        "tags": "#موبایل #ترفند_آیفون #اندروید #باتری_گوشی #فول_آپشن",
    },
    {
        "category": "موبایل",
        "badge": "مقایسه هوشمند",
        "title": "پرچمدار پارسال بخرم یا میان‌رده امسال؟",
        "subtitle": "کدومش تو سال ۱۴۰۵ ارزش خرید بیشتری داره؟",
        "points": [
            ("۱. دوربین و کیفیت بدنه", "پرچمدار پارسال هنوز لنز، لرزشگیر و بدنه شیشه-فلز بهتری نسبت به بیشتر میان‌رده‌های جدید داره."),
            ("۲. آپدیت نرم‌افزار و باتری", "میان‌رده امسال با باتری صفرکیلومتر و آپدیت‌های طولانی‌تر (۴ تا ۶ سال) خیال راحت‌تری می‌ده."),
            ("۳. جمع‌بندی سریع برای خرید", "اگر عکاسی و حس لوکس اولویتته: پرچمدار پارسال؛ اگر شارژدهی و گارانتی برات مهمه: میان‌رده امسال."),
        ],
        "question": "شما با بودجه یکسان کدوم رو می‌خرید؟\n۱. پرچمدار پارسال  |  ۲. میان‌رده صفر امسال\nعددشو کامنت کن 👇",
        "tags": "#موبایل #خرید_گوشی #آیفون #سامسونگ #مقایسه_موبایل #فول_آپشن",
    },
    {
        "category": "خودرو",
        "badge": "تکنولوژی خودرو",
        "title": "۳ آپشن هوش مصنوعی که رانندگی ۲۰۲۵ و ۲۰۲۶ رو تغییر داد!",
        "subtitle": "این قابلیت‌ها دیگه فقط تو فیلم‌های علمی-تخیلی نیست",
        "points": [
            ("۱. دستیار صوتی داخل کابین", "با دستور طبیعی می‌تونی دما، مسیر، موزیک و حتی جستجوی رستوران رو بدون دست زدن به نمایشگر کنترل کنی."),
            ("۲. کروز کنترل تطبیقی هوشمند", "خودرو با دوربین و رادار، فاصله رو با ماشین جلو تنظیم می‌کنه و تو ترافیک خودش ترمز و حرکت می‌کنه."),
            ("۳. پارک خودکار با موبایل", "از ماشین پیاده شو و با گوشی خودرو رو تو جای پارک تنگ جا بده!"),
        ],
        "question": "کدوم آپشن براتون جذاب‌تره؟\n۱. کروز هوشمند  |  ۲. پارک خودکار با گوشی\nعددشو تو کامنت بنویس 👇",
        "tags": "#خودرو #تکنولوژی_خودرو #آپشن_خودرو #هوش_مصنوعی #فول_آپشن",
    },
    {
        "category": "هوش مصنوعی",
        "badge": "ابزارهای کاربردی",
        "title": "۳ ابزار رایگان هوش مصنوعی برای کارهای روزمره!",
        "subtitle": "این ۳ ابزار رایگان رو حتماً بوکمارک کن",
        "points": [
            ("۱. Perplexity برای جستجوی دقیق", "به‌جای گشتن بین ۱۰ تا سایت، جواب دقیق و خلاصه رو با لینک منبع واقعی می‌ده."),
            ("۲. NotebookLM برای جزوه و PDF", "فایل طولانی رو آپلود کن تا خلاصه بسازه و حتی تبدیلش کنه به پادکست صوتی!"),
            ("۳. ChatGPT / Gemini برای نگارش سریع", "برای نوشتن ایمیل، ترجمه روان، ایده‌پردازی و برنامه‌ریزی روزانه تو چند ثانیه."),
        ],
        "question": "کدوم ابزار رو الان بیشتر استفاده می‌کنید؟\n۱. ChatGPT / Gemini  |  ۲. Perplexity / NotebookLM\nعددشو بنویس 👇",
        "tags": "#هوش_مصنوعی #ابزار_هوش_مصنوعی #تکنولوژی #بهره_وری #فول_آپشن",
    },
    {
        "category": "موبایل",
        "badge": "ترفند آیفون",
        "title": "۵ تنظیم مخفی آیفون که سرعت گوشی رو ۲ برابر می‌کنه!",
        "subtitle": "این گزینه‌ها رو خاموش یا روشن کن تا روانی گوشی رو حس کنی",
        "points": [
            ("۱. محدود کردن Background App Refresh", "توی Settings > General فقط برای برنامه‌های ضروری روشنش بذار تا رم و باتری آزاد بشه."),
            ("۲. روشن کردن Reduce Motion", "توی Accessibility > Motion این گزینه رو روشن کن تا انیمیشن‌های سنگین سریع‌تر بشن."),
            ("۳. پاک کردن کش سافاری و Offload", "برنامه‌هایی که کم استفاده می‌کنی رو Offload کن تا بدون پاک شدن اطلاعات، حافظه خالی بشه."),
        ],
        "question": "شما آیفون دارید یا اندروید؟\n۱. آیفون  |  ۲. اندروید\nعددشو تو کامنت بنویس 👇",
        "tags": "#آیفون #ترفند_آیفون #موبایل #اپل #فول_آپشن",
    },
    {
        "category": "موبایل",
        "badge": "عکاسی با موبایل",
        "title": "این ۳ ترفند دوربین گوشی رو بلد باشی، عکست حرفه‌ای می‌شه!",
        "subtitle": "بدون نیاز به دوربین گرون، فقط با تنظیمات خود گوشی",
        "points": [
            ("۱. قفل کردن نور و فوکوس (AE/AF Lock)", "انگشتت رو ۲ ثانیه روی سوژه نگه دار و اسلایدر نور رو کمی بیار پایین تا رنگ‌ها زنده بشن."),
            ("۲. روشن کردن خطوط Grid", "توی تنظیمات دوربین Grid رو فعال کن و سوژه رو روی تقاطع خطوط بذار."),
            ("۳. تمیز کردن لنز قبل از شات", "۹۰٪ تاری عکس‌های شب به خاطر چربی اثر انگشت روی لنزه؛ قبل عکاسی یه دستمال بکش!"),
        ],
        "question": "بیشتر با کدوم دوربین عکاسی می‌کنید؟\n۱. دوربین اصلی  |  ۲. پرتره یا زوم\nعددشو بنویس 👇",
        "tags": "#عکاسی_با_موبایل #ترفند_موبایل #دوربین_گوشی #آیفون #سامسونگ #فول_آپشن",
    },
    {
        "category": "موبایل",
        "badge": "سلامت باتری",
        "title": "باتری گوشیت واقعی ضعیف شده یا یه برنامه داره می‌خوردش؟",
        "subtitle": "توی ۳۰ ثانیه مقصر اصلی خالی شدن شارژ رو پیدا کن",
        "points": [
            ("۱. چک کردن مصرف پس‌زمینه (Battery Usage)", "توی تنظیمات باتری ببین کدوم اپ بدون اینکه بازش کنی بیشترین درصد رو خورده."),
            ("۲. محدود کردن لوکیشن Always", "دسترسی مکان اپ‌ها رو از Always بذار روی While Using تا GPS مدام روشن نمونه."),
            ("۳. تست سلامت باتری", "اگه Battery Health زیر ۸۰٪ اومده، وقت تعویض باتریه؛ وگرنه فقط با مدیریت اپ‌ها درست می‌شه."),
        ],
        "question": "روزی چند بار گوشیتون رو شارژ می‌کنید؟\n۱. یک بار  |  ۲. دو بار یا بیشتر\nتو کامنت بنویس 👇",
        "tags": "#باتری_گوشی #ترفند_موبایل #آیفون #اندروید #فول_آپشن",
    },
    {
        "category": "هوش مصنوعی",
        "badge": "پرامپت جادویی",
        "title": "۳ پرامپت ChatGPT و Gemini که از ۱۰ ساعت سرچ نجاتت می‌ده!",
        "subtitle": "این جمله‌ها رو کپی کن و نتیجه دقیق‌تر بگیر",
        "points": [
            ("۱. پرامپت نقش متخصص", "بگو: «مثل یک متخصص ۱۰ ساله [حوزه] با لحن ساده و کاربردی به من توضیح بده...»"),
            ("۲. پرامپت خلاصه و جدول مقایسه", "بگو: «این دو محصول رو در یک جدول با مزایا، معایب و ارزش خرید مقایسه کن.»"),
            ("۳. پرامپت نقد و رفع ایراد", "متنت رو بده و بگو: «ایرادهای منطقی و نگارشی این متن رو پیدا کن و نسخه بهترش رو بنویس.»"),
        ],
        "question": "بیشتر از کدوم هوش مصنوعی استفاده می‌کنید؟\n۱. ChatGPT  |  ۲. Gemini\nعددشو تو کامنت بنویس 👇",
        "tags": "#هوش_مصنوعی #پرامپت #ChatGPT #Gemini #تکنولوژی #فول_آپشن",
    },
    {
        "category": "هوش مصنوعی",
        "badge": "ترفند AI",
        "title": "چطور توی ۳۰ ثانیه عکس‌های بی‌کیفیت رو با AI شفاف کنیم؟",
        "subtitle": "ترمیم عکس‌های قدیمی، تار یا کم‌نور بدون فتوشاپ",
        "points": [
            ("۱. ابزارهای Upscale آنلاین", "با ابزارهایی مثل Magnific، Upscayl (رایگان و دسکتاپ) یا Remini عکس تار رو ۴ برابر شفاف کن."),
            ("۲. اصلاح نور و رنگ خودکار", "هوش مصنوعی بدون خراب کردن بافت چهره، نویز عکس‌های شب رو پاک می‌کنه."),
            ("۳. نکته مهم هنگام خروجی", "همیشه خروجی رو با فرمت PNG یا کیفیت ۹۵٪ ذخیره کن تا دوباره افت کیفیت نگیره."),
        ],
        "question": "تا حالا عکس قدیمی با هوش مصنوعی ترمیم کردید؟\n۱. بله، عالی بود  |  ۲. هنوز امتحان نکردم\nعددشو بنویس 👇",
        "tags": "#هوش_مصنوعی #ادیت_عکس #ترفند_هوش_مصنوعی #تکنولوژی #فول_آپشن",
    },
    {
        "category": "هوش مصنوعی",
        "badge": "قابلیت‌های رایگان",
        "title": "۵ کاری که هوش مصنوعی رایگان انجام می‌ده ولی خیلیا نمی‌دونن!",
        "subtitle": "از تبدیل جزوه به پادکست تا برنامه‌ریزی کامل",
        "points": [
            ("۱. تبدیل PDF به پادکست صوتی", "تو NotebookLM جزوه یا مقاله بده تا دو تا گوینده برات بحث صوتی بسازن."),
            ("۲. تحلیل اکسل و نمودارسازی", "فایل اکسل رو آپلود کن و بگو الگوها، خطاها و نمودار خلاصه‌ش رو دربیاره."),
            ("۳. برنامه‌ریزی سفر و رژیم و ورزش", "با بودجه و زمان دقیق بگو برنامه روزبه‌روز برات بنویسه."),
        ],
        "question": "کدوم کاربرد هوش مصنوعی براتون جذاب‌تره؟\n۱. خلاصه‌سازی و آموزش  |  ۲. کارهای اداری و اکسل\nعددشو بنویس 👇",
        "tags": "#هوش_مصنوعی #آموزش_هوش_مصنوعی #تکنولوژی #ابزار_رایگان #فول_آپشن",
    },
    {
        "category": "خودرو",
        "badge": "نگهداری خودرو",
        "title": "۳ اشتباه ساده که استهلاک گیربکس اتوماتیک رو دو برابر می‌کنه!",
        "subtitle": "این ۳ عادت رانندگی رو همین امروز اصلاح کن",
        "points": [
            ("۱. تغییر دنده قبل از توقف کامل", "وقتی ماشین هنوز ذره‌ای حرکت داره، از R به D یا P نزن؛ فشار مستقیم به چرخ‌دنده‌ها میاد."),
            ("۲. نزدن ترمز دستی در شیب قبل از P", "توی شیب اول ترمز دستی رو بکش، بعد بذار روی P تا وزن ماشین روی قفل گیربکس نیفته."),
            ("۳. خلاص کردن پشت چراغ قرمز کوتاه", "توی توقف‌های زیر ۳۰ ثانیه نیازی به N کردن نیست؛ تغییر مدام دنده استهلاک میاره."),
        ],
        "question": "شما تو رانندگی کدوم گیربکس رو ترجیح می‌دید؟\n۱. اتوماتیک  |  ۲. دنده‌ای\nعددشو تو کامنت بنویس 👇",
        "tags": "#خودرو #گیربکس_اتوماتیک #نگهداری_خودرو #ماشین_باز #فول_آپشن",
    },
    {
        "category": "خودرو",
        "badge": "مقایسه بازار",
        "title": "ماشین چینی صفر بخریم یا کره‌ای کارکرده؟",
        "subtitle": "مقایسه واقعی هزینه نگهداری، آپشن و بازار فروش",
        "points": [
            ("۱. آپشن و تکنولوژی روز", "چینی‌های جدید با مانیتور بزرگ، رادار و گارانتی شرکتی امکانات مدرن‌تری می‌دن."),
            ("۲. دوام فنی و بازار فروش", "کره‌ای کارکرده (اگه سالم و کم‌کار باشه) افت قیمت کمتر و قطعات شناخته‌شده‌تری داره."),
            ("۳. ریسک خرید", "توی کارکرده، هزینه استهلاک و تعمیرات ناگهانی بیشتره؛ توی صفر چینی، افت سال اول مهمه."),
        ],
        "question": "با بودجه یکسان شما کدوم رو انتخاب می‌کنید؟\n۱. چینی صفر  |  ۲. کره‌ای کارکرده\nعددشو تو کامنت بنویس 👇",
        "tags": "#خودرو #بازار_خودرو #ماشین_چینی #ماشین_کره‌ای #فول_آپشن",
    },
]


def build_carousel_slides(topic: dict, date_str: str, out_prefix: str) -> list:
    """Build a 4-slide 1080x1350 (4:5) high-save educational/comparison Carousel."""
    W, H = 1080, 1350
    accent = category_color(topic["category"])
    margin = 64
    slides = []

    font_brand = load_font("Vazirmatn-Bold.ttf", 30)
    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    font_h1 = load_font("Vazirmatn-ExtraBold.ttf", 56)
    font_h2 = load_font("Vazirmatn-ExtraBold.ttf", 44)
    font_sub = load_font("Vazirmatn-Medium.ttf", 34)
    font_body = load_font("Vazirmatn-Regular.ttf", 32)
    font_cta = load_font("Vazirmatn-Bold.ttf", 30)

    def make_base(slide_num: int, total: int = 4):
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
        img = add_glow_circle(img, (900, 180), 300, accent, alpha=48)
        img = add_glow_circle(img, (180, 1180), 280, ACCENT_CYAN, alpha=35)
        d = ImageDraw.Draw(img)
        has_logo = paste_mini_logo(img, (margin, 44), size=58)
        d.text((margin + (74 if has_logo else 0), 54), "@FULLOPTION.TECH", font=font_brand, fill=ACCENT_CYAN)
        pill_txt = fa(f"{topic['category']}  •  {to_fa_nums(slide_num)}/{to_fa_nums(total)}")
        cb = d.textbbox((0, 0), pill_txt, font=font_cat)
        pw = (cb[2] - cb[0]) + 56
        d.rounded_rectangle([W - margin - pw, 44, W - margin, 100], radius=28, fill=(24, 34, 56), outline=accent, width=3)
        d.text((W - margin - pw + 28, 53), pill_txt, font=font_cat, fill=accent)
        return img, d

    # Slide 1: Hook Cover
    s1, d1 = make_base(1)
    badge_txt = fa(topic["badge"])
    bb = d1.textbbox((0, 0), badge_txt, font=font_cat)
    bw = (bb[2] - bb[0]) + 52
    d1.rounded_rectangle([W - margin - bw, 230, W - margin, 286], radius=16, fill=accent)
    d1.text((W - margin - bw + 26, 238), badge_txt, font=font_cat, fill=(10, 14, 24))

    y = 335
    for ln in wrap_fa_lines(topic["title"], font_h1, W - 2 * margin, d1, max_lines=4):
        sh = fa(ln)
        lb = d1.textbbox((0, 0), sh, font=font_h1)
        d1.text((W - margin - (lb[2] - lb[0]), y), sh, font=font_h1, fill=TEXT_WHITE)
        y += 92

    y += 35
    for ln in wrap_fa_lines(topic["subtitle"], font_sub, W - 2 * margin, d1, max_lines=3):
        sh = fa(ln)
        lb = d1.textbbox((0, 0), sh, font=font_sub)
        d1.text((W - margin - (lb[2] - lb[0]), y), sh, font=font_sub, fill=TEXT_MUTED)
        y += 58

    # Preview pill box in middle of Slide 1 so there is no awkward empty dark space
    pts_preview = topic.get("points", [])
    if pts_preview:
        py = max(y + 42, 740)
        box_bottom = min(1095, py + len(pts_preview[:3]) * 86 + 38)
        d1.rounded_rectangle([margin, py, W - margin, box_bottom], radius=26, fill=(18, 25, 42), outline=BORDER_SUBTLE, width=2)
        iy = py + 24
        for p_title, _ in pts_preview[:3]:
            sh_p = fa(p_title)
            pb = d1.textbbox((0, 0), sh_p, font=font_cta)
            d1.ellipse([W - margin - 46, iy + 14, W - margin - 28, iy + 32], fill=accent)
            d1.text((W - margin - 62 - (pb[2] - pb[0]), iy + 4), sh_p, font=font_cta, fill=TEXT_WHITE)
            iy += 82

    # Bottom swipe CTA bar
    d1.rounded_rectangle([margin, 1140, W - margin, 1245], radius=28, fill=BG_CARD, outline=accent, width=2)
    sw_txt = fa("👈 ورق بزن و ذخیره کن تا گم نشه")
    sb = d1.textbbox((0, 0), sw_txt, font=font_cta)
    d1.text(((W - (sb[2] - sb[0])) // 2, 1170), sw_txt, font=font_cta, fill=ACCENT_GOLD)
    p1 = f"{out_prefix}_1.jpg"
    s1.save(p1, quality=95)
    slides.append(p1)

    # Slides 2 & 3: Points (1-2 on Slide 2, 3 on Slide 3 or split cleanly)
    pts = topic["points"]
    chunks = [pts[:2], pts[2:]] if len(pts) > 2 else [pts]
    for s_idx, chunk in enumerate(chunks, start=2):
        si, di = make_base(s_idx)
        cy = 190
        for p_title, p_desc in chunk:
            card_h = 430 if len(chunk) == 2 else 520
            di.rounded_rectangle([margin, cy, W - margin, cy + card_h], radius=28, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
            di.rounded_rectangle([W - margin - 110, cy + 32, W - margin - 32, cy + 40], radius=4, fill=accent)
            ty = cy + 62
            for ln in wrap_fa_lines(p_title, font_h2, W - 2 * margin - 72, di, max_lines=2):
                sh = fa(ln)
                lb = di.textbbox((0, 0), sh, font=font_h2)
                di.text((W - margin - 36 - (lb[2] - lb[0]), ty), sh, font=font_h2, fill=TEXT_WHITE)
                ty += 68
            ty += 16
            for ln in wrap_fa_lines(p_desc, font_body, W - 2 * margin - 72, di, max_lines=4):
                sh = fa(ln)
                lb = di.textbbox((0, 0), sh, font=font_body)
                di.text((W - margin - 36 - (lb[2] - lb[0]), ty), sh, font=font_body, fill=TEXT_MUTED)
                ty += 52
            cy += card_h + 40

        di.rounded_rectangle([margin, 1175, W - margin, 1260], radius=22, fill=(18, 25, 40), outline=BORDER_SUBTLE, width=2)
        ft = fa(f"فول‌آپشن  •  {date_str}")
        fb = di.textbbox((0, 0), ft, font=font_cat)
        di.text(((W - (fb[2] - fb[0])) // 2, 1198), ft, font=font_cat, fill=TEXT_MUTED)
        pi = f"{out_prefix}_{s_idx}.jpg"
        si.save(pi, quality=95)
        slides.append(pi)

    # Slide 4: Brand Outro & Poll Question
    s4, d4 = make_base(len(slides) + 1, total=len(slides) + 1)
    logo_path = os.path.join(BASE_DIR, "fulloption_logo.jpg")
    if os.path.exists(logo_path):
        lr = Image.open(logo_path).convert("RGBA").resize((240, 240), Image.Resampling.LANCZOS)
        lm = Image.new("L", (240, 240), 0)
        ImageDraw.Draw(lm).ellipse((6, 6, 234, 234), fill=255)
        lc = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
        lc.paste(lr, (0, 0), lm)
        ImageDraw.Draw(lc).ellipse((6, 6, 234, 234), outline=(*ACCENT_CYAN, 220), width=4)
        s4.paste(lc, ((W - 240) // 2, 180), lc)

    qy = 480
    for q_para in topic["question"].split("\n"):
        for ln in wrap_fa_lines(q_para, font_h2 if q_para == topic["question"].split("\n")[0] else font_sub, W - 2 * margin, d4, max_lines=3):
            sh = fa(ln)
            f_use = font_h2 if q_para == topic["question"].split("\n")[0] else font_sub
            col_use = TEXT_WHITE if q_para == topic["question"].split("\n")[0] else ACCENT_CYAN
            lb = d4.textbbox((0, 0), sh, font=f_use)
            d4.text(((W - (lb[2] - lb[0])) // 2, qy), sh, font=f_use, fill=col_use)
            qy += 70
        qy += 18

    d4.rounded_rectangle([margin, 1120, W - margin, 1230], radius=28, fill=BG_CARD, outline=ACCENT_GOLD, width=2)
    cta4 = fa("ذخیره کن 🔖  •  برای دوستات بفرست  •  فالو یادت نره")
    c4b = d4.textbbox((0, 0), cta4, font=font_cta)
    d4.text(((W - (c4b[2] - c4b[0])) // 2, 1154), cta4, font=font_cta, fill=ACCENT_GOLD)
    p4 = f"{out_prefix}_{len(slides) + 1}.jpg"
    s4.save(p4, quality=95)
    slides.append(p4)
    return slides


def generate_story_question(story: dict) -> str:
    """Generate a short, topic-specific Persian question to boost real comments."""
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    if gemini_key:
        try:
            prompt = (
                f"تیتر: {story['title']}\nخلاصه: {story['summary']}\n\n"
                "فقط یک سوال کوتاه، صمیمی و جذاب فارسی (حداکثر ۱۵ کلمه) برای انتهای کپشن اینستاگرام بنویس که مخاطب را تشویق به کامنت گذاشتن کند. فقط متن سوال را برگردان:"
            )
            gr = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={gemini_key}",
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.5},
                },
                timeout=10,
            )
            if gr.status_code == 200:
                q = gr.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
                if q:
                    return f"💬 {q}"
        except Exception:
            pass
    return "💬 شما نظرتون چیه؟ توی کامنت‌ها برامون بنویسید 👇"


def build_ig_caption(story: dict) -> str:
    cat = story["category"]
    extra_tags = {
        "خودرو": "#خودرو #ماشین #بازار_خودرو #اخبار_خودرو",
        "موبایل": "#موبایل #گوشی #تکنولوژی #فناوری",
        "هوش مصنوعی": "#هوش_مصنوعی #تکنولوژی #چت_جی_پی_تی #فناوری",
    }.get(cat, "#تکنولوژی #فناوری #گجت_دیجیتال #اخبار_تکنولوژی")

    debate_hook = generate_story_question(story).lstrip("💬 ").strip()

    return (
        f"{story['title']}\n\n"
        f"{story['summary']}\n\n"
        f"💬 {debate_hook}\n\n"
        f"#فول_آپشن {extra_tags}"
    )


def send_telegram_photo(token: str, chat_id: str, photo_path: str, caption: str = ""):
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    for attempt in range(3):
        try:
            with open(photo_path, "rb") as f:
                data = {"chat_id": chat_id}
                if caption:
                    data["caption"] = caption[:1024]
                r = requests.post(url, data=data, files={"photo": f}, timeout=60)
            return r.json()
        except Exception as exc:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def send_telegram_video(token: str, chat_id: str, video_path: str, caption: str = "", cover_path: str = ""):
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    for attempt in range(3):
        files = {"video": open(video_path, "rb")}
        if cover_path and os.path.exists(cover_path):
            files["thumbnail"] = open(cover_path, "rb")
        try:
            data = {"chat_id": chat_id, "supports_streaming": "true", "width": 1080, "height": 1920}
            if caption:
                data["caption"] = caption[:1024]
            r = requests.post(url, data=data, files=files, timeout=120)
            return r.json()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
        finally:
            for fp in files.values():
                fp.close()


def send_telegram_media_group(token: str, chat_id: str, photo_paths: list, caption: str = ""):
    url = f"https://api.telegram.org/bot{token}/sendMediaGroup"
    files = {}
    media = []
    try:
        for i, p in enumerate(photo_paths):
            key = f"photo{i}"
            files[key] = open(p, "rb")
            item = {"type": "photo", "media": f"attach://{key}"}
            if i == 0 and caption:
                item["caption"] = caption[:1024]
            media.append(item)
        r = requests.post(url, data={"chat_id": chat_id, "media": json.dumps(media)}, files=files, timeout=90)
        return r.json()
    finally:
        for fp in files.values():
            fp.close()


def load_seen_stories() -> set:
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return set(data if isinstance(data, list) else [])
        except Exception as exc:
            print(f"Gemini translation error: {exc}")
    return set()


def save_seen_stories(seen: set):
    try:
        items = list(seen)[-300:]
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="FullOption Instagram Generator")
    parser.add_argument("--token", default=os.getenv("BOT_TOKEN", ""), help="Telegram Bot Token")
    parser.add_argument("--chat-id", default=os.getenv("FULLOPTION_CHAT_ID", ""), help="Target Telegram Chat ID")
    parser.add_argument("--channel-id", default=os.getenv("FULLOPTION_CHANNEL_ID", ""), help="Optional public Telegram channel (e.g. @fulloption_tech)")
    parser.add_argument("--with-logo", action="store_true", help="Also generate & send profile logo")
    parser.add_argument("--with-global", action="store_true", help="Prioritize international English feeds")
    parser.add_argument("--with-reels", action="store_true", help="Reserved for Reel video generation")
    parser.add_argument("--with-ai-images", action="store_true", help="Generate custom hero artwork via Gemini Nano Banana 2.1 when GEMINI_API_KEY is set")
    parser.add_argument("--with-omni-video", action="store_true", help="Generate 9:16 Reel video via Gemini Omni 1.2 Flash (falls back to ffmpeg)")
    parser.add_argument("--with-carousel", action="store_true", help="Reserved for Carousel generation")
    parser.add_argument("--reel-cover", action="store_true", help="Send branded Reel cover")
    parser.add_argument("--reel-only", action="store_true", help="Only send Reel cover without daily news")
    parser.add_argument("--reel-title", default="", help="Optional custom headline for Reel cover")
    parser.add_argument("--carousel", action="store_true", help="Generate & send a 4-slide educational/comparison Carousel")
    parser.add_argument("--carousel-index", type=int, default=-1, help="Index of carousel topic (default: rotate by day)")
    parser.add_argument("--category", default="", help="Optional category filter (e.g. خودرو, موبایل, هوش مصنوعی)")
    parser.add_argument("--count", type=int, default=1, help="Number of stories to generate")
    parser.add_argument("--dry-run", action="store_true", help="Generate images locally without sending")
    args = parser.parse_args()

    tehran_dt, date_str, time_str = get_tehran_now()
    print(f"Running FullOption IG generator | {date_str} {time_str}")

    if args.with_logo:
        logo_out = os.path.join(BASE_DIR, "fulloption_logo.jpg")
        build_profile_logo(logo_out)
        print(f"Generated logo: {logo_out}")
        if not args.dry_run and args.token and args.chat_id:
            res = send_telegram_photo(args.token, args.chat_id, logo_out, "🎨 لوگوی پیشنهادی پروفایل فول‌آپشن (@fulloption.tech) — سایز 1080×1080")
            print("Logo sent:", res.get("ok"))

    if args.reel_cover:
        reel_cov = os.path.join(BASE_DIR, "fulloption_reel_cover.jpg")
        if os.path.exists(reel_cov) and not args.dry_run and args.token and args.chat_id:
            rc = send_telegram_photo(args.token, args.chat_id, reel_cov, f"🎬 کاور ریلز آماده\n{args.reel_title}".strip())
            print("Reel cover sent:", rc.get("ok"))
        if args.reel_only:
            return

    if args.carousel:
        idx_c = args.carousel_index if args.carousel_index >= 0 else (tehran_dt.timetuple().tm_yday % len(CAROUSEL_TOPICS))
        topic = CAROUSEL_TOPICS[idx_c % len(CAROUSEL_TOPICS)]
        slides = build_carousel_slides(topic, date_str, os.path.join(BASE_DIR, "fulloption_carousel"))
        print(f"Generated Carousel ({len(slides)} slides): {topic['title']}")
        if not args.dry_run and args.token and args.chat_id:
            cap_c = (
                f"📑 پست کاروسل اسلایدی ({topic['category']})\n\n"
                f"⚡ {topic['title']}\n\n"
                f"{topic['question']}\n\n"
                f"🆔 @fulloption.tech\n{topic['tags']}"
            )
            mg = send_telegram_media_group(args.token, args.chat_id, slides, cap_c)
            print("Sent carousel:", mg.get("ok"))
            if args.channel_id:
                mg_ch = send_telegram_media_group(args.token, args.channel_id, slides, cap_c)
                print(f"Sent carousel to channel ({args.channel_id}):", mg_ch.get("ok"))
        return

    seen_keys = load_seen_stories()
    stories = fetch_tech_auto_news(limit=max(args.count * 6, 30))
    if args.category:
        cat_filtered = [s for s in stories if args.category in s["category"]]
        if cat_filtered:
            stories = cat_filtered
    stories = [
        s for s in stories
        if re.sub(r"\W+", "", s["title"]) not in seen_keys
        and (not s.get("link") or s["link"] not in seen_keys)
        and (not s.get("title_en") or re.sub(r"\W+", "", s["title_en"].lower()) not in seen_keys)
    ]
    if not stories:
        print("No fresh unseen stories found; skipping to avoid duplicates.")
        return

    for idx, story in enumerate(stories[: args.count], start=1):
        if args.with_ai_images and not story.get("hero_img"):
            ai_hero = generate_nano_banana_hero(story)
            if ai_hero is not None:
                story["hero_img"] = ai_hero
                print(f"Generated Nano Banana hero for: {story['title']}")
        caption = build_ig_caption(story)
        # Alternate formats cleanly when --with-reels is set so we NEVER duplicate the same story 3x
        if args.with_reels and idx % 2 == 0:
            reel_out = os.path.join(BASE_DIR, f"fulloption_reel_{idx}.mp4")
            reel_cov = os.path.join(BASE_DIR, f"fulloption_reel_cov_{idx}.jpg")
            omni_ok = args.with_omni_video and generate_omni_video_clip(story, reel_out)
            if not omni_ok:
                build_ig_reel(story, date_str, reel_out, cover_out=reel_cov)
            print(f"Generated REEL [{story['category']}] {story['title']}")
            if not args.dry_run and args.token and args.chat_id:
                audio_tip = trending_audio_hint(story["category"])
                rv = send_telegram_video(args.token, args.chat_id, reel_out, f"🎬 ریلز آماده اینستاگرام (9:16 + موزیک)\n{audio_tip}\n\n{caption}", cover_path=reel_cov)
                print(f"Sent reel={rv.get('ok')}")
                if args.channel_id:
                    rc = send_telegram_video(args.token, args.channel_id, reel_out, caption, cover_path=reel_cov)
                    print(f"Sent reel to channel ({args.channel_id})={rc.get('ok')}")
                if rv.get("ok"):
                    seen_keys.add(re.sub(r"\W+", "", story["title"]))
                    if story.get("link"):
                        seen_keys.add(story["link"])
                    if story.get("title_en"):
                        seen_keys.add(re.sub(r"\W+", "", story["title_en"].lower()))
        else:
            post_out = os.path.join(BASE_DIR, f"fulloption_post_{idx}.jpg")
            story_out = os.path.join(BASE_DIR, f"fulloption_story_{idx}.jpg")
            build_ig_post(story, date_str, post_out)
            build_ig_story(story, date_str, story_out)
            print(f"Generated [{story['category']}] {story['title']}")
            if not args.dry_run and args.token and args.chat_id:
                r1 = send_telegram_photo(args.token, args.chat_id, post_out, f"📸 پست اینستاگرام (4:5)\n\n{caption}")
                r2 = send_telegram_photo(args.token, args.chat_id, story_out, f"📱 استوری آماده اینستاگرام (9:16)\nسوژه: {story['title']}")
                print(f"Sent post={r1.get('ok')} story={r2.get('ok')}")
                if args.channel_id:
                    r_ch = send_telegram_photo(args.token, args.channel_id, post_out, caption)
                    print(f"Sent post to channel ({args.channel_id})={r_ch.get('ok')}")
                if r1.get("ok"):
                    seen_keys.add(re.sub(r"\W+", "", story["title"]))
                    if story.get("link"):
                        seen_keys.add(story["link"])
                    if story.get("title_en"):
                        seen_keys.add(re.sub(r"\W+", "", story["title_en"].lower()))

    if not args.dry_run:
        save_seen_stories(seen_keys)


if __name__ == "__main__":
    main()
