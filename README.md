# Championz Elo Monitor

سكريبت بيراقب جيلد **ChampionZ** على `https://electus.online/en/guild/ChampionZ` كل ساعة، بيسجّل الـ Elo بتاع كل لاعب، وبيحسب:

- كل لاعب زاد كام في كل ساعة (من ساعة كام لكام).
- مين اللي عمل Elo النهارده.
- مين "نايم" النهارده (الـ Elo بتاعه مازادش من بداية اليوم).
- آخر مرة كل لاعب زاد فيها Elo.

كل البيانات بتتخزن محليًا في SQLite (`data/elo.db`) من غير أي خدمات خارجية.

## الموقع المنشور (مجاني)

- الرابط العام: **https://mahmoudsaadlebda1997.github.io/championz-elo/**
- الموقع ثابت (GitHub Pages) ومبني من فولدر `docs/`.
- **GitHub Actions** بيشغّل `python monitor.py collect --no-dashboard` + `python monitor.py build-site` **كل ساعة** (ملف `.github/workflows/hourly.yml`)، وبعدها بيعمل commit تلقائي لـ `data/elo.db` و `docs/` فالموقع بيتحدث لوحده.
- زر **فحص Elo الآن** في الموقع بيحاول يجيب أحدث Elo مباشرة من Electus (عن طريق بروكسي قراءة عام)، ولو الفحص المباشر مش متاح من المتصفح بيوريك آخر قراءة محفوظة.
- كل الأوقات والتقارير بتتحسب بتوقيت القاهرة (`Africa/Cairo`).

## التشغيل السريع

```powershell
cd C:\laragon\www\championz-elo

# سجّل قراءة دلوقتي (أول قراءة = baseline)
python monitor.py collect

# شوف تقرير النهارده: مين عمل Elo ومين نايم
python monitor.py today

# آخر القراءات
python monitor.py history --limit 24

# اعمل ملف الداشبورد HTML
python monitor.py dashboard

# شغّل داشبورد لايف على http://127.0.0.1:8765
python monitor.py serve
```

الداشبورد بيتولد تلقائيًا في `data/report.html` بعد كل `collect`، وبيتحدث كل 60 ثانية لما يكون مفتوح.

## المراقبة كل ساعة (Windows Task Scheduler)

شغّل مرة واحدة:

```powershell
powershell -ExecutionPolicy Bypass -File "C:\laragon\www\championz-elo\install_task.ps1"
```

ده بيسجّل مهمة اسمها **Championz Elo Hourly** بتشتغل كل ساعة وتاخد قراءة وتكتب اللوج في `data/logs/monitor.log`.

- تشغيل يدوي فوري:
  ```powershell
  powershell -ExecutionPolicy Bypass -File "C:\laragon\www\championz-elo\run_hourly.ps1"
  ```
- إلغاء المهمة:
  ```powershell
  powershell -ExecutionPolicy Bypass -File "C:\laragon\www\championz-elo\uninstall_task.ps1"
  ```
- تتأكد إنها متسجلة:
  ```powershell
  Get-ScheduledTask -TaskName "Championz Elo Hourly"
  ```

> **مهم:** أول قراءة بتتسجل كـ baseline ومفيش تغييرات تظهر إلا بعد القراءة اللي بعدها. يعني بعد أول ساعة هتبدأ تشوف مين زاد كام.

## معنى "نايم"

- **عمل Elo:** الـ Elo بتاعه زاد عن آخر قراءة قبل بداية اليوم.
- **نايم:** موجود في الجيلد لكن الـ Elo بتاعه مازادش خالص النهارده (التغير = 0).
- **نزل Elo:** الـ Elo بتاعه قلّ عن بداية اليوم.

## الإعدادات (اختيارية)

| المتغير | القيمة الافتراضية | الوصف |
|---|---|---|
| `CHAMPIONZ_URL` | رابط جيلد ChampionZ | لو عايز تراقب جيلد تاني |
| `CHAMPIONZ_DB` | `data/elo.db` | مكان قاعدة البيانات |
| `CHAMPIONZ_DASHBOARD` | `data/report.html` | مكان ملف الداشبورد |
| `CHAMPIONZ_PORT` | `8765` | بورت الداشبورد |

مثال لمراقبة جيلد تاني:

```powershell
python monitor.py collect --url "https://electus.online/en/guild/GuildName"
python monitor.py today --json
```

## تخزين البيانات

- `snapshots`: قراءة كل ساعة (الوقت، عدد الأعضاء، إجمالي Elo).
- `member_snapshots`: قراءة كل لاعب في كل snapshot (Level, Item Points, Elo, Grant).
- `data/cookies.json`: كوكي الـ anti-bot لو الموقع طلبه (بيتحل تلقائيًا بـ openssl).
- `data/logs/monitor.log`: لوج التشغيل بالساعة.

## هيكل المشروع

```
championz-elo/
├── monitor.py              # CLI الرئيسي
├── championz_elo/
│   ├── client.py           # fetch + anti-bot challenge + parser
│   ├── db.py               # SQLite schema & queries
│   ├── reports.py          # حساب الفروقات والتقارير
│   ├── tz.py               # توقيت القاهرة للتقارير
│   └── dashboard.py        # داشبورد HTML + سيرفر
├── docs/                   # الموقع الثابت المنشور على GitHub Pages
├── .github/workflows/      # تشغيل تلقائي كل ساعة
├── run_hourly.ps1          # تشغيل القراءة + اللوج
├── install_task.ps1        # تسجيل مهمة كل ساعة
├── uninstall_task.ps1      # إلغاء المهمة
├── run.bat                 # اختصار لـ python monitor.py
└── data/                   # قاعدة البيانات والتقارير (بتتولد تلقائيًا)
```

## ملاحظات

- السكريبت بيستخدم Python 3.10+ بمكتبات stdlib فقط (مفيش `pip install`).
- لو الموقع رجّع تحدي anti-bot، السكريبت بيحله تلقائيًا باستخدام `openssl` الموجود مع Laragon.
- لو الموقع غيّر شكل الصفحة، هيظهر خطأ واضح في اللوج ومش هيسجّل قراءة ناقصة.
