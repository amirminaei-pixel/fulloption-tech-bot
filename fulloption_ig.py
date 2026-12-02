import argparse
import datetime
import html
import io
import json
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import arabic_reshaper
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
    ("خودرو", "پدال", "https://www.pedal.ir/feed/"),
    ("خودرو", "دیجیاتو خودرو", "https://digiato.com/topic/tech/car/feed"),
    ("هوش مصنوعی", "دیجیاتو", "https://digiato.com/topic/tech/artificial-intelligence/feed"),
    ("تکنولوژی و موبایل", "زومیت", "https://www.zoomit.ir/feed/"),
    ("تکنولوژی و موبایل", "دیجیاتو", "https://digiato.com/feed"),
    ("موبایل", "ترنجی", "https://toranji.ir/feed/"),
    ("گجت و موبایل", "گجت‌نیوز", "https://gadgetnews.net/feed/"),
    ("گجت و بازی", "ویجیاتو", "https://vigiato.net/feed"),
    ("فین‌تک", "راه پرداخت", "https://way2pay.ir/feed/"),
    ("تکنولوژی و موبایل", "سخت‌افزارمگ", "https://www.sakhtafzarmag.com/feed/"),
    ("تکنولوژی و موبایل", "آی‌تی‌رسان", "https://itresan.com/feed/"),
    ("فناوری", "ایسنا", "https://www.isna.ir/rss?tp=5"),
]

GLOBAL_FEEDS = [
    ("تکنولوژی", "TechCrunch", "https://techcrunch.com/feed/"),
    ("تکنولوژی", "The Verge", "https://www.theverge.com/rss/index.xml"),
    ("تکنولوژی", "Engadget", "https://www.engadget.com/rss.xml"),
    ("تکنولوژی", "Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
    ("هوش مصنوعی", "VentureBeat AI", "https://venturebeat.com/category/ai/feed/"),
    ("موبایل", "9to5Mac", "https://9to5mac.com/feed/"),
    ("موبایل", "9to5Google", "https://9to5google.com/feed/"),
    ("موبایل", "GSMArena", "https://www.gsmarena.com/rss-news-reviews.php3"),
    ("خودرو", "Electrek", "https://electrek.co/feed/"),
    ("خودرو", "InsideEVs", "https://insideevs.com/rss/news/all/"),
    ("خودرو", "Motor1", "https://www.motor1.com/rss/news/all/"),
    ("خودرو", "Car and Driver", "https://www.caranddriver.com/rss/all.xml/"),
]


def fa(text: str) -> str:
    if not text:
        return ""
    if HAS_RAQM:
        return text
    return get_display(arabic_reshaper.reshape(text))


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


def classify_category(default_cat: str, title: str) -> str:
    t = title.lower()
    auto_kw = ["خودرو", "ماشین", "پژو", "تارا", "دنا", "ایران‌خودرو", "سایپا", "تویوتا", "بنز", "مرسدس", "بی‌ام‌و", "هیوندای", "کیا", "لامبورگینی", "پورشه", "فراری", "فولکس", "شاسی‌بلند", "الکتریکی", "تسلا"]
    ai_kw = ["هوش مصنوعی", "چت‌جی‌پی‌تی", "chatgpt", "openai", "جمنای", "gemini", "کلود", "claude", "مدل زبانی", "ایجنت", "ربات", "ai"]
    mobile_kw = ["آیفون", "سامسونگ", "گلکسی", "پیکسل", "گوشی", "موبایل", "اندروید", "ios", "اپل", "هواوی", "آنر", "پهپاد", "لپ‌تاپ", "انویدیا"]
    if any(k in t for k in auto_kw):
        return "خودرو"
    if any(k in t for k in ai_kw):
        return "هوش مصنوعی"
    if any(k in t for k in mobile_kw):
        return "موبایل"
    return default_cat


BLOCK_KEYWORDS = [
    "کمبود گاز", "وزیر کشور", "دادگاه", "پرونده‌ها", "تصفیه آب", "فرونشست",
    "وردپرس", "طراحی سایت", "وایس سیتی", "gta", "لیست قیمت لپ‌تاپ", "فروش فوری",
    "بانک مرکزی استرالیا", "تشکیل کارگروه", "نشست تخصصی", "همایش", "دانشگاه",
    "دانشکده", "پژوهشکده", "ارتباطات سلامت", "بیمارستان", "وزارت", "مجلس",
    "استانداری", "شهرداری", "انتصاب", "بورس", "مالیات", "کنکور", "آزمون",
]

RELEVANT_KEYWORDS = [
    "خودرو", "ماشین", "پژو", "تارا", "دنا", "سمند", "ایران‌خودرو", "سایپا",
    "تویوتا", "بنز", "مرسدس", "بی‌ام‌و", "هیوندای", "کیا", "لامبورگینی",
    "پورشه", "فراری", "فولکس", "نیسان", "تسلا", "شاسی‌بلند", "الکتریکی",
    "آیفون", "سامسونگ", "گلکسی", "شیائومی", "پیکسل", "گوشی", "موبایل",
    "اندروید", "ios", "اپل", "هواوی", "آنر", "لپ‌تاپ", "تبلت", "گجت",
    "ساعت هوشمند", "هدفون", "پهپاد", "پردازنده", "انویدیا", "اینتل", "amd",
    "هوش مصنوعی", "چت‌جی‌پی‌تی", "chatgpt", "openai", "جمنای", "gemini",
    "کلود", "claude", "مدل زبانی", "ایجنت", "ربات", "استارلینک", "dji",
]

BOOST_KEYWORDS = [
    "مرسدس", "لامبورگینی", "تویوتا", "تسلا", "پورشه", "فولکس",
    "گلکسی", "آیفون", "اپل", "سامسونگ", "انویدیا", "آمازون", "پهپاد",
    "هوش مصنوعی", "ربات", "chatgpt", "gemini", "s27", "dji",
    "ثبت نام", "ثبت‌نام", "فروش", "وارداتی", "قیمت", "رایگان", "آپدیت جدید",
]


def is_strong_story(title: str, source_name: str = "", summary: str = "") -> bool:
    t = title.lower()
    full_t = f"{title} {summary}".lower()
    if any(b in full_t for b in BLOCK_KEYWORDS):
        return False
    # General news feeds (like ISNA) must explicitly match our auto/mobile/AI niche
    if source_name == "ایسنا":
        return any(k in t for k in RELEVANT_KEYWORDS)
    return True


def story_score(title: str) -> int:
    t = title.lower()
    return sum(2 for k in BOOST_KEYWORDS if k in t)


def clean_summary_text(title: str, raw_desc: str, encoded_desc: str, max_chars: int = 195) -> str:
    """Extract, deduplicate, and cleanly truncate summary text at word/sentence boundaries."""
    clean_d = clean_html(raw_desc)
    clean_e = clean_html(encoded_desc)
    summary = clean_d if len(clean_d) >= 60 else (clean_e or clean_d)
    summary = re.sub(r"ادامه مطلب.*", "", summary).strip()
    summary = re.sub(r"The post .*? appeared first on .*", "", summary, flags=re.IGNORECASE).strip()
    summary = re.sub(r"^به گزارش\s+[^،:]+[،:]\s*", "", summary).strip()

    # Deduplicate repeated sentences and drop leading sentence if identical to title
    norm_title = re.sub(r"\W+", "", title)
    parts = [p.strip() for p in re.split(r"(?<=[.!؟])\s+", summary) if p.strip()]
    unique_parts = []
    seen_norms = set()
    for p in parts:
        np = re.sub(r"\W+", "", p)
        if not np or np == norm_title or np in seen_norms:
            continue
        seen_norms.add(np)
        unique_parts.append(p)
    cleaned = " ".join(unique_parts) if unique_parts else summary

    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[:max_chars]
    # Prefer ending at the last complete sentence if it retains enough context
    last_stop = max(cut.rfind("."), cut.rfind("؟"), cut.rfind("!"))
    if last_stop >= max_chars // 2:
        return cut[: last_stop + 1].strip()
    # Otherwise cut at the last full word boundary
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0].rstrip("،,;:- ")
    return f"{cut}..."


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


def fetch_image(url: str):
    if not url:
        return None
    try:
        r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code == 200 and len(r.content) > 4000:
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            return img
    except Exception:
        pass
    return None


def fetch_tech_auto_news(limit: int = 12, seen_keys: list | set | None = None):
    stories = []
    seen_titles = set(seen_keys) if seen_keys else set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for default_cat, source_name, url in TECH_AUTO_FEEDS:
        try:
            resp = requests.get(url, timeout=10, headers=headers)
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.content)
            items = root.findall(".//item")[:6]
            for it in items:
                title = clean_html(it.findtext("title", ""))
                link = (it.findtext("link", "") or "").strip()
                raw_desc = it.findtext("description", "") or ""
                encoded_desc = ""
                for child in it:
                    if child.tag.lower().endswith("encoded") and child.text:
                        encoded_desc = child.text
                        break
                summary = clean_summary_text(title, raw_desc, encoded_desc)
                if not title or len(title) < 12 or not is_strong_story(title, source_name, summary):
                    continue
                norm = re.sub(r"\W+", "", title)
                if norm in seen_titles:
                    continue
                seen_titles.add(norm)
                cat = classify_category(default_cat, title)
                img_url = extract_image_url(it, encoded_desc + " " + raw_desc)
                if not img_url and link:
                    img_url = fetch_og_image(link)
                hero_check = fetch_image(img_url)
                if hero_check is None or hero_check.width < 450:
                    continue
                stories.append({
                    "category": cat,
                    "source": source_name,
                    "title": title,
                    "summary": summary,
                    "link": link,
                    "img_url": img_url,
                    "hero_img": hero_check,
                    "score": story_score(title),
                })
        except Exception as exc:
            print(f"Feed error ({source_name}): {exc}")

    # Sort by relevance score (highest first) while keeping balanced mix
    stories.sort(key=lambda s: s.get("score", 0), reverse=True)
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


def fetch_global_news(limit: int = 4, seen_keys: list | set | None = None):
    """Fetch top stories from GLOBAL_FEEDS, extract images, and translate to Persian."""
    stories = []
    seen_set = set(seen_keys) if seen_keys else set()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
    }

    for default_cat, source_name, url in GLOBAL_FEEDS:
        try:
            r = requests.get(url, timeout=12, headers=headers)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            for item in items[:6]:
                raw_title = clean_html(
                    item.findtext("title")
                    or item.findtext("{http://www.w3.org/2005/Atom}title")
                    or ""
                )
                if not raw_title:
                    continue
                link_el = item.find("link")
                link = (
                    (link_el.text or link_el.attrib.get("href", ""))
                    if link_el is not None
                    else ""
                )
                desc = clean_html(
                    item.findtext("description")
                    or item.findtext("{http://www.w3.org/2005/Atom}summary")
                    or ""
                )[:350]
                img_url = extract_image_url(item, item.findtext("description") or "")
                if not img_url and link:
                    img_url = fetch_og_image(link)
                hero_img = fetch_image(img_url) if img_url else None
                if hero_img is None:
                    continue

                translated = translate_story_fa(raw_title, desc, source_name, default_cat)
                if not translated:
                    continue
                fa_title, fa_summary = translated
                norm_key = re.sub(r"\W+", "", fa_title)
                if norm_key in seen_set:
                    continue
                seen_set.add(norm_key)
                stories.append(
                    {
                        "category": default_cat,
                        "source": source_name,
                        "title": fa_title,
                        "summary": fa_summary,
                        "link": link,
                        "img_url": img_url,
                        "hero_img": hero_img,
                        "score": 100,
                    }
                )
                if len(stories) >= limit:
                    return stories
        except Exception as exc:
            print(f"Global feed error ({source_name}): {exc}")

    return stories[:limit]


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


def _split_key_points(summary: str, max_points: int = 3) -> list[str]:
    """Split summary text into concise key points for carousel slides."""
    raw = (summary or "").strip()
    if not raw:
        return []
    parts = [p.strip(" .،؛") for p in re.split(r"[.!؟\n]+|،\s+(?=[آ-ی])", raw) if p.strip(" .،؛")]
    if len(parts) <= 1:
        return [raw]
    return parts[:max_points]


def _draw_carousel_header(img: Image.Image, draw: ImageDraw.ImageDraw, category: str, slide_num: int, total_slides: int, accent: tuple):
    W = img.width
    margin = 60
    has_logo = paste_mini_logo(img, (margin, 44), size=58)
    font_brand_sm = load_font("Vazirmatn-Bold.ttf", 30)
    handle_x = margin + (74 if has_logo else 0)
    draw.text((handle_x, 54), "@FULLOPTION.TECH", font=font_brand_sm, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    badge_txt = fa(f"{category}  •  {to_fa_nums(slide_num)}/{to_fa_nums(total_slides)}")
    c_box = draw.textbbox((0, 0), badge_txt, font=font_cat)
    cw = c_box[2] - c_box[0]
    pill_w = cw + 56
    pill_h = 56
    px = W - margin - pill_w
    py = 44
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=28, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((px + 28, py + 8), badge_txt, font=font_cat, fill=accent)


def build_ig_carousel(story: dict, date_str: str, out_dir: str, prefix: str = "fulloption_carousel_1") -> list[str]:
    """Build 1080x1350 (4:5) multi-slide Instagram carousel (cover + key points + outro)."""
    W, H = 1080, 1350
    margin = 60
    accent = category_color(story["category"])
    points = _split_key_points(story.get("summary", ""), max_points=3)
    total_slides = 3 if points else 2
    out_paths = []

    # --- Slide 1: Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (920, 160), 280, accent, alpha=45)
    img1 = add_glow_circle(img1, (160, 1200), 260, ACCENT_CYAN, alpha=35)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, story["category"], 1, total_slides, accent)

    hero_box = (margin, 132, W - margin, 710)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img1, hero_img, hero_box, radius=28)
        d1.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        d1.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)
        f_mid = load_font("Vazirmatn-ExtraBold.ttf", 64)
        mid_txt = fa("فول‌آپشن")
        mb = d1.textbbox((0, 0), mid_txt, font=f_mid)
        d1.text(((W - (mb[2] - mb[0])) // 2, 375), mid_txt, font=f_mid, fill=(45, 58, 86))

    d1.rounded_rectangle([W - margin - 140, 748, W - margin, 758], radius=5, fill=accent)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 50)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, d1, max_lines=3)
    y = 782
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=font_title)
        d1.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 82

    # Swipe CTA bar
    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=accent, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    swipe_txt = fa("برای دیدن نکات کلیدی ورق بزنید  ←")
    sb = d1.textbbox((0, 0), swipe_txt, font=f_swipe)
    d1.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slide 2: Key Points ---
    if points:
        img2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img2, step=54, color=(18, 26, 44))
        img2 = add_glow_circle(img2, (160, 220), 260, accent, alpha=40)
        img2 = add_glow_circle(img2, (920, 1140), 260, ACCENT_CYAN, alpha=35)
        d2 = ImageDraw.Draw(img2)
        _draw_carousel_header(img2, d2, story["category"], 2, total_slides, accent)

        f_sec = load_font("Vazirmatn-ExtraBold.ttf", 44)
        sec_txt = fa("نکات کلیدی این خبر")
        sec_b = d2.textbbox((0, 0), sec_txt, font=f_sec)
        d2.text((W - margin - (sec_b[2] - sec_b[0]), 148), sec_txt, font=f_sec, fill=TEXT_WHITE)
        d2.rounded_rectangle([W - margin - 140, 226, W - margin, 234], radius=4, fill=accent)

        f_pt = load_font("Vazirmatn-Regular.ttf", 34)
        f_num = load_font("Vazirmatn-ExtraBold.ttf", 36)
        card_y = 276
        card_h = 260
        for i, pt in enumerate(points, start=1):
            d2.rounded_rectangle([margin, card_y, W - margin, card_y + card_h], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
            # Number badge on right
            bx1, by1 = W - margin - 86, card_y + 28
            d2.rounded_rectangle([bx1, by1, bx1 + 58, by1 + 58], radius=16, fill=accent)
            num_txt = to_fa_nums(i)
            nb = d2.textbbox((0, 0), num_txt, font=f_num)
            d2.text((bx1 + (58 - (nb[2] - nb[0])) // 2, by1 + 4), num_txt, font=f_num, fill=BG_DARK)

            pt_lines = wrap_fa_lines(pt, f_pt, W - 2 * margin - 130, d2, max_lines=3)
            py = card_y + 30
            for line in pt_lines:
                shaped = fa(line)
                lb = d2.textbbox((0, 0), shaped, font=f_pt)
                d2.text((W - margin - 110 - (lb[2] - lb[0]), py), shaped, font=f_pt, fill=TEXT_WHITE)
                py += 58
            card_y += card_h + 28

        d2.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d2.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_CYAN)

        p2 = os.path.join(out_dir, f"{prefix}_slide_2.jpg")
        img2.save(p2, quality=95)
        out_paths.append(p2)

    # --- Final Slide: Outro / CTA ---
    img3 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img3, step=54, color=(18, 26, 44))
    img3 = add_glow_circle(img3, (W // 2, H // 2 - 60), 360, accent, alpha=45)
    d3 = ImageDraw.Draw(img3)
    _draw_carousel_header(img3, d3, story["category"], total_slides, total_slides, accent)

    d3.rounded_rectangle([margin, 280, W - margin, 1020], radius=32, fill=BG_CARD, outline=accent, width=3)
    f_outro_h = load_font("Vazirmatn-ExtraBold.ttf", 54)
    oh_txt = fa("فول‌آپشن | دنیای فناوری و خودرو")
    oh_b = d3.textbbox((0, 0), oh_txt, font=f_outro_h)
    d3.text(((W - (oh_b[2] - oh_b[0])) // 2, 370), oh_txt, font=f_outro_h, fill=TEXT_WHITE)

    f_outro_sub = load_font("Vazirmatn-Bold.ttf", 36)
    cta_items = [
        "این پست رو ذخیره کن تا گمش نکنی",
        "برای دوستای تکنولوژی‌بازت بفرست",
        "نظرت رو توی کامنت‌ها برامون بنویس",
    ]
    cy = 510
    for item in cta_items:
        it_txt = fa(f"•  {item}")
        ib = d3.textbbox((0, 0), it_txt, font=f_outro_sub)
        d3.text(((W - (ib[2] - ib[0])) // 2, cy), it_txt, font=f_outro_sub, fill=ACCENT_GOLD)
        cy += 92

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    h_txt = "@FULLOPTION.TECH"
    hb = d3.textbbox((0, 0), h_txt, font=f_handle)
    d3.text(((W - (hb[2] - hb[0])) // 2, 860), h_txt, font=f_handle, fill=ACCENT_CYAN)

    f_date = load_font("Vazirmatn-Regular.ttf", 26)
    d_txt = fa(f"منبع: {story['source']}  |  {date_str}")
    db = d3.textbbox((0, 0), d_txt, font=f_date)
    d3.text(((W - (db[2] - db[0])) // 2, 1215), d_txt, font=f_date, fill=TEXT_MUTED)

    p3 = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img3.save(p3, quality=95)
    out_paths.append(p3)

    return out_paths


def build_daily_roundup_carousel(stories: list[dict], date_str: str, out_dir: str, prefix: str = "fulloption_roundup") -> list[str]:
    """Build a 4:5 'Top 3 News Today' roundup carousel (cover + 3 story slides + outro)."""
    top_stories = stories[:3]
    if not top_stories:
        return []
    W, H = 1080, 1350
    margin = 60
    total_slides = len(top_stories) + 2
    out_paths = []

    # --- Slide 1: Roundup Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (900, 200), 320, ACCENT_GOLD, alpha=45)
    img1 = add_glow_circle(img1, (180, 1150), 280, ACCENT_CYAN, alpha=40)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, "جمع‌بندی روز", 1, total_slides, ACCENT_GOLD)

    d1.rounded_rectangle([margin, 210, W - margin, 1080], radius=32, fill=BG_CARD, outline=ACCENT_GOLD, width=3)
    f_big = load_font("Vazirmatn-ExtraBold.ttf", 62)
    title_lines = wrap_fa_lines("۳ خبر مهم امروز در دنیای فناوری و خودرو", f_big, W - 2 * margin - 80, d1, max_lines=3)
    y = 320
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=f_big)
        d1.text(((W - (lb[2] - lb[0])) // 2, y), shaped, font=f_big, fill=TEXT_WHITE)
        y += 96

    f_sub = load_font("Vazirmatn-Bold.ttf", 34)
    sub_txt = fa(f"چکیده‌ای سریع برای اینکه از هیچ خبری جا نمونی  •  {date_str}")
    sb = d1.textbbox((0, 0), sub_txt, font=f_sub)
    d1.text(((W - (sb[2] - sb[0])) // 2, 710), sub_txt, font=f_sub, fill=ACCENT_CYAN)

    # Preview chips of categories
    f_chip = load_font("Vazirmatn-Bold.ttf", 28)
    chip_y = 830
    for idx, st in enumerate(top_stories, start=1):
        c_txt = fa(f"{to_fa_nums(idx)}. {st['category']} — {st['source']}")
        cb = d1.textbbox((0, 0), c_txt, font=f_chip)
        d1.text(((W - (cb[2] - cb[0])) // 2, chip_y), c_txt, font=f_chip, fill=TEXT_MUTED)
        chip_y += 52

    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=ACCENT_GOLD, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    sw_txt = fa("برای دیدن خبرها ورق بزنید  ←")
    swb = d1.textbbox((0, 0), sw_txt, font=f_swipe)
    d1.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slides 2..N: Each Top Story ---
    for idx, st in enumerate(top_stories, start=1):
        accent = category_color(st["category"])
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
        img = add_glow_circle(img, (920, 160), 260, accent, alpha=45)
        d = ImageDraw.Draw(img)
        _draw_carousel_header(img, d, st["category"], idx + 1, total_slides, accent)

        hero_box = (margin, 132, W - margin, 650)
        hero_img = st.get("hero_img") or fetch_image(st.get("img_url", ""))
        if hero_img is not None:
            paste_hero_cover(img, hero_img, hero_box, radius=28)
            d.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
        else:
            d.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)

        d.rounded_rectangle([W - margin - 130, 686, W - margin, 696], radius=5, fill=accent)
        f_t = load_font("Vazirmatn-ExtraBold.ttf", 46)
        t_lines = wrap_fa_lines(st["title"], f_t, W - 2 * margin, d, max_lines=3)
        ty = 716
        for line in t_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_t)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_t, fill=TEXT_WHITE)
            ty += 76

        f_b = load_font("Vazirmatn-Regular.ttf", 32)
        s_lines = wrap_fa_lines(st["summary"], f_b, W - 2 * margin, d, max_lines=3)
        ty += 16
        for line in s_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_b)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_b, fill=TEXT_MUTED)
            ty += 52

        d.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_CYAN)

        p_slide = os.path.join(out_dir, f"{prefix}_slide_{idx + 1}.jpg")
        img.save(p_slide, quality=95)
        out_paths.append(p_slide)

    # --- Final Slide: Roundup Outro ---
    img_end = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img_end, step=54, color=(18, 26, 44))
    img_end = add_glow_circle(img_end, (W // 2, H // 2 - 40), 340, ACCENT_CYAN, alpha=45)
    d_end = ImageDraw.Draw(img_end)
    _draw_carousel_header(img_end, d_end, "جمع‌بندی روز", total_slides, total_slides, ACCENT_GOLD)

    d_end.rounded_rectangle([margin, 300, W - margin, 1000], radius=32, fill=BG_CARD, outline=ACCENT_CYAN, width=3)
    f_eh = load_font("Vazirmatn-ExtraBold.ttf", 52)
    eh_txt = fa("کدوم خبر برات جذاب‌تر بود؟")
    ehb = d_end.textbbox((0, 0), eh_txt, font=f_eh)
    d_end.text(((W - (ehb[2] - ehb[0])) // 2, 410), eh_txt, font=f_eh, fill=TEXT_WHITE)

    f_es = load_font("Vazirmatn-Bold.ttf", 36)
    es_txt = fa("شماره‌اش رو توی کامنت‌ها بنویس  •  ذخیره و ارسال یادت نره")
    esb = d_end.textbbox((0, 0), es_txt, font=f_es)
    d_end.text(((W - (esb[2] - esb[0])) // 2, 560), es_txt, font=f_es, fill=ACCENT_GOLD)

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    hb = d_end.textbbox((0, 0), "@FULLOPTION.TECH", font=f_handle)
    d_end.text(((W - (hb[2] - hb[0])) // 2, 760), "@FULLOPTION.TECH", font=f_handle, fill=ACCENT_CYAN)

    p_end = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img_end.save(p_end, quality=95)
    out_paths.append(p_end)

    return out_paths


def build_ig_reel_video(
    story: dict,
    date_str: str,
    out_path: str,
    audio_path: str = "",
):
    """Build 1080x1920 (9:16) 12s animated-slide Reel MP4 using imageio-ffmpeg."""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    W, H = 1080, 1920
    accent = category_color(story["category"])
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))

    with tempfile.TemporaryDirectory() as tmpdir:
        f1 = os.path.join(tmpdir, "slide1.png")
        f2 = os.path.join(tmpdir, "slide2.png")
        f3 = os.path.join(tmpdir, "slide3.png")

        # Slide 1 (0-4s): Branded Reel Cover with hero image & headline
        build_ig_reel_cover(
            title=story["title"],
            subtitle=f"{story['source']}  •  {date_str}",
            category=story["category"],
            out_path=f1,
            hero_img=hero_img,
        )

        # Slide 2 (4-9s): Summary + Hero visual
        s2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s2, step=54, color=(18, 26, 44))
        s2 = add_glow_circle(s2, (540, 520), 340, accent, alpha=50)
        d2 = ImageDraw.Draw(s2)
        margin = 76
        paste_mini_logo(s2, (margin, 240), size=60)
        d2.text((margin + 76, 252), "@FULLOPTION.TECH", font=load_font("Vazirmatn-Bold.ttf", 28), fill=ACCENT_CYAN)
        if hero_img is not None:
            paste_hero_cover(s2, hero_img, (margin, 360, W - margin, 860), radius=30)
            d2.rounded_rectangle([margin, 360, W - margin, 860], radius=30, outline=accent, width=2)
        font_sum = load_font("Vazirmatn-Medium.ttf", 40)
        y = 930
        for line in wrap_fa_lines(story["summary"], font_sum, W - 2 * margin, d2, max_lines=5):
            shaped = fa(line)
            lb = d2.textbbox((0, 0), shaped, font=font_sum)
            d2.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_sum, fill=TEXT_WHITE)
            y += 72
        s2.save(f2)

        # Slide 3 (9-12s): Outro CTA with FO logo
        s3 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s3, step=54, color=(18, 26, 44))
        s3 = add_glow_circle(s3, (540, 820), 360, ACCENT_CYAN, alpha=55)
        d3 = ImageDraw.Draw(s3)
        fo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
        if os.path.exists(fo_path):
            fo_size = 280
            fo_img = Image.open(fo_path).convert("RGBA").resize((fo_size, fo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (fo_size, fo_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, fo_size, fo_size), fill=255)
            vx, vy = (W - fo_size) // 2, 620
            s3.paste(fo_img.convert("RGB"), (vx, vy), mask)
            d3.ellipse([vx - 5, vy - 5, vx + fo_size + 5, vy + fo_size + 5], outline=accent, width=4)
        d3.rounded_rectangle([160, 980, W - 160, 1080], radius=50, fill=(24, 34, 56), outline=accent, width=3)
        cta = fa("سیو کن و بفرست برای رفیقت ⚡")
        f_cta = load_font("Vazirmatn-ExtraBold.ttf", 38)
        cb = d3.textbbox((0, 0), cta, font=f_cta)
        d3.text(((W - (cb[2] - cb[0])) // 2, 1005), cta, font=f_cta, fill=TEXT_WHITE)
        f_at = load_font("Vazirmatn-Bold.ttf", 34)
        ab = d3.textbbox((0, 0), "@FULLOPTION.TECH", font=f_at)
        d3.text(((W - (ab[2] - ab[0])) // 2, 1130), "@FULLOPTION.TECH", font=f_at, fill=ACCENT_CYAN)
        s3.save(f3)

        cmd = [
            ffmpeg_exe, "-y",
            "-loop", "1", "-t", "4", "-i", f1,
            "-loop", "1", "-t", "5", "-i", f2,
            "-loop", "1", "-t", "3", "-i", f3,
        ]
        has_audio = bool(audio_path and os.path.exists(audio_path))
        if has_audio:
            cmd += ["-stream_loop", "-1", "-i", audio_path]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]

        filter_complex = (
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]"
        )
        cmd += [
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "3:a",
            "-t", "12",
            "-c:v", "libx264", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
        if has_audio:
            cmd += ["-af", "afade=t=out:st=10:d=2"]
        cmd += [out_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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
    cropped = ImageEnhance.Contrast(cropped).enhance(1.08)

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
    img = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img, step=54, color=(18, 26, 44))
    img = add_glow_circle(img, (920, 160), 280, accent, alpha=45)
    img = add_glow_circle(img, (160, 1200), 260, ACCENT_CYAN, alpha=35)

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

    # Headline (Right-aligned Persian)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 46)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, draw, max_lines=3)
    y = 716
    for line in title_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_title)
        lw = lb[2] - lb[0]
        draw.text((W - margin - lw, y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 76

    # Summary (Right-aligned Persian)
    font_body = load_font("Vazirmatn-Regular.ttf", 32)
    summary_lines = wrap_fa_lines(story["summary"], font_body, W - 2 * margin, draw, max_lines=3)
    y += 16
    for line in summary_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_body)
        lw = lb[2] - lb[0]
        draw.text((W - margin - lw, y), shaped, font=font_body, fill=TEXT_MUTED)
        y += 52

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


def _split_key_points(summary: str, max_points: int = 3) -> list[str]:
    """Split summary text into concise key points for carousel slides."""
    raw = (summary or "").strip()
    if not raw:
        return []
    parts = [p.strip(" .،؛") for p in re.split(r"[.!؟\n]+|،\s+(?=[آ-ی])", raw) if p.strip(" .،؛")]
    if len(parts) <= 1:
        return [raw]
    return parts[:max_points]


def _draw_carousel_header(img: Image.Image, draw: ImageDraw.ImageDraw, category: str, slide_num: int, total_slides: int, accent: tuple):
    W = img.width
    margin = 60
    has_logo = paste_mini_logo(img, (margin, 44), size=58)
    font_brand_sm = load_font("Vazirmatn-Bold.ttf", 30)
    handle_x = margin + (74 if has_logo else 0)
    draw.text((handle_x, 54), "@FULLOPTION.TECH", font=font_brand_sm, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    badge_txt = fa(f"{category}  •  {to_fa_nums(slide_num)}/{to_fa_nums(total_slides)}")
    c_box = draw.textbbox((0, 0), badge_txt, font=font_cat)
    cw = c_box[2] - c_box[0]
    pill_w = cw + 56
    pill_h = 56
    px = W - margin - pill_w
    py = 44
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=28, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((px + 28, py + 8), badge_txt, font=font_cat, fill=accent)


def build_ig_carousel(story: dict, date_str: str, out_dir: str, prefix: str = "fulloption_carousel_1") -> list[str]:
    """Build 1080x1350 (4:5) multi-slide Instagram carousel (cover + key points + outro)."""
    W, H = 1080, 1350
    margin = 60
    accent = category_color(story["category"])
    points = _split_key_points(story.get("summary", ""), max_points=3)
    total_slides = 3 if points else 2
    out_paths = []

    # --- Slide 1: Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (920, 160), 280, accent, alpha=45)
    img1 = add_glow_circle(img1, (160, 1200), 260, ACCENT_CYAN, alpha=35)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, story["category"], 1, total_slides, accent)

    hero_box = (margin, 132, W - margin, 710)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img1, hero_img, hero_box, radius=28)
        d1.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        d1.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)
        f_mid = load_font("Vazirmatn-ExtraBold.ttf", 64)
        mid_txt = fa("فول‌آپشن")
        mb = d1.textbbox((0, 0), mid_txt, font=f_mid)
        d1.text(((W - (mb[2] - mb[0])) // 2, 375), mid_txt, font=f_mid, fill=(45, 58, 86))

    d1.rounded_rectangle([W - margin - 140, 748, W - margin, 758], radius=5, fill=accent)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 50)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, d1, max_lines=3)
    y = 782
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=font_title)
        d1.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 82

    # Swipe CTA bar
    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=accent, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    swipe_txt = fa("برای دیدن نکات کلیدی ورق بزنید  ←")
    sb = d1.textbbox((0, 0), swipe_txt, font=f_swipe)
    d1.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slide 2: Key Points ---
    if points:
        img2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img2, step=54, color=(18, 26, 44))
        img2 = add_glow_circle(img2, (160, 220), 260, accent, alpha=40)
        img2 = add_glow_circle(img2, (920, 1140), 260, ACCENT_CYAN, alpha=35)
        d2 = ImageDraw.Draw(img2)
        _draw_carousel_header(img2, d2, story["category"], 2, total_slides, accent)

        f_sec = load_font("Vazirmatn-ExtraBold.ttf", 44)
        sec_txt = fa("نکات کلیدی این خبر")
        sec_b = d2.textbbox((0, 0), sec_txt, font=f_sec)
        d2.text((W - margin - (sec_b[2] - sec_b[0]), 148), sec_txt, font=f_sec, fill=TEXT_WHITE)
        d2.rounded_rectangle([W - margin - 140, 226, W - margin, 234], radius=4, fill=accent)

        f_pt = load_font("Vazirmatn-Regular.ttf", 34)
        f_num = load_font("Vazirmatn-ExtraBold.ttf", 36)
        card_y = 276
        card_h = 260
        for i, pt in enumerate(points, start=1):
            d2.rounded_rectangle([margin, card_y, W - margin, card_y + card_h], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
            # Number badge on right
            bx1, by1 = W - margin - 86, card_y + 28
            d2.rounded_rectangle([bx1, by1, bx1 + 58, by1 + 58], radius=16, fill=accent)
            num_txt = to_fa_nums(i)
            nb = d2.textbbox((0, 0), num_txt, font=f_num)
            d2.text((bx1 + (58 - (nb[2] - nb[0])) // 2, by1 + 4), num_txt, font=f_num, fill=BG_DARK)

            pt_lines = wrap_fa_lines(pt, f_pt, W - 2 * margin - 130, d2, max_lines=3)
            py = card_y + 30
            for line in pt_lines:
                shaped = fa(line)
                lb = d2.textbbox((0, 0), shaped, font=f_pt)
                d2.text((W - margin - 110 - (lb[2] - lb[0]), py), shaped, font=f_pt, fill=TEXT_WHITE)
                py += 58
            card_y += card_h + 28

        d2.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d2.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_CYAN)

        p2 = os.path.join(out_dir, f"{prefix}_slide_2.jpg")
        img2.save(p2, quality=95)
        out_paths.append(p2)

    # --- Final Slide: Outro / CTA ---
    img3 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img3, step=54, color=(18, 26, 44))
    img3 = add_glow_circle(img3, (W // 2, H // 2 - 60), 360, accent, alpha=45)
    d3 = ImageDraw.Draw(img3)
    _draw_carousel_header(img3, d3, story["category"], total_slides, total_slides, accent)

    d3.rounded_rectangle([margin, 280, W - margin, 1020], radius=32, fill=BG_CARD, outline=accent, width=3)
    f_outro_h = load_font("Vazirmatn-ExtraBold.ttf", 54)
    oh_txt = fa("فول‌آپشن | دنیای فناوری و خودرو")
    oh_b = d3.textbbox((0, 0), oh_txt, font=f_outro_h)
    d3.text(((W - (oh_b[2] - oh_b[0])) // 2, 370), oh_txt, font=f_outro_h, fill=TEXT_WHITE)

    f_outro_sub = load_font("Vazirmatn-Bold.ttf", 36)
    cta_items = [
        "این پست رو ذخیره کن تا گمش نکنی",
        "برای دوستای تکنولوژی‌بازت بفرست",
        "نظرت رو توی کامنت‌ها برامون بنویس",
    ]
    cy = 510
    for item in cta_items:
        it_txt = fa(f"•  {item}")
        ib = d3.textbbox((0, 0), it_txt, font=f_outro_sub)
        d3.text(((W - (ib[2] - ib[0])) // 2, cy), it_txt, font=f_outro_sub, fill=ACCENT_GOLD)
        cy += 92

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    h_txt = "@FULLOPTION.TECH"
    hb = d3.textbbox((0, 0), h_txt, font=f_handle)
    d3.text(((W - (hb[2] - hb[0])) // 2, 860), h_txt, font=f_handle, fill=ACCENT_CYAN)

    f_date = load_font("Vazirmatn-Regular.ttf", 26)
    d_txt = fa(f"منبع: {story['source']}  |  {date_str}")
    db = d3.textbbox((0, 0), d_txt, font=f_date)
    d3.text(((W - (db[2] - db[0])) // 2, 1215), d_txt, font=f_date, fill=TEXT_MUTED)

    p3 = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img3.save(p3, quality=95)
    out_paths.append(p3)

    return out_paths


def build_daily_roundup_carousel(stories: list[dict], date_str: str, out_dir: str, prefix: str = "fulloption_roundup") -> list[str]:
    """Build a 4:5 'Top 3 News Today' roundup carousel (cover + 3 story slides + outro)."""
    top_stories = stories[:3]
    if not top_stories:
        return []
    W, H = 1080, 1350
    margin = 60
    total_slides = len(top_stories) + 2
    out_paths = []

    # --- Slide 1: Roundup Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (900, 200), 320, ACCENT_GOLD, alpha=45)
    img1 = add_glow_circle(img1, (180, 1150), 280, ACCENT_CYAN, alpha=40)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, "جمع‌بندی روز", 1, total_slides, ACCENT_GOLD)

    d1.rounded_rectangle([margin, 210, W - margin, 1080], radius=32, fill=BG_CARD, outline=ACCENT_GOLD, width=3)
    f_big = load_font("Vazirmatn-ExtraBold.ttf", 62)
    title_lines = wrap_fa_lines("۳ خبر مهم امروز در دنیای فناوری و خودرو", f_big, W - 2 * margin - 80, d1, max_lines=3)
    y = 320
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=f_big)
        d1.text(((W - (lb[2] - lb[0])) // 2, y), shaped, font=f_big, fill=TEXT_WHITE)
        y += 96

    f_sub = load_font("Vazirmatn-Bold.ttf", 34)
    sub_txt = fa(f"چکیده‌ای سریع برای اینکه از هیچ خبری جا نمونی  •  {date_str}")
    sb = d1.textbbox((0, 0), sub_txt, font=f_sub)
    d1.text(((W - (sb[2] - sb[0])) // 2, 710), sub_txt, font=f_sub, fill=ACCENT_CYAN)

    # Preview chips of categories
    f_chip = load_font("Vazirmatn-Bold.ttf", 28)
    chip_y = 830
    for idx, st in enumerate(top_stories, start=1):
        c_txt = fa(f"{to_fa_nums(idx)}. {st['category']} — {st['source']}")
        cb = d1.textbbox((0, 0), c_txt, font=f_chip)
        d1.text(((W - (cb[2] - cb[0])) // 2, chip_y), c_txt, font=f_chip, fill=TEXT_MUTED)
        chip_y += 52

    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=ACCENT_GOLD, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    sw_txt = fa("برای دیدن خبرها ورق بزنید  ←")
    swb = d1.textbbox((0, 0), sw_txt, font=f_swipe)
    d1.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slides 2..N: Each Top Story ---
    for idx, st in enumerate(top_stories, start=1):
        accent = category_color(st["category"])
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
        img = add_glow_circle(img, (920, 160), 260, accent, alpha=45)
        d = ImageDraw.Draw(img)
        _draw_carousel_header(img, d, st["category"], idx + 1, total_slides, accent)

        hero_box = (margin, 132, W - margin, 650)
        hero_img = st.get("hero_img") or fetch_image(st.get("img_url", ""))
        if hero_img is not None:
            paste_hero_cover(img, hero_img, hero_box, radius=28)
            d.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
        else:
            d.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)

        d.rounded_rectangle([W - margin - 130, 686, W - margin, 696], radius=5, fill=accent)
        f_t = load_font("Vazirmatn-ExtraBold.ttf", 46)
        t_lines = wrap_fa_lines(st["title"], f_t, W - 2 * margin, d, max_lines=3)
        ty = 716
        for line in t_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_t)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_t, fill=TEXT_WHITE)
            ty += 76

        f_b = load_font("Vazirmatn-Regular.ttf", 32)
        s_lines = wrap_fa_lines(st["summary"], f_b, W - 2 * margin, d, max_lines=3)
        ty += 16
        for line in s_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_b)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_b, fill=TEXT_MUTED)
            ty += 52

        d.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_CYAN)

        p_slide = os.path.join(out_dir, f"{prefix}_slide_{idx + 1}.jpg")
        img.save(p_slide, quality=95)
        out_paths.append(p_slide)

    # --- Final Slide: Roundup Outro ---
    img_end = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img_end, step=54, color=(18, 26, 44))
    img_end = add_glow_circle(img_end, (W // 2, H // 2 - 40), 340, ACCENT_CYAN, alpha=45)
    d_end = ImageDraw.Draw(img_end)
    _draw_carousel_header(img_end, d_end, "جمع‌بندی روز", total_slides, total_slides, ACCENT_GOLD)

    d_end.rounded_rectangle([margin, 300, W - margin, 1000], radius=32, fill=BG_CARD, outline=ACCENT_CYAN, width=3)
    f_eh = load_font("Vazirmatn-ExtraBold.ttf", 52)
    eh_txt = fa("کدوم خبر برات جذاب‌تر بود؟")
    ehb = d_end.textbbox((0, 0), eh_txt, font=f_eh)
    d_end.text(((W - (ehb[2] - ehb[0])) // 2, 410), eh_txt, font=f_eh, fill=TEXT_WHITE)

    f_es = load_font("Vazirmatn-Bold.ttf", 36)
    es_txt = fa("شماره‌اش رو توی کامنت‌ها بنویس  •  ذخیره و ارسال یادت نره")
    esb = d_end.textbbox((0, 0), es_txt, font=f_es)
    d_end.text(((W - (esb[2] - esb[0])) // 2, 560), es_txt, font=f_es, fill=ACCENT_GOLD)

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    hb = d_end.textbbox((0, 0), "@FULLOPTION.TECH", font=f_handle)
    d_end.text(((W - (hb[2] - hb[0])) // 2, 760), "@FULLOPTION.TECH", font=f_handle, fill=ACCENT_CYAN)

    p_end = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img_end.save(p_end, quality=95)
    out_paths.append(p_end)

    return out_paths


def build_ig_reel_video(
    story: dict,
    date_str: str,
    out_path: str,
    audio_path: str = "",
):
    """Build 1080x1920 (9:16) 12s animated-slide Reel MP4 using imageio-ffmpeg."""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    W, H = 1080, 1920
    accent = category_color(story["category"])
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))

    with tempfile.TemporaryDirectory() as tmpdir:
        f1 = os.path.join(tmpdir, "slide1.png")
        f2 = os.path.join(tmpdir, "slide2.png")
        f3 = os.path.join(tmpdir, "slide3.png")

        # Slide 1 (0-4s): Branded Reel Cover with hero image & headline
        build_ig_reel_cover(
            title=story["title"],
            subtitle=f"{story['source']}  •  {date_str}",
            category=story["category"],
            out_path=f1,
            hero_img=hero_img,
        )

        # Slide 2 (4-9s): Summary + Hero visual
        s2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s2, step=54, color=(18, 26, 44))
        s2 = add_glow_circle(s2, (540, 520), 340, accent, alpha=50)
        d2 = ImageDraw.Draw(s2)
        margin = 76
        paste_mini_logo(s2, (margin, 240), size=60)
        d2.text((margin + 76, 252), "@FULLOPTION.TECH", font=load_font("Vazirmatn-Bold.ttf", 28), fill=ACCENT_CYAN)
        if hero_img is not None:
            paste_hero_cover(s2, hero_img, (margin, 360, W - margin, 860), radius=30)
            d2.rounded_rectangle([margin, 360, W - margin, 860], radius=30, outline=accent, width=2)
        font_sum = load_font("Vazirmatn-Medium.ttf", 40)
        y = 930
        for line in wrap_fa_lines(story["summary"], font_sum, W - 2 * margin, d2, max_lines=5):
            shaped = fa(line)
            lb = d2.textbbox((0, 0), shaped, font=font_sum)
            d2.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_sum, fill=TEXT_WHITE)
            y += 72
        s2.save(f2)

        # Slide 3 (9-12s): Outro CTA with FO logo
        s3 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s3, step=54, color=(18, 26, 44))
        s3 = add_glow_circle(s3, (540, 820), 360, ACCENT_CYAN, alpha=55)
        d3 = ImageDraw.Draw(s3)
        fo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
        if os.path.exists(fo_path):
            fo_size = 280
            fo_img = Image.open(fo_path).convert("RGBA").resize((fo_size, fo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (fo_size, fo_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, fo_size, fo_size), fill=255)
            vx, vy = (W - fo_size) // 2, 620
            s3.paste(fo_img.convert("RGB"), (vx, vy), mask)
            d3.ellipse([vx - 5, vy - 5, vx + fo_size + 5, vy + fo_size + 5], outline=accent, width=4)
        d3.rounded_rectangle([160, 980, W - 160, 1080], radius=50, fill=(24, 34, 56), outline=accent, width=3)
        cta = fa("سیو کن و بفرست برای رفیقت ⚡")
        f_cta = load_font("Vazirmatn-ExtraBold.ttf", 38)
        cb = d3.textbbox((0, 0), cta, font=f_cta)
        d3.text(((W - (cb[2] - cb[0])) // 2, 1005), cta, font=f_cta, fill=TEXT_WHITE)
        f_at = load_font("Vazirmatn-Bold.ttf", 34)
        ab = d3.textbbox((0, 0), "@FULLOPTION.TECH", font=f_at)
        d3.text(((W - (ab[2] - ab[0])) // 2, 1130), "@FULLOPTION.TECH", font=f_at, fill=ACCENT_CYAN)
        s3.save(f3)

        cmd = [
            ffmpeg_exe, "-y",
            "-loop", "1", "-t", "4", "-i", f1,
            "-loop", "1", "-t", "5", "-i", f2,
            "-loop", "1", "-t", "3", "-i", f3,
        ]
        has_audio = bool(audio_path and os.path.exists(audio_path))
        if has_audio:
            cmd += ["-stream_loop", "-1", "-i", audio_path]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]

        filter_complex = (
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]"
        )
        cmd += [
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "3:a",
            "-t", "12",
            "-c:v", "libx264", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
        if has_audio:
            cmd += ["-af", "afade=t=out:st=10:d=2"]
        cmd += [out_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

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
    sum_lines = wrap_fa_lines(story["summary"], font_body, W - 2 * margin, draw, max_lines=3)
    y += 20
    for line in sum_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_body)
        draw.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_body, fill=TEXT_MUTED)
        y += 56

    # Sticker Safe Zone box at bottom (above Instagram reply bar)
    st_y1, st_y2 = 1490, 1660
    draw.rounded_rectangle([margin + 40, st_y1, W - margin - 40, st_y2], radius=28, fill=(20, 28, 46), outline=accent, width=2)
    font_st = load_font("Vazirmatn-Bold.ttf", 30)
    st_txt = fa("جای استیکر نظرسنجی / ری‌اکشن اینستاگرام")
    sb = draw.textbbox((0, 0), st_txt, font=font_st)
    draw.text(((W - (sb[2] - sb[0])) // 2, st_y1 + 62), st_txt, font=font_st, fill=ACCENT_GOLD)

    img.save(out_path, quality=95)
    return out_path


def _split_key_points(summary: str, max_points: int = 3) -> list[str]:
    """Split summary text into concise key points for carousel slides."""
    raw = (summary or "").strip()
    if not raw:
        return []
    parts = [p.strip(" .،؛") for p in re.split(r"[.!؟\n]+|،\s+(?=[آ-ی])", raw) if p.strip(" .،؛")]
    if len(parts) <= 1:
        return [raw]
    return parts[:max_points]


def _draw_carousel_header(img: Image.Image, draw: ImageDraw.ImageDraw, category: str, slide_num: int, total_slides: int, accent: tuple):
    W = img.width
    margin = 60
    has_logo = paste_mini_logo(img, (margin, 44), size=58)
    font_brand_sm = load_font("Vazirmatn-Bold.ttf", 30)
    handle_x = margin + (74 if has_logo else 0)
    draw.text((handle_x, 54), "@FULLOPTION.TECH", font=font_brand_sm, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    badge_txt = fa(f"{category}  •  {to_fa_nums(slide_num)}/{to_fa_nums(total_slides)}")
    c_box = draw.textbbox((0, 0), badge_txt, font=font_cat)
    cw = c_box[2] - c_box[0]
    pill_w = cw + 56
    pill_h = 56
    px = W - margin - pill_w
    py = 44
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=28, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((px + 28, py + 8), badge_txt, font=font_cat, fill=accent)


def build_ig_carousel(story: dict, date_str: str, out_dir: str, prefix: str = "fulloption_carousel_1") -> list[str]:
    """Build 1080x1350 (4:5) multi-slide Instagram carousel (cover + key points + outro)."""
    W, H = 1080, 1350
    margin = 60
    accent = category_color(story["category"])
    points = _split_key_points(story.get("summary", ""), max_points=3)
    total_slides = 3 if points else 2
    out_paths = []

    # --- Slide 1: Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (920, 160), 280, accent, alpha=45)
    img1 = add_glow_circle(img1, (160, 1200), 260, ACCENT_CYAN, alpha=35)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, story["category"], 1, total_slides, accent)

    hero_box = (margin, 132, W - margin, 710)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img1, hero_img, hero_box, radius=28)
        d1.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        d1.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)
        f_mid = load_font("Vazirmatn-ExtraBold.ttf", 64)
        mid_txt = fa("فول‌آپشن")
        mb = d1.textbbox((0, 0), mid_txt, font=f_mid)
        d1.text(((W - (mb[2] - mb[0])) // 2, 375), mid_txt, font=f_mid, fill=(45, 58, 86))

    d1.rounded_rectangle([W - margin - 140, 748, W - margin, 758], radius=5, fill=accent)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 50)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, d1, max_lines=3)
    y = 782
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=font_title)
        d1.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 82

    # Swipe CTA bar
    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=accent, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    swipe_txt = fa("برای دیدن نکات کلیدی ورق بزنید  ←")
    sb = d1.textbbox((0, 0), swipe_txt, font=f_swipe)
    d1.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slide 2: Key Points ---
    if points:
        img2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img2, step=54, color=(18, 26, 44))
        img2 = add_glow_circle(img2, (160, 220), 260, accent, alpha=40)
        img2 = add_glow_circle(img2, (920, 1140), 260, ACCENT_CYAN, alpha=35)
        d2 = ImageDraw.Draw(img2)
        _draw_carousel_header(img2, d2, story["category"], 2, total_slides, accent)

        f_sec = load_font("Vazirmatn-ExtraBold.ttf", 44)
        sec_txt = fa("نکات کلیدی این خبر")
        sec_b = d2.textbbox((0, 0), sec_txt, font=f_sec)
        d2.text((W - margin - (sec_b[2] - sec_b[0]), 148), sec_txt, font=f_sec, fill=TEXT_WHITE)
        d2.rounded_rectangle([W - margin - 140, 226, W - margin, 234], radius=4, fill=accent)

        f_pt = load_font("Vazirmatn-Regular.ttf", 34)
        f_num = load_font("Vazirmatn-ExtraBold.ttf", 36)
        card_y = 276
        card_h = 260
        for i, pt in enumerate(points, start=1):
            d2.rounded_rectangle([margin, card_y, W - margin, card_y + card_h], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
            # Number badge on right
            bx1, by1 = W - margin - 86, card_y + 28
            d2.rounded_rectangle([bx1, by1, bx1 + 58, by1 + 58], radius=16, fill=accent)
            num_txt = to_fa_nums(i)
            nb = d2.textbbox((0, 0), num_txt, font=f_num)
            d2.text((bx1 + (58 - (nb[2] - nb[0])) // 2, by1 + 4), num_txt, font=f_num, fill=BG_DARK)

            pt_lines = wrap_fa_lines(pt, f_pt, W - 2 * margin - 130, d2, max_lines=3)
            py = card_y + 30
            for line in pt_lines:
                shaped = fa(line)
                lb = d2.textbbox((0, 0), shaped, font=f_pt)
                d2.text((W - margin - 110 - (lb[2] - lb[0]), py), shaped, font=f_pt, fill=TEXT_WHITE)
                py += 58
            card_y += card_h + 28

        d2.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d2.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_CYAN)

        p2 = os.path.join(out_dir, f"{prefix}_slide_2.jpg")
        img2.save(p2, quality=95)
        out_paths.append(p2)

    # --- Final Slide: Outro / CTA ---
    img3 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img3, step=54, color=(18, 26, 44))
    img3 = add_glow_circle(img3, (W // 2, H // 2 - 60), 360, accent, alpha=45)
    d3 = ImageDraw.Draw(img3)
    _draw_carousel_header(img3, d3, story["category"], total_slides, total_slides, accent)

    d3.rounded_rectangle([margin, 280, W - margin, 1020], radius=32, fill=BG_CARD, outline=accent, width=3)
    f_outro_h = load_font("Vazirmatn-ExtraBold.ttf", 54)
    oh_txt = fa("فول‌آپشن | دنیای فناوری و خودرو")
    oh_b = d3.textbbox((0, 0), oh_txt, font=f_outro_h)
    d3.text(((W - (oh_b[2] - oh_b[0])) // 2, 370), oh_txt, font=f_outro_h, fill=TEXT_WHITE)

    f_outro_sub = load_font("Vazirmatn-Bold.ttf", 36)
    cta_items = [
        "این پست رو ذخیره کن تا گمش نکنی",
        "برای دوستای تکنولوژی‌بازت بفرست",
        "نظرت رو توی کامنت‌ها برامون بنویس",
    ]
    cy = 510
    for item in cta_items:
        it_txt = fa(f"•  {item}")
        ib = d3.textbbox((0, 0), it_txt, font=f_outro_sub)
        d3.text(((W - (ib[2] - ib[0])) // 2, cy), it_txt, font=f_outro_sub, fill=ACCENT_GOLD)
        cy += 92

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    h_txt = "@FULLOPTION.TECH"
    hb = d3.textbbox((0, 0), h_txt, font=f_handle)
    d3.text(((W - (hb[2] - hb[0])) // 2, 860), h_txt, font=f_handle, fill=ACCENT_CYAN)

    f_date = load_font("Vazirmatn-Regular.ttf", 26)
    d_txt = fa(f"منبع: {story['source']}  |  {date_str}")
    db = d3.textbbox((0, 0), d_txt, font=f_date)
    d3.text(((W - (db[2] - db[0])) // 2, 1215), d_txt, font=f_date, fill=TEXT_MUTED)

    p3 = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img3.save(p3, quality=95)
    out_paths.append(p3)

    return out_paths


def build_daily_roundup_carousel(stories: list[dict], date_str: str, out_dir: str, prefix: str = "fulloption_roundup") -> list[str]:
    """Build a 4:5 'Top 3 News Today' roundup carousel (cover + 3 story slides + outro)."""
    top_stories = stories[:3]
    if not top_stories:
        return []
    W, H = 1080, 1350
    margin = 60
    total_slides = len(top_stories) + 2
    out_paths = []

    # --- Slide 1: Roundup Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (900, 200), 320, ACCENT_GOLD, alpha=45)
    img1 = add_glow_circle(img1, (180, 1150), 280, ACCENT_CYAN, alpha=40)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, "جمع‌بندی روز", 1, total_slides, ACCENT_GOLD)

    d1.rounded_rectangle([margin, 210, W - margin, 1080], radius=32, fill=BG_CARD, outline=ACCENT_GOLD, width=3)
    f_big = load_font("Vazirmatn-ExtraBold.ttf", 62)
    title_lines = wrap_fa_lines("۳ خبر مهم امروز در دنیای فناوری و خودرو", f_big, W - 2 * margin - 80, d1, max_lines=3)
    y = 320
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=f_big)
        d1.text(((W - (lb[2] - lb[0])) // 2, y), shaped, font=f_big, fill=TEXT_WHITE)
        y += 96

    f_sub = load_font("Vazirmatn-Bold.ttf", 34)
    sub_txt = fa(f"چکیده‌ای سریع برای اینکه از هیچ خبری جا نمونی  •  {date_str}")
    sb = d1.textbbox((0, 0), sub_txt, font=f_sub)
    d1.text(((W - (sb[2] - sb[0])) // 2, 710), sub_txt, font=f_sub, fill=ACCENT_CYAN)

    # Preview chips of categories
    f_chip = load_font("Vazirmatn-Bold.ttf", 28)
    chip_y = 830
    for idx, st in enumerate(top_stories, start=1):
        c_txt = fa(f"{to_fa_nums(idx)}. {st['category']} — {st['source']}")
        cb = d1.textbbox((0, 0), c_txt, font=f_chip)
        d1.text(((W - (cb[2] - cb[0])) // 2, chip_y), c_txt, font=f_chip, fill=TEXT_MUTED)
        chip_y += 52

    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=ACCENT_GOLD, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    sw_txt = fa("برای دیدن خبرها ورق بزنید  ←")
    swb = d1.textbbox((0, 0), sw_txt, font=f_swipe)
    d1.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slides 2..N: Each Top Story ---
    for idx, st in enumerate(top_stories, start=1):
        accent = category_color(st["category"])
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
        img = add_glow_circle(img, (920, 160), 260, accent, alpha=45)
        d = ImageDraw.Draw(img)
        _draw_carousel_header(img, d, st["category"], idx + 1, total_slides, accent)

        hero_box = (margin, 132, W - margin, 650)
        hero_img = st.get("hero_img") or fetch_image(st.get("img_url", ""))
        if hero_img is not None:
            paste_hero_cover(img, hero_img, hero_box, radius=28)
            d.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
        else:
            d.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)

        d.rounded_rectangle([W - margin - 130, 686, W - margin, 696], radius=5, fill=accent)
        f_t = load_font("Vazirmatn-ExtraBold.ttf", 46)
        t_lines = wrap_fa_lines(st["title"], f_t, W - 2 * margin, d, max_lines=3)
        ty = 716
        for line in t_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_t)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_t, fill=TEXT_WHITE)
            ty += 76

        f_b = load_font("Vazirmatn-Regular.ttf", 32)
        s_lines = wrap_fa_lines(st["summary"], f_b, W - 2 * margin, d, max_lines=3)
        ty += 16
        for line in s_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_b)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_b, fill=TEXT_MUTED)
            ty += 52

        d.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_CYAN)

        p_slide = os.path.join(out_dir, f"{prefix}_slide_{idx + 1}.jpg")
        img.save(p_slide, quality=95)
        out_paths.append(p_slide)

    # --- Final Slide: Roundup Outro ---
    img_end = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img_end, step=54, color=(18, 26, 44))
    img_end = add_glow_circle(img_end, (W // 2, H // 2 - 40), 340, ACCENT_CYAN, alpha=45)
    d_end = ImageDraw.Draw(img_end)
    _draw_carousel_header(img_end, d_end, "جمع‌بندی روز", total_slides, total_slides, ACCENT_GOLD)

    d_end.rounded_rectangle([margin, 300, W - margin, 1000], radius=32, fill=BG_CARD, outline=ACCENT_CYAN, width=3)
    f_eh = load_font("Vazirmatn-ExtraBold.ttf", 52)
    eh_txt = fa("کدوم خبر برات جذاب‌تر بود؟")
    ehb = d_end.textbbox((0, 0), eh_txt, font=f_eh)
    d_end.text(((W - (ehb[2] - ehb[0])) // 2, 410), eh_txt, font=f_eh, fill=TEXT_WHITE)

    f_es = load_font("Vazirmatn-Bold.ttf", 36)
    es_txt = fa("شماره‌اش رو توی کامنت‌ها بنویس  •  ذخیره و ارسال یادت نره")
    esb = d_end.textbbox((0, 0), es_txt, font=f_es)
    d_end.text(((W - (esb[2] - esb[0])) // 2, 560), es_txt, font=f_es, fill=ACCENT_GOLD)

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    hb = d_end.textbbox((0, 0), "@FULLOPTION.TECH", font=f_handle)
    d_end.text(((W - (hb[2] - hb[0])) // 2, 760), "@FULLOPTION.TECH", font=f_handle, fill=ACCENT_CYAN)

    p_end = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img_end.save(p_end, quality=95)
    out_paths.append(p_end)

    return out_paths


def build_ig_reel_video(
    story: dict,
    date_str: str,
    out_path: str,
    audio_path: str = "",
):
    """Build 1080x1920 (9:16) 12s animated-slide Reel MP4 using imageio-ffmpeg."""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    W, H = 1080, 1920
    accent = category_color(story["category"])
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))

    with tempfile.TemporaryDirectory() as tmpdir:
        f1 = os.path.join(tmpdir, "slide1.png")
        f2 = os.path.join(tmpdir, "slide2.png")
        f3 = os.path.join(tmpdir, "slide3.png")

        # Slide 1 (0-4s): Branded Reel Cover with hero image & headline
        build_ig_reel_cover(
            title=story["title"],
            subtitle=f"{story['source']}  •  {date_str}",
            category=story["category"],
            out_path=f1,
            hero_img=hero_img,
        )

        # Slide 2 (4-9s): Summary + Hero visual
        s2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s2, step=54, color=(18, 26, 44))
        s2 = add_glow_circle(s2, (540, 520), 340, accent, alpha=50)
        d2 = ImageDraw.Draw(s2)
        margin = 76
        paste_mini_logo(s2, (margin, 240), size=60)
        d2.text((margin + 76, 252), "@FULLOPTION.TECH", font=load_font("Vazirmatn-Bold.ttf", 28), fill=ACCENT_CYAN)
        if hero_img is not None:
            paste_hero_cover(s2, hero_img, (margin, 360, W - margin, 860), radius=30)
            d2.rounded_rectangle([margin, 360, W - margin, 860], radius=30, outline=accent, width=2)
        font_sum = load_font("Vazirmatn-Medium.ttf", 40)
        y = 930
        for line in wrap_fa_lines(story["summary"], font_sum, W - 2 * margin, d2, max_lines=5):
            shaped = fa(line)
            lb = d2.textbbox((0, 0), shaped, font=font_sum)
            d2.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_sum, fill=TEXT_WHITE)
            y += 72
        s2.save(f2)

        # Slide 3 (9-12s): Outro CTA with FO logo
        s3 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s3, step=54, color=(18, 26, 44))
        s3 = add_glow_circle(s3, (540, 820), 360, ACCENT_CYAN, alpha=55)
        d3 = ImageDraw.Draw(s3)
        fo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
        if os.path.exists(fo_path):
            fo_size = 280
            fo_img = Image.open(fo_path).convert("RGBA").resize((fo_size, fo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (fo_size, fo_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, fo_size, fo_size), fill=255)
            vx, vy = (W - fo_size) // 2, 620
            s3.paste(fo_img.convert("RGB"), (vx, vy), mask)
            d3.ellipse([vx - 5, vy - 5, vx + fo_size + 5, vy + fo_size + 5], outline=accent, width=4)
        d3.rounded_rectangle([160, 980, W - 160, 1080], radius=50, fill=(24, 34, 56), outline=accent, width=3)
        cta = fa("سیو کن و بفرست برای رفیقت ⚡")
        f_cta = load_font("Vazirmatn-ExtraBold.ttf", 38)
        cb = d3.textbbox((0, 0), cta, font=f_cta)
        d3.text(((W - (cb[2] - cb[0])) // 2, 1005), cta, font=f_cta, fill=TEXT_WHITE)
        f_at = load_font("Vazirmatn-Bold.ttf", 34)
        ab = d3.textbbox((0, 0), "@FULLOPTION.TECH", font=f_at)
        d3.text(((W - (ab[2] - ab[0])) // 2, 1130), "@FULLOPTION.TECH", font=f_at, fill=ACCENT_CYAN)
        s3.save(f3)

        cmd = [
            ffmpeg_exe, "-y",
            "-loop", "1", "-t", "4", "-i", f1,
            "-loop", "1", "-t", "5", "-i", f2,
            "-loop", "1", "-t", "3", "-i", f3,
        ]
        has_audio = bool(audio_path and os.path.exists(audio_path))
        if has_audio:
            cmd += ["-stream_loop", "-1", "-i", audio_path]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]

        filter_complex = (
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]"
        )
        cmd += [
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "3:a",
            "-t", "12",
            "-c:v", "libx264", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
        if has_audio:
            cmd += ["-af", "afade=t=out:st=10:d=2"]
        cmd += [out_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return out_path


def build_ig_reel_cover(
    title: str,
    subtitle: str = "",
    category: str = "هوش مصنوعی",
    out_path: str = "fulloption_reel_cover.jpg",
    hero_img=None,
):
    """Build 1080x1920 (9:16) Reel cover with central 1:1 profile-grid safe zone."""
    W, H = 1080, 1920
    accent = category_color(category)
    img = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img, step=54, color=(18, 26, 44))
    img = add_glow_circle(img, (240, 560), 340, accent, alpha=65)
    img = add_glow_circle(img, (860, 1340), 360, ACCENT_CYAN, alpha=55)
    img = add_glow_circle(img, (540, 960), 260, accent, alpha=35)

    draw = ImageDraw.Draw(img)
    margin = 76

    # Center 1:1 grid safe zone is y=420..1500; keep all key UI inside y=460..1460
    card_x1, card_y1, card_x2, card_y2 = margin, 455, W - margin, 1465
    draw.rounded_rectangle(
        [card_x1, card_y1, card_x2, card_y2],
        radius=38,
        fill=(15, 22, 38),
        outline=accent,
        width=3,
    )

    # Top bar inside safe card: mini-logo + handle on left, category pill on right
    inner_m = 48
    bar_y = card_y1 + 42
    has_logo = paste_mini_logo(img, (card_x1 + inner_m, bar_y), size=60)
    font_handle = load_font("Vazirmatn-Bold.ttf", 28)
    handle_x = card_x1 + inner_m + (76 if has_logo else 0)
    draw.text((handle_x, bar_y + 12), "@FULLOPTION.TECH", font=font_handle, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    cat_txt = fa(f"ریلز  •  {category}")
    cb = draw.textbbox((0, 0), cat_txt, font=font_cat)
    pw = (cb[2] - cb[0]) + 56
    ph = 56
    px = card_x2 - inner_m - pw
    draw.rounded_rectangle([px, bar_y + 2, px + pw, bar_y + 2 + ph], radius=28, fill=(28, 22, 52), outline=accent, width=2)
    draw.text((px + 28, bar_y + 10), cat_txt, font=font_cat, fill=accent)

    # Visual centerpiece inside safe card (optional hero image or glowing FO badge)
    visual_box = (card_x1 + inner_m, bar_y + 92, card_x2 - inner_m, bar_y + 390)
    if hero_img is not None:
        paste_hero_cover(img, hero_img, visual_box, radius=28)
        draw.rounded_rectangle(visual_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        draw.rounded_rectangle(visual_box, radius=28, fill=(11, 15, 27), outline=BORDER_SUBTLE, width=2)
        fo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
        if os.path.exists(fo_path):
            fo_size = 210
            fo_img = Image.open(fo_path).convert("RGBA").resize((fo_size, fo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (fo_size, fo_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, fo_size, fo_size), fill=255)
            vx = (visual_box[0] + visual_box[2] - fo_size) // 2
            vy = (visual_box[1] + visual_box[3] - fo_size) // 2
            img.paste(fo_img.convert("RGB"), (vx, vy), mask)
            draw.ellipse([vx - 4, vy - 4, vx + fo_size + 4, vy + fo_size + 4], outline=accent, width=3)

    # Neon accent divider
    div_y = visual_box[3] + 34
    draw.rounded_rectangle([W // 2 - 90, div_y, W // 2 + 90, div_y + 8], radius=4, fill=accent)

    # Bold centered Persian headline
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 52)
    title_lines = wrap_fa_lines(title, font_title, (card_x2 - card_x1) - 2 * inner_m, draw, max_lines=3)
    y = div_y + 36
    for line in title_lines:
        shaped = fa(line)
        lb = draw.textbbox((0, 0), shaped, font=font_title)
        lw = lb[2] - lb[0]
        draw.text(((W - lw) // 2, y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 84

    # Optional subtitle
    if subtitle:
        font_sub = load_font("Vazirmatn-Medium.ttf", 30)
        sub_lines = wrap_fa_lines(subtitle, font_sub, (card_x2 - card_x1) - 2 * inner_m, draw, max_lines=2)
        y += 14
        for line in sub_lines:
            shaped = fa(line)
            sb = draw.textbbox((0, 0), shaped, font=font_sub)
            sw = sb[2] - sb[0]
            draw.text(((W - sw) // 2, y), shaped, font=font_sub, fill=TEXT_MUTED)
            y += 48

    # Stylized audio equalizer wave + CTA pill at bottom of safe card
    eq_y = card_y2 - 115
    bar_heights = [16, 32, 48, 28, 56, 38, 20, 44, 60, 34, 22, 46, 26, 18]
    total_w = len(bar_heights) * 18
    start_x = (W - total_w) // 2
    for i, bh in enumerate(bar_heights):
        bx = start_x + i * 18
        color = accent if i % 2 == 0 else ACCENT_CYAN
        draw.rounded_rectangle([bx, eq_y - bh // 2, bx + 8, eq_y + bh // 2], radius=4, fill=color)

    font_foot = load_font("Vazirmatn-Bold.ttf", 26)
    foot_txt = fa("فول‌آپشن  •  نبض تکنولوژی و هوش مصنوعی")
    fb = draw.textbbox((0, 0), foot_txt, font=font_foot)
    draw.text(((W - (fb[2] - fb[0])) // 2, card_y2 - 64), foot_txt, font=font_foot, fill=ACCENT_GOLD)

    img.save(out_path, quality=95)
    return out_path


def _split_key_points(summary: str, max_points: int = 3) -> list[str]:
    """Split summary text into concise key points for carousel slides."""
    raw = (summary or "").strip()
    if not raw:
        return []
    parts = [p.strip(" .،؛") for p in re.split(r"[.!؟\n]+|،\s+(?=[آ-ی])", raw) if p.strip(" .،؛")]
    if len(parts) <= 1:
        return [raw]
    return parts[:max_points]


def _draw_carousel_header(img: Image.Image, draw: ImageDraw.ImageDraw, category: str, slide_num: int, total_slides: int, accent: tuple):
    W = img.width
    margin = 60
    has_logo = paste_mini_logo(img, (margin, 44), size=58)
    font_brand_sm = load_font("Vazirmatn-Bold.ttf", 30)
    handle_x = margin + (74 if has_logo else 0)
    draw.text((handle_x, 54), "@FULLOPTION.TECH", font=font_brand_sm, fill=ACCENT_CYAN)

    font_cat = load_font("Vazirmatn-Bold.ttf", 28)
    badge_txt = fa(f"{category}  •  {to_fa_nums(slide_num)}/{to_fa_nums(total_slides)}")
    c_box = draw.textbbox((0, 0), badge_txt, font=font_cat)
    cw = c_box[2] - c_box[0]
    pill_w = cw + 56
    pill_h = 56
    px = W - margin - pill_w
    py = 44
    draw.rounded_rectangle([px, py, px + pill_w, py + pill_h], radius=28, fill=(24, 34, 56), outline=accent, width=3)
    draw.text((px + 28, py + 8), badge_txt, font=font_cat, fill=accent)


def build_ig_carousel(story: dict, date_str: str, out_dir: str, prefix: str = "fulloption_carousel_1") -> list[str]:
    """Build 1080x1350 (4:5) multi-slide Instagram carousel (cover + key points + outro)."""
    W, H = 1080, 1350
    margin = 60
    accent = category_color(story["category"])
    points = _split_key_points(story.get("summary", ""), max_points=3)
    total_slides = 3 if points else 2
    out_paths = []

    # --- Slide 1: Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (920, 160), 280, accent, alpha=45)
    img1 = add_glow_circle(img1, (160, 1200), 260, ACCENT_CYAN, alpha=35)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, story["category"], 1, total_slides, accent)

    hero_box = (margin, 132, W - margin, 710)
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))
    if hero_img is not None:
        paste_hero_cover(img1, hero_img, hero_box, radius=28)
        d1.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
    else:
        d1.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)
        f_mid = load_font("Vazirmatn-ExtraBold.ttf", 64)
        mid_txt = fa("فول‌آپشن")
        mb = d1.textbbox((0, 0), mid_txt, font=f_mid)
        d1.text(((W - (mb[2] - mb[0])) // 2, 375), mid_txt, font=f_mid, fill=(45, 58, 86))

    d1.rounded_rectangle([W - margin - 140, 748, W - margin, 758], radius=5, fill=accent)
    font_title = load_font("Vazirmatn-ExtraBold.ttf", 50)
    title_lines = wrap_fa_lines(story["title"], font_title, W - 2 * margin, d1, max_lines=3)
    y = 782
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=font_title)
        d1.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_title, fill=TEXT_WHITE)
        y += 82

    # Swipe CTA bar
    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=accent, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    swipe_txt = fa("برای دیدن نکات کلیدی ورق بزنید  ←")
    sb = d1.textbbox((0, 0), swipe_txt, font=f_swipe)
    d1.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slide 2: Key Points ---
    if points:
        img2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img2, step=54, color=(18, 26, 44))
        img2 = add_glow_circle(img2, (160, 220), 260, accent, alpha=40)
        img2 = add_glow_circle(img2, (920, 1140), 260, ACCENT_CYAN, alpha=35)
        d2 = ImageDraw.Draw(img2)
        _draw_carousel_header(img2, d2, story["category"], 2, total_slides, accent)

        f_sec = load_font("Vazirmatn-ExtraBold.ttf", 44)
        sec_txt = fa("نکات کلیدی این خبر")
        sec_b = d2.textbbox((0, 0), sec_txt, font=f_sec)
        d2.text((W - margin - (sec_b[2] - sec_b[0]), 148), sec_txt, font=f_sec, fill=TEXT_WHITE)
        d2.rounded_rectangle([W - margin - 140, 226, W - margin, 234], radius=4, fill=accent)

        f_pt = load_font("Vazirmatn-Regular.ttf", 34)
        f_num = load_font("Vazirmatn-ExtraBold.ttf", 36)
        card_y = 276
        card_h = 260
        for i, pt in enumerate(points, start=1):
            d2.rounded_rectangle([margin, card_y, W - margin, card_y + card_h], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
            # Number badge on right
            bx1, by1 = W - margin - 86, card_y + 28
            d2.rounded_rectangle([bx1, by1, bx1 + 58, by1 + 58], radius=16, fill=accent)
            num_txt = to_fa_nums(i)
            nb = d2.textbbox((0, 0), num_txt, font=f_num)
            d2.text((bx1 + (58 - (nb[2] - nb[0])) // 2, by1 + 4), num_txt, font=f_num, fill=BG_DARK)

            pt_lines = wrap_fa_lines(pt, f_pt, W - 2 * margin - 130, d2, max_lines=3)
            py = card_y + 30
            for line in pt_lines:
                shaped = fa(line)
                lb = d2.textbbox((0, 0), shaped, font=f_pt)
                d2.text((W - margin - 110 - (lb[2] - lb[0]), py), shaped, font=f_pt, fill=TEXT_WHITE)
                py += 58
            card_y += card_h + 28

        d2.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d2.text(((W - (sb[2] - sb[0])) // 2, 1218), swipe_txt, font=f_swipe, fill=ACCENT_CYAN)

        p2 = os.path.join(out_dir, f"{prefix}_slide_2.jpg")
        img2.save(p2, quality=95)
        out_paths.append(p2)

    # --- Final Slide: Outro / CTA ---
    img3 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img3, step=54, color=(18, 26, 44))
    img3 = add_glow_circle(img3, (W // 2, H // 2 - 60), 360, accent, alpha=45)
    d3 = ImageDraw.Draw(img3)
    _draw_carousel_header(img3, d3, story["category"], total_slides, total_slides, accent)

    d3.rounded_rectangle([margin, 280, W - margin, 1020], radius=32, fill=BG_CARD, outline=accent, width=3)
    f_outro_h = load_font("Vazirmatn-ExtraBold.ttf", 54)
    oh_txt = fa("فول‌آپشن | دنیای فناوری و خودرو")
    oh_b = d3.textbbox((0, 0), oh_txt, font=f_outro_h)
    d3.text(((W - (oh_b[2] - oh_b[0])) // 2, 370), oh_txt, font=f_outro_h, fill=TEXT_WHITE)

    f_outro_sub = load_font("Vazirmatn-Bold.ttf", 36)
    cta_items = [
        "این پست رو ذخیره کن تا گمش نکنی",
        "برای دوستای تکنولوژی‌بازت بفرست",
        "نظرت رو توی کامنت‌ها برامون بنویس",
    ]
    cy = 510
    for item in cta_items:
        it_txt = fa(f"•  {item}")
        ib = d3.textbbox((0, 0), it_txt, font=f_outro_sub)
        d3.text(((W - (ib[2] - ib[0])) // 2, cy), it_txt, font=f_outro_sub, fill=ACCENT_GOLD)
        cy += 92

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    h_txt = "@FULLOPTION.TECH"
    hb = d3.textbbox((0, 0), h_txt, font=f_handle)
    d3.text(((W - (hb[2] - hb[0])) // 2, 860), h_txt, font=f_handle, fill=ACCENT_CYAN)

    f_date = load_font("Vazirmatn-Regular.ttf", 26)
    d_txt = fa(f"منبع: {story['source']}  |  {date_str}")
    db = d3.textbbox((0, 0), d_txt, font=f_date)
    d3.text(((W - (db[2] - db[0])) // 2, 1215), d_txt, font=f_date, fill=TEXT_MUTED)

    p3 = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img3.save(p3, quality=95)
    out_paths.append(p3)

    return out_paths


def build_daily_roundup_carousel(stories: list[dict], date_str: str, out_dir: str, prefix: str = "fulloption_roundup") -> list[str]:
    """Build a 4:5 'Top 3 News Today' roundup carousel (cover + 3 story slides + outro)."""
    top_stories = stories[:3]
    if not top_stories:
        return []
    W, H = 1080, 1350
    margin = 60
    total_slides = len(top_stories) + 2
    out_paths = []

    # --- Slide 1: Roundup Cover ---
    img1 = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img1, step=54, color=(18, 26, 44))
    img1 = add_glow_circle(img1, (900, 200), 320, ACCENT_GOLD, alpha=45)
    img1 = add_glow_circle(img1, (180, 1150), 280, ACCENT_CYAN, alpha=40)
    d1 = ImageDraw.Draw(img1)
    _draw_carousel_header(img1, d1, "جمع‌بندی روز", 1, total_slides, ACCENT_GOLD)

    d1.rounded_rectangle([margin, 210, W - margin, 1080], radius=32, fill=BG_CARD, outline=ACCENT_GOLD, width=3)
    f_big = load_font("Vazirmatn-ExtraBold.ttf", 62)
    title_lines = wrap_fa_lines("۳ خبر مهم امروز در دنیای فناوری و خودرو", f_big, W - 2 * margin - 80, d1, max_lines=3)
    y = 320
    for line in title_lines:
        shaped = fa(line)
        lb = d1.textbbox((0, 0), shaped, font=f_big)
        d1.text(((W - (lb[2] - lb[0])) // 2, y), shaped, font=f_big, fill=TEXT_WHITE)
        y += 96

    f_sub = load_font("Vazirmatn-Bold.ttf", 34)
    sub_txt = fa(f"چکیده‌ای سریع برای اینکه از هیچ خبری جا نمونی  •  {date_str}")
    sb = d1.textbbox((0, 0), sub_txt, font=f_sub)
    d1.text(((W - (sb[2] - sb[0])) // 2, 710), sub_txt, font=f_sub, fill=ACCENT_CYAN)

    # Preview chips of categories
    f_chip = load_font("Vazirmatn-Bold.ttf", 28)
    chip_y = 830
    for idx, st in enumerate(top_stories, start=1):
        c_txt = fa(f"{to_fa_nums(idx)}. {st['category']} — {st['source']}")
        cb = d1.textbbox((0, 0), c_txt, font=f_chip)
        d1.text(((W - (cb[2] - cb[0])) // 2, chip_y), c_txt, font=f_chip, fill=TEXT_MUTED)
        chip_y += 52

    d1.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=ACCENT_GOLD, width=2)
    f_swipe = load_font("Vazirmatn-Bold.ttf", 30)
    sw_txt = fa("برای دیدن خبرها ورق بزنید  ←")
    swb = d1.textbbox((0, 0), sw_txt, font=f_swipe)
    d1.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_GOLD)

    p1 = os.path.join(out_dir, f"{prefix}_slide_1.jpg")
    img1.save(p1, quality=95)
    out_paths.append(p1)

    # --- Slides 2..N: Each Top Story ---
    for idx, st in enumerate(top_stories, start=1):
        accent = category_color(st["category"])
        img = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(img, step=54, color=(18, 26, 44))
        img = add_glow_circle(img, (920, 160), 260, accent, alpha=45)
        d = ImageDraw.Draw(img)
        _draw_carousel_header(img, d, st["category"], idx + 1, total_slides, accent)

        hero_box = (margin, 132, W - margin, 650)
        hero_img = st.get("hero_img") or fetch_image(st.get("img_url", ""))
        if hero_img is not None:
            paste_hero_cover(img, hero_img, hero_box, radius=28)
            d.rounded_rectangle(hero_box, radius=28, outline=BORDER_SUBTLE, width=2)
        else:
            d.rounded_rectangle(hero_box, radius=28, fill=BG_CARD, outline=accent, width=2)

        d.rounded_rectangle([W - margin - 130, 686, W - margin, 696], radius=5, fill=accent)
        f_t = load_font("Vazirmatn-ExtraBold.ttf", 46)
        t_lines = wrap_fa_lines(st["title"], f_t, W - 2 * margin, d, max_lines=3)
        ty = 716
        for line in t_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_t)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_t, fill=TEXT_WHITE)
            ty += 76

        f_b = load_font("Vazirmatn-Regular.ttf", 32)
        s_lines = wrap_fa_lines(st["summary"], f_b, W - 2 * margin, d, max_lines=3)
        ty += 16
        for line in s_lines:
            shaped = fa(line)
            lb = d.textbbox((0, 0), shaped, font=f_b)
            d.text((W - margin - (lb[2] - lb[0]), ty), shaped, font=f_b, fill=TEXT_MUTED)
            ty += 52

        d.rounded_rectangle([margin, 1190, W - margin, 1290], radius=24, fill=BG_CARD, outline=BORDER_SUBTLE, width=2)
        d.text(((W - (swb[2] - swb[0])) // 2, 1218), sw_txt, font=f_swipe, fill=ACCENT_CYAN)

        p_slide = os.path.join(out_dir, f"{prefix}_slide_{idx + 1}.jpg")
        img.save(p_slide, quality=95)
        out_paths.append(p_slide)

    # --- Final Slide: Roundup Outro ---
    img_end = Image.new("RGB", (W, H), BG_DARK)
    draw_tech_grid(img_end, step=54, color=(18, 26, 44))
    img_end = add_glow_circle(img_end, (W // 2, H // 2 - 40), 340, ACCENT_CYAN, alpha=45)
    d_end = ImageDraw.Draw(img_end)
    _draw_carousel_header(img_end, d_end, "جمع‌بندی روز", total_slides, total_slides, ACCENT_GOLD)

    d_end.rounded_rectangle([margin, 300, W - margin, 1000], radius=32, fill=BG_CARD, outline=ACCENT_CYAN, width=3)
    f_eh = load_font("Vazirmatn-ExtraBold.ttf", 52)
    eh_txt = fa("کدوم خبر برات جذاب‌تر بود؟")
    ehb = d_end.textbbox((0, 0), eh_txt, font=f_eh)
    d_end.text(((W - (ehb[2] - ehb[0])) // 2, 410), eh_txt, font=f_eh, fill=TEXT_WHITE)

    f_es = load_font("Vazirmatn-Bold.ttf", 36)
    es_txt = fa("شماره‌اش رو توی کامنت‌ها بنویس  •  ذخیره و ارسال یادت نره")
    esb = d_end.textbbox((0, 0), es_txt, font=f_es)
    d_end.text(((W - (esb[2] - esb[0])) // 2, 560), es_txt, font=f_es, fill=ACCENT_GOLD)

    f_handle = load_font("Vazirmatn-ExtraBold.ttf", 40)
    hb = d_end.textbbox((0, 0), "@FULLOPTION.TECH", font=f_handle)
    d_end.text(((W - (hb[2] - hb[0])) // 2, 760), "@FULLOPTION.TECH", font=f_handle, fill=ACCENT_CYAN)

    p_end = os.path.join(out_dir, f"{prefix}_slide_{total_slides}.jpg")
    img_end.save(p_end, quality=95)
    out_paths.append(p_end)

    return out_paths


def build_ig_reel_video(
    story: dict,
    date_str: str,
    out_path: str,
    audio_path: str = "",
):
    """Build 1080x1920 (9:16) 12s animated-slide Reel MP4 using imageio-ffmpeg."""
    import imageio_ffmpeg

    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    W, H = 1080, 1920
    accent = category_color(story["category"])
    hero_img = story.get("hero_img") or fetch_image(story.get("img_url", ""))

    with tempfile.TemporaryDirectory() as tmpdir:
        f1 = os.path.join(tmpdir, "slide1.png")
        f2 = os.path.join(tmpdir, "slide2.png")
        f3 = os.path.join(tmpdir, "slide3.png")

        # Slide 1 (0-4s): Branded Reel Cover with hero image & headline
        build_ig_reel_cover(
            title=story["title"],
            subtitle=f"{story['source']}  •  {date_str}",
            category=story["category"],
            out_path=f1,
            hero_img=hero_img,
        )

        # Slide 2 (4-9s): Summary + Hero visual
        s2 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s2, step=54, color=(18, 26, 44))
        s2 = add_glow_circle(s2, (540, 520), 340, accent, alpha=50)
        d2 = ImageDraw.Draw(s2)
        margin = 76
        paste_mini_logo(s2, (margin, 240), size=60)
        d2.text((margin + 76, 252), "@FULLOPTION.TECH", font=load_font("Vazirmatn-Bold.ttf", 28), fill=ACCENT_CYAN)
        if hero_img is not None:
            paste_hero_cover(s2, hero_img, (margin, 360, W - margin, 860), radius=30)
            d2.rounded_rectangle([margin, 360, W - margin, 860], radius=30, outline=accent, width=2)
        font_sum = load_font("Vazirmatn-Medium.ttf", 40)
        y = 930
        for line in wrap_fa_lines(story["summary"], font_sum, W - 2 * margin, d2, max_lines=5):
            shaped = fa(line)
            lb = d2.textbbox((0, 0), shaped, font=font_sum)
            d2.text((W - margin - (lb[2] - lb[0]), y), shaped, font=font_sum, fill=TEXT_WHITE)
            y += 72
        s2.save(f2)

        # Slide 3 (9-12s): Outro CTA with FO logo
        s3 = Image.new("RGB", (W, H), BG_DARK)
        draw_tech_grid(s3, step=54, color=(18, 26, 44))
        s3 = add_glow_circle(s3, (540, 820), 360, ACCENT_CYAN, alpha=55)
        d3 = ImageDraw.Draw(s3)
        fo_path = os.path.join(BASE_DIR, "logos", "fo_concept_a_kinetic_indigo.jpg")
        if os.path.exists(fo_path):
            fo_size = 280
            fo_img = Image.open(fo_path).convert("RGBA").resize((fo_size, fo_size), Image.Resampling.LANCZOS)
            mask = Image.new("L", (fo_size, fo_size), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, fo_size, fo_size), fill=255)
            vx, vy = (W - fo_size) // 2, 620
            s3.paste(fo_img.convert("RGB"), (vx, vy), mask)
            d3.ellipse([vx - 5, vy - 5, vx + fo_size + 5, vy + fo_size + 5], outline=accent, width=4)
        d3.rounded_rectangle([160, 980, W - 160, 1080], radius=50, fill=(24, 34, 56), outline=accent, width=3)
        cta = fa("سیو کن و بفرست برای رفیقت ⚡")
        f_cta = load_font("Vazirmatn-ExtraBold.ttf", 38)
        cb = d3.textbbox((0, 0), cta, font=f_cta)
        d3.text(((W - (cb[2] - cb[0])) // 2, 1005), cta, font=f_cta, fill=TEXT_WHITE)
        f_at = load_font("Vazirmatn-Bold.ttf", 34)
        ab = d3.textbbox((0, 0), "@FULLOPTION.TECH", font=f_at)
        d3.text(((W - (ab[2] - ab[0])) // 2, 1130), "@FULLOPTION.TECH", font=f_at, fill=ACCENT_CYAN)
        s3.save(f3)

        cmd = [
            ffmpeg_exe, "-y",
            "-loop", "1", "-t", "4", "-i", f1,
            "-loop", "1", "-t", "5", "-i", f2,
            "-loop", "1", "-t", "3", "-i", f3,
        ]
        has_audio = bool(audio_path and os.path.exists(audio_path))
        if has_audio:
            cmd += ["-stream_loop", "-1", "-i", audio_path]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]

        filter_complex = (
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]"
        )
        cmd += [
            "-filter_complex", filter_complex,
            "-map", "[v]", "-map", "3:a",
            "-t", "12",
            "-c:v", "libx264", "-r", "30", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
        ]
        if has_audio:
            cmd += ["-af", "afade=t=out:st=10:d=2"]
        cmd += [out_path]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    return out_path


def generate_ai_caption(story: dict) -> str | None:
    """Generate an engaging Persian Instagram caption using Gemini 4 Hydrogen."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        prompt = (
            f"دسته‌بندی: {story['category']}\n"
            f"تیتر خبر: {story['title']}\n"
            f"خلاصه: {story['summary']}\n"
            f"منبع: {story['source']}\n\n"
            "یک کپشن کوتاه، جذاب و حرفه‌ای برای پست اینستاگرام @fulloption.tech بنویس:\n"
            "1. با یک قلاب (Hook) و ایموجی مرتبط شروع شود.\n"
            "2. خلاصه خبر را روان و خواندنی در ۲ تا ۳ خط توضیح دهد.\n"
            "3. یک سوال کوتاه برای افزایش کامنت بپرسد.\n"
            "4. در انتها منبع، آیدی @fulloption.tech و دقیقاً ۵ هشتگ فارسی مرتبط اضافه کند (نه بیشتر).\n"
            "حداکثر ۹۰۰ کاراکتر باشد."
        )
        interaction = client.interactions.create(
            model="gemini-4-hydrogen",
            system_instruction=(
                "تو ادمین حرفه‌ای پیج اینستاگرام تکنولوژی و خودرو @fulloption.tech هستی. "
                "به زبان فارسی روان، جذاب و امروزی می‌نویسی."
            ),
            input=prompt,
        )
        text = (interaction.output_text or "").strip()
        return text or None
    except Exception as exc:
        print(f"Gemini caption generation failed, using fallback template: {exc}")
        return None


def translate_story_fa(title: str, summary: str, source: str, category: str) -> tuple[str, str] | None:
    """Translate and rewrite an English tech/auto story into engaging Persian Instagram tone."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        prompt = (
            f"دسته: {category}\n"
            f"منبع: {source}\n"
            f"تیتر انگلیسی: {title}\n"
            f"خلاصه انگلیسی: {summary}\n\n"
            "این خبر را به فارسی روان، جذاب و صمیمی (لحن پیج اینستاگرام @fulloption.tech، نه ترجمه ماشینی خشک) بازنویسی کن.\n"
            "خروجی را دقیقاً با این فرمت برگردان:\n"
            "TITLE: <تیتر کوتاه و جذاب فارسی حداکثر ۱۰ کلمه>\n"
            "SUMMARY: <خلاصه روان ۲ تا ۳ جمله‌ای فارسی حداکثر ۱۹۰ کاراکتر>"
        )
        interaction = client.interactions.create(
            model="gemini-4-hydrogen",
            system_instruction=(
                "تو سردبیر و مترجم حرفه‌ای پیج تکنولوژی و خودرو @fulloption.tech هستی. "
                "خبرهای انگلیسی را به فارسی طبیعی، امروزی و دقیق بازنویسی می‌کنی."
            ),
            input=prompt,
        )
        text = (interaction.output_text or "").strip()
        fa_title, fa_summary = "", ""
        for line in text.splitlines():
            if line.startswith("TITLE:"):
                fa_title = line.split("TITLE:", 1)[1].strip()
            elif line.startswith("SUMMARY:"):
                fa_summary = line.split("SUMMARY:", 1)[1].strip()
        if fa_title and fa_summary:
            return fa_title, fa_summary
        return None
    except Exception as exc:
        print(f"Gemini translation failed ({source}): {exc}")
        return None


def build_ig_caption(story: dict) -> str:
    ai_caption = generate_ai_caption(story)
    if ai_caption:
        return ai_caption

    cat = story["category"]
    if "خودرو" in cat:
        extra_tags = "#خودرو #ماشین #بازار_خودرو #اخبار_خودرو"
    elif "موبایل" in cat or "گجت" in cat:
        extra_tags = "#موبایل #گوشی #آیفون #سامسونگ"
    elif "هوش" in cat:
        extra_tags = "#هوش_مصنوعی #تکنولوژی #چت_جی_پی_تی #فناوری"
    else:
        extra_tags = "#تکنولوژی #فناوری #گجت #دیجیتال"

    return (
        f"⚡ {story['title']}\n\n"
        f"{story['summary']}\n\n"
        f"💬 شما نظرتون چیه؟ توی کامنت‌ها بنویسید!\n"
        f"🔖 برای دوستات بفرست و ذخیره کن تا گم نشه.\n\n"
        f"📌 منبع: {story['source']}\n"
        f"🆔 @fulloption.tech\n\n"
        f"#فول_آپشن {extra_tags}"
    )


def build_story_caption(story: dict, max_chars: int = 120) -> str:
    """Build a short Story-ready caption strictly within 120 characters."""
    title = (story.get("title") or "").strip()
    tag = "#فول_آپشن"
    prefix = "⚡ "
    budget = max_chars - len(prefix) - len(tag) - 1
    if len(title) > budget:
        title = title[: max(budget - 1, 10)].rstrip() + "…"
    return f"{prefix}{title} {tag}"[:max_chars]


def send_telegram_photo(token: str, chat_id: str, photo_path: str, caption: str = ""):
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    with open(photo_path, "rb") as f:
        data = {"chat_id": chat_id}
        if caption:
            data["caption"] = caption[:1024]
        r = requests.post(url, data=data, files={"photo": f}, timeout=25)
    return r.json()


def send_telegram_video(token: str, chat_id: str, video_path: str, caption: str = ""):
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    with open(video_path, "rb") as f:
        data = {"chat_id": chat_id, "supports_streaming": "true"}
        if caption:
            data["caption"] = caption[:1024]
        r = requests.post(url, data=data, files={"video": f}, timeout=60)
    return r.json()


def send_telegram_media_group(token: str, chat_id: str, photo_paths: list[str], caption: str = ""):
    """Send multiple photos as a single Telegram media group (album)."""
    url = f"https://api.telegram.org/bot{token}/sendMediaGroup"
    media = []
    files = {}
    opened = []
    try:
        for i, p in enumerate(photo_paths):
            key = f"photo_{i}"
            f = open(p, "rb")
            opened.append(f)
            files[key] = f
            item = {"type": "photo", "media": f"attach://{key}"}
            if i == 0 and caption:
                item["caption"] = caption[:1024]
            media.append(item)
        r = requests.post(url, data={"chat_id": chat_id, "media": json.dumps(media)}, files=files, timeout=45)
        return r.json()
    finally:
        for f in opened:
            f.close()


def send_telegram_text(token: str, chat_id: str, text: str):
    """Send a standalone text message (e.g. clean ready-to-copy caption)."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    r = requests.post(
        url,
        data={
            "chat_id": chat_id,
            "text": text[:4096],
            "disable_web_page_preview": "true",
        },
        timeout=25,
    )
    return r.json()


def load_seen_stories() -> list:
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return list(dict.fromkeys(str(x) for x in data if x))
        except Exception:
            pass
    return []


def save_seen_stories(seen: list):
    try:
        items = list(dict.fromkeys(seen))[-300:]
        with open(SEEN_FILE, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="FullOption Instagram Generator")
    parser.add_argument("--token", default=os.getenv("BOT_TOKEN", ""), help="Telegram Bot Token")
    parser.add_argument("--chat-id", default=os.getenv("FULLOPTION_CHAT_ID", ""), help="Target Telegram Chat ID")
    parser.add_argument("--with-logo", action="store_true", help="Also generate & send profile logo")
    parser.add_argument("--reel-cover", action="store_true", help="Generate branded 9:16 Reel cover image")
    parser.add_argument("--reel-only", action="store_true", help="Skip fetching news and only run reel cover / logo tasks")
    parser.add_argument(
        "--reel-title",
        default="۳ قابلیت هوش مصنوعی که همین امروز کارتو جلو می‌ندازه!",
        help="Headline text on the Reel cover",
    )
    parser.add_argument(
        "--reel-subtitle",
        default="ترفندهای سریع موبایل و خودرو  •  با ریتم الکترونیک",
        help="Subtitle text on the Reel cover",
    )
    parser.add_argument("--reel-category", default="هوش مصنوعی", help="Category badge on the Reel cover")
    parser.add_argument("--reel-out", default="fulloption_reel_cover.jpg", help="Output filename for the Reel cover")
    parser.add_argument("--with-reels", action="store_true", help="Also generate & send 9:16 MP4 Reel video")
    parser.add_argument("--with-carousel", action="store_true", help="Also generate & send 4:5 multi-slide Carousel")
    parser.add_argument("--with-roundup", action="store_true", help="Also generate & send 'Top 3 News Today' roundup Carousel")
    parser.add_argument("--with-global", action="store_true", help="Also fetch & translate stories from GLOBAL_FEEDS")
    parser.add_argument(
        "--audio",
        default=os.path.join(BASE_DIR, "assets", "default_reel_beat.mp3"),
        help="Optional path to royalty-free audio file (.mp3/.wav) for Reel",
    )
    parser.add_argument("--category", default="", help="Filter stories by category (e.g. 'هوش مصنوعی', 'خودرو', 'موبایل')")
    parser.add_argument("--count", type=int, default=1, help="Number of stories to generate")
    parser.add_argument("--dry-run", action="store_true", help="Generate images locally without sending")
    args = parser.parse_args()

    _, date_str, time_str = get_tehran_now()
    print(f"Running FullOption IG generator | {date_str} {time_str}")

    if args.with_logo:
        logo_out = os.path.join(BASE_DIR, "fulloption_logo.jpg")
        build_profile_logo(logo_out)
        print(f"Generated logo: {logo_out}")
        if not args.dry_run and args.token and args.chat_id:
            res = send_telegram_photo(args.token, args.chat_id, logo_out, "🎨 لوگوی پیشنهادی پروفایل فول‌آپشن (@fulloption.tech) — سایز 1080×1080")
            print("Logo sent:", res.get("ok"))

    if args.reel_cover:
        reel_out = args.reel_out if os.path.isabs(args.reel_out) else os.path.join(BASE_DIR, args.reel_out)
        build_ig_reel_cover(
            title=args.reel_title,
            subtitle=args.reel_subtitle,
            category=args.reel_category,
            out_path=reel_out,
        )
        print(f"Generated reel cover: {reel_out}")
        if not args.dry_run and args.token and args.chat_id:
            res = send_telegram_photo(
                args.token,
                args.chat_id,
                reel_out,
                f"🎬 کاور ریلز ({args.reel_category})\n⚡ {args.reel_title}",
            )
            print("Reel cover sent:", res.get("ok"))

    if args.reel_only:
        return

    seen_keys = load_seen_stories()
    stories = fetch_tech_auto_news(
        limit=max(args.count * 3, 10),
        seen_keys=None if args.dry_run else seen_keys,
    )
    if args.with_global:
        global_stories = fetch_global_news(
            limit=max(args.count, 2),
            seen_keys=None if args.dry_run else seen_keys,
        )
        stories = global_stories + stories
    if args.category:
        cat_filter = args.category.strip()
        stories = [s for s in stories if cat_filter in s["category"]]
    if not stories:
        print("No fresh stories found.")
        return

    for idx, story in enumerate(stories[: args.count], start=1):
        post_out = os.path.join(BASE_DIR, f"fulloption_post_{idx}.jpg")
        story_out = os.path.join(BASE_DIR, f"fulloption_story_{idx}.jpg")
        build_ig_post(story, date_str, post_out)
        build_ig_story(story, date_str, story_out)
        caption = build_ig_caption(story)
        print(f"Generated [{story['category']}] {story['title']}")
        carousel_paths = []
        if args.with_carousel:
            carousel_paths = build_ig_carousel(story, date_str, BASE_DIR, prefix=f"fulloption_carousel_{idx}")
            print(f"Generated carousel ({len(carousel_paths)} slides) for story {idx}")
        reel_out = os.path.join(BASE_DIR, f"fulloption_reel_{idx}.mp4")
        if args.with_reels:
            chosen_audio = args.audio
            if chosen_audio == os.path.join(BASE_DIR, "assets", "default_reel_beat.mp3"):
                assets_dir = os.path.join(BASE_DIR, "assets")
                mp3s = [os.path.join(assets_dir, f) for f in os.listdir(assets_dir) if f.lower().endswith(".mp3")]
                if mp3s:
                    import random
                    chosen_audio = random.choice(mp3s)
            build_ig_reel_video(story, date_str, reel_out, audio_path=chosen_audio)
            print(f"Generated Reel video: {reel_out} (audio={os.path.basename(chosen_audio)})")
        if not args.dry_run and args.token and args.chat_id:
            r1 = send_telegram_photo(args.token, args.chat_id, post_out, f"📸 پست اینستاگرام (4:5)\n\n{caption}")
            r2 = send_telegram_photo(args.token, args.chat_id, story_out, f"📱 استوری آماده اینستاگرام (9:16)\nسوژه: {story['title']}")
            print(f"Sent post={r1.get('ok')} story={r2.get('ok')}")
            if args.with_reels:
                r3 = send_telegram_video(args.token, args.chat_id, reel_out, f"🎬 ریلز آماده اینستاگرام (9:16)\n\n{caption}")
                print(f"Sent reel={r3.get('ok')}")
            if args.with_carousel and carousel_paths:
                r4 = send_telegram_media_group(args.token, args.chat_id, carousel_paths, f"📑 کاروسل چنداسلایدی اینستاگرام (4:5)\n\n{caption}")
                print(f"Sent carousel={r4.get('ok')}")
            r_cap = send_telegram_text(args.token, args.chat_id, caption)
            print(f"Sent copyable caption={r_cap.get('ok')}")
            story_cap = build_story_caption(story, max_chars=120)
            send_telegram_text(args.token, args.chat_id, f"📱 کپشن کوتاه استوری (حداکثر ۱۲۰ کاراکتر):\n{story_cap}")
            if r1.get("ok"):
                norm_key = re.sub(r"\W+", "", story["title"])
                if norm_key and norm_key not in seen_keys:
                    seen_keys.append(norm_key)

    if not args.dry_run:
        save_seen_stories(seen_keys)

    if args.with_roundup and len(stories) >= 2:
        roundup_paths = build_daily_roundup_carousel(stories, date_str, BASE_DIR)
        print(f"Generated daily roundup carousel ({len(roundup_paths)} slides)")
        if not args.dry_run and args.token and args.chat_id and roundup_paths:
            roundup_cap = (
                f"📰 ۳ خبر مهم امروز در دنیای فناوری و خودرو ({date_str})\n\n"
                "کدوم خبر براتون جذاب‌تر بود؟ شماره‌اش رو توی کامنت بنویسید!\n\n"
                "🆔 @fulloption.tech\n"
                "#فول_آپشن #تکنولوژی #خودرو #هوش_مصنوعی #موبایل"
            )
            r_ru = send_telegram_media_group(args.token, args.chat_id, roundup_paths, roundup_cap)
            print(f"Sent roundup carousel={r_ru.get('ok')}")
            send_telegram_text(args.token, args.chat_id, roundup_cap)


if __name__ == "__main__":
    main()
