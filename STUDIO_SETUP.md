# راهنمای راه‌اندازی استودیوی ویدیویی لوکال (FullOption.tech)

این ابزارها **خارج از مخزن `fulloption-tech-bot`** نصب می‌شوند تا گیت‌هاب و اکشن‌های روزانه سبک و تمیز بمانند.
روی هر سیستم جدید (مثلاً سیستم خانه)، همه‌چیز را در پوشه `scratch\` کنار `fulloption_tech` نصب کنید.

---

## ۱. ترکیب نهایی استودیو

| ابزار | مخزن گیت‌هاب | نقش در تولید ریلز | مسیر پیشنهادی |
|---|---|---|---|
| **OpenMontage** | [OpenMontageInc/OpenMontage](https://github.com/OpenMontageInc/OpenMontage) | پایپلاین تولید ویدیو، ابزارهای FFmpeg و کنترل کیفیت | `scratch\OpenMontage` |
| **Remotion 4.0.484** | [remotion-dev/remotion](https://github.com/remotion-dev/remotion) | موتور رندر اصلی با React / TypeScript (داخل `OpenMontage\remotion-composer`) | `scratch\OpenMontage\remotion-composer` |
| **lemo-opuscar** | [lemomo-ai/lemo-opuscar](https://github.com/lemomo-ai/lemo-opuscar) | ۹۹ سبک آماده فیلم و موشن‌گرافیک با کد (`STYLE.md` / `DIRECTOR.md`) | `scratch\lemo-opuscar` |
| **earshot** | [Leonxlnx/earshot](https://github.com/Leonxlnx/earshot) | تولید افکت صوتی سفارشی با کد (روی CPU، بدون مدل سنگین یا API) | `scratch\earshot` |
| **video-shotcraft** | [Vincentwei1021/video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) | ۱۲۴ کارت دستورالعمل شات، تایمینگ بیت و کامپوننت‌های آماده Remotion | `scratch\video-shotcraft` |

---

## ۲. پیش‌نیازها روی ویندوز
- **Python 3.11+**
- **Node.js** (`22.23.4+` / `24.22.1+` / `26.12.1+`)
- **FFmpeg** (اگر روی `PATH` نیست، می‌توانید باینری `imageio_ffmpeg` را داخل `C:\Users\utility\.local\ffmpeg\ffmpeg.exe` کپی و به `PATH` اضافه کنید.)

---

## ۳. دستورات نصب سریع (پاورشل)

### الف) OpenMontage + Remotion
اگر `git clone` کند بود، از zipball با `curl.exe` استفاده کنید:
```powershell
$scratch = "C:\Users\utility\.gemini\antigravity\scratch"
curl.exe -L --retry 5 -C - -o "$scratch\openmontage.zip" "https://github.com/OpenMontageInc/OpenMontage/archive/refs/heads/main.zip"
Expand-Archive "$scratch\openmontage.zip" -DestinationPath $scratch -Force
Rename-Item "$scratch\OpenMontage-main" "OpenMontage" -Force
Remove-Item "$scratch\openmontage.zip" -Force

cd "$scratch\OpenMontage"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade "pip>=26.2.2" "certifi>=2026.10.19"
.\.venv\Scripts\python.exe -m pip install pyyaml pydantic jsonschema python-dotenv Pillow numpy requests websockets
Copy-Item .env.example .env

cd "$scratch\OpenMontage\remotion-composer"
npm install --no-audit --no-fund
```

### ب) earshot (نسخه پایه CPU بدون PyTorch)
```powershell
$scratch = "C:\Users\utility\.gemini\antigravity\scratch"
curl.exe -L --retry 5 -C - -o "$scratch\earshot.zip" "https://github.com/Leonxlnx/earshot/archive/refs/heads/main.zip"
Expand-Archive "$scratch\earshot.zip" -DestinationPath $scratch -Force
Rename-Item "$scratch\earshot-main" "earshot" -Force
Remove-Item "$scratch\earshot.zip" -Force

$py = "$scratch\OpenMontage\.venv\Scripts\python.exe"
& $py -m pip install --no-cache-dir scipy soundfile soxr
"$scratch\earshot" | Set-Content "$scratch\OpenMontage\.venv\Lib\site-packages\earshot.pth" -Encoding ASCII
```

### پ) lemo-opuscar و video-shotcraft (نسخه سبک بدون ویدیوهای دمو)
به‌جای کلون ۲۱۰+ مگابایتی، فقط `STYLE.md`/`style.json` از `lemo-opuscar` (~۱.۲ مگابایت) و `SKILL.md` + `references/` + `template/src/` از `video-shotcraft` (~۱۵۸ فایل متنی) را با GitHub API / `raw.githubusercontent.com` دانلود کنید.

---

## ۴. تست سالم بودن استودیو
```powershell
$py = "C:\Users\utility\.gemini\antigravity\scratch\OpenMontage\.venv\Scripts\python.exe"
cd "C:\Users\utility\.gemini\antigravity\scratch\OpenMontage"
& $py -c "from tools.tool_registry import registry; registry.discover(); print('OK')"
& $py -m earshot.cli --help | Select-Object -First 5
```
