# NIFIEX-v2rayNG-AutoUpdater

ارسال خودکار تمام انتشارهای مخزن `2dust/v2rayNG` به کانال تلگرام؛ شامل Stable و Pre-release.

## قابلیت‌ها
- بررسی GitHub هر ۱۵ دقیقه با GitHub Actions
- دریافت تمام Releaseها بدون فیلتر prerelease
- ارسال نام، تگ، تاریخ، توضیحات و Changelog
- ارسال تمام فایل‌های ضمیمه انتشار به‌صورت فایل تلگرام، اگر در سقف آپلود قرار گیرند
- فایل‌های بزرگ‌تر با لینک مستقیم رسمی GitHub ارسال می‌شوند
- جلوگیری از ارسال تکراری با ذخیره شناسه Releaseها در `data/sent_releases.json`
- اجرای دستی از تب Actions

## راه‌اندازی
1. دو Repository Secret با نام‌های `TELEGRAM_BOT_TOKEN` و `TELEGRAM_CHAT_ID` بسازید.
2. ربات را به کانال اضافه کنید و اجازه ارسال پیام و فایل بدهید.
3. از Settings → Actions → General → Workflow permissions گزینه Read and write permissions را فعال کنید.
4. در تب Actions گردش‌کار را فعال و یک بار Run workflow اجرا کنید.

## رفتار اجرای اول
برای جلوگیری از ارسال سیل پیام‌های آرشیوی، در اجرای اول فقط جدیدترین Release ارسال می‌شود. از اجرای بعدی، تمام Releaseهای جدید دیده‌نشده، شامل Pre-releaseها، به ترتیب زمانی ارسال می‌شوند.

## محدودیت فایل‌های بزرگ
فایل‌های بزرگ‌تر از ۴۹ MiB مستقیماً آپلود نمی‌شوند و لینک رسمی دانلودشان ارسال می‌شود.

## منبع
https://github.com/2dust/v2rayNG/releases
