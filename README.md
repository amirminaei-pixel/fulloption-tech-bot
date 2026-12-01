# ربات تولید محتوای اینستاگرام FullOption.tech (GitHub Actions)

این پروژه به‌صورت خودکار خبرهای روز **خودرو، موبایل و هوش مصنوعی** را دریافت کرده، پست (`4:5`)، استوری (`9:16`) و کپشن آماده اینستاگرام را می‌سازد و در کانال پنل تلگرام (`fulloption.tech panel`) ارسال می‌کند.

## راه‌اندازی در ۴ قدم

1. **ساخت مخزن خصوصی (Private Repository) در GitHub:**
   - یک مخزن جدید و جداگانه با نام مثلاً `fulloption-tech-bot` (با تیک **Private**) بسازید.

2. **آپلود فایل‌های پوشه `fulloption_tech`:**
   - تمام فایل‌های این پوشه (`fulloption_ig.py`، `requirements.txt`، `fulloption_logo.jpg`، پوشه `fonts/`، پوشه `logos/` و `.github/workflows/fulloption-daily.yml`) را در مخزن آپلود کنید.

3. **تنظیم GitHub Secrets:**
   - در مخزن به مسیر `Settings` ⬅️ `Secrets and variables` ⬅️ `Actions` ⬅️ `New repository secret` بروید و این دو مورد را اضافه کنید:
     - **Name:** `BOT_TOKEN`  
       **Value:** `9135458767:AAFip7zAr-CFJpKelMXxaF4oh-wy6zeTvfI`
     - **Name:** `FULLOPTION_CHAT_ID`  
       **Value:** `-1005661200404`

4. **تست دستی اولیه:**
   - به تب **Actions** بروید، روی **FullOption.tech Auto IG Publisher** کلیک کنید و **Run workflow** را بزنید. به‌صورت خودکار هر روز ساعت **۱۰:۰۰** و **۱۷:۰۰** به وقت تهران اجرا می‌شود.
