# NIFIEX VPN Release Publisher

سامانه انتشار خودکار نسخه‌های جدید سه پروژه در کانال تلگرام، فقط با **ربات تلگرام**:
- [v2rayNG](https://github.com/2dust/v2rayNG/releases)
- [v2rayN](https://github.com/2dust/v2rayN/releases)
- [Hiddify](https://github.com/hiddify/hiddify-app/releases)

## امکانات
- بررسی هر سه مخزن هر ۱۵ دقیقه و اجرای دستی از GitHub Actions
- انتشار پیام معرفی نسخه، وضعیت رسمی/آزمایشی، تاریخ و Changelog پیش از فایل‌ها
- ارسال هر فایل در یک پیام مستقل
- دانلود فایل از GitHub و آپلود واقعی آن با Telegram Bot API
- پشتیبانی از فایل‌های حجیم تا سقف ۲ گیگابایت با سرور رسمی Local Bot API
- بدون ورود به حساب شخصی، شماره تلفن، کد ورود یا Session تلگرام
- حفظ ترتیب APKهای v2rayNG و مرتب‌سازی فایل‌های v2rayN و Hiddify بر اساس پلتفرم
- حذف فایل‌های امضا، کلید عمومی و سورس‌کد
- جلوگیری از ارسال دوباره Releaseهای ثبت‌شده

## نقطه شروع آرشیو
- v2rayNG: از نسخه رسمی 2.3.15 به بعد
- v2rayN: از نسخه رسمی 7.25.6 به بعد
- Hiddify: از نسخه رسمی 5.9.15 به بعد

نسخه مبنا دوباره ارسال نمی‌شود؛ نسخه‌های جدیدتر، رسمی و آزمایشی، وارد صف می‌شوند.

## راه‌اندازی

### GitHub Secrets
در Repository → Settings → Secrets and variables → Actions این چهار Secret را تنظیم کنید:

- `TELEGRAM_BOT_TOKEN`: توکن ربات از BotFather
- `TELEGRAM_CHAT_ID`: آیدی عددی کانال یا `@ChannelUsername`
- `TELEGRAM_API_ID`: مقدار api_id از `https://my.telegram.org`
- `TELEGRAM_API_HASH`: مقدار api_hash از همان صفحه

**API_ID و API_HASH مشخصات اپلیکیشن هستند؛ به معنی ورود حساب شخصی نیستند و هیچ Session یا شماره تلفنی در پروژه استفاده نمی‌شود.**

ربات باید در کانال ادمین و دارای مجوز ارسال پیام و فایل باشد.

### مجوز GitHub Actions
در Settings → Actions → General → Workflow permissions گزینه **Read and write permissions** را فعال کنید تا شناسه نسخه‌های ارسال‌شده ذخیره شود.

### اجرا
در Actions گردش‌کار **NIFIEX VPN Releases to Telegram** را انتخاب و Run workflow را اجرا کنید. سپس هر ۱۵ دقیقه نسخه‌های تازه بررسی می‌شوند.

## فایل‌های بزرگ
Workflow در هر اجرا سرور رسمی Telegram Local Bot API را در همان runner اجرا می‌کند و پس از پایان job از بین می‌رود. فایل‌ها ابتدا از GitHub دانلود و سپس با توکن همان ربات به کانال آپلود می‌شوند. فایل‌های بیش از ۲ گیگابایت قابل آپلود نیستند و لینک رسمی آن‌ها اعلام می‌شود.
