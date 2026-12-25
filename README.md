# Championz Elo Monitor

سكريبت بيراقب جيلد **ChampionZ** على `https://electus.online/en/guild/ChampionZ` **كل 31 دقيقة**، بيسجّل الـ Elo بتاع كل لاعب، وبيحسب:

- كل لاعب زاد كام عن **آخر ريسيت** (آخر قراءة قبل بداية اليوم).
- **إجمالي اللي زاد النهارده** = مجموع زيادات اللاعبين (مش إجمالي Elo الجيلد).
- **إجمالي اللي زاد كل يوم** في أرشيف يومي.
- مين "نايم" النهارده (مازادش خالص من آخر ريسيت).
- آخر مرة كل لاعب زاد فيها Elo.
- حركة الزيادة مع كل قراءة (كل 31 دقيقة).

> إجمالي Elo الجيلد معروض في الموقع للعلم بس ومكتوب جنبه **"مش العدد الحقيقي"** لأنه مجموع اللاعبين الظاهرين في صفحة الجيلد فقط وبيتأثر باللاعبين اللي مش أونلاين/مش في الجيلد؛ التركيز الأساسي على مقدار الزيادة.

كل البيانات بتتخزن محليًا في SQLite (`data/elo.db`) من غير أي خدمات خارجية.

## الموقع المنشور (مجاني)

- الرابط العام: **https://mahmoudsaadlebda1997.github.io/championz-elo/**
- الموقع ثابت (GitHub Pages) ومبني من فولدر `docs/`.
- **GitHub Actions** بيشغّل `python monitor.py collect --no-dashboard` + `python monitor.py build-site` **كل 31 دقيقة تقريبًا** (بعد تحديث Electus اللي بيحصل كل 30 دقيقة: الساعة :01 و :32) — ملف `.github/workflows/elo-check.yml`، وبعدها بيعمل commit تلقائي لـ `data/elo.db` و `docs/` فالموقع بيتحدث لوحده.
- خانة **اسم الجيلد** في الموقع (الافتراضي `ChampionZ`) بتعمل فحص مباشر لأي جيلد تكتبه عن طريق بروكسي قراءة عام (Microlink / AllOrigins / CodeTabs)، وأول فحص لأي جيلد جديد بيتحفظ كبداية اليوم في المتصفح؛ ولو الفحص المباشر مش متاح بيوريك آخر قراءة محفوظة.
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

## المراقبة كل 31 دقيقة (Windows Task Scheduler)

شغّل مرة واحدة:

```powershell
powershell -ExecutionPolicy Bypass -File "C:\laragon\www\championz-elo\install_task.ps1"
```

ده بيسجّل مهمة اسمها **Championz Elo Every 31 Minutes** بتشتغل كل 31 دقيقة وتاخد قراءة وتكتب اللوج في `data/logs/monitor.log` (وبيشيل أي مهمة قديمة زي `Championz Elo Hourly` أو `Championz Elo Every 10 Minutes` لو موجودة).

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
  Get-ScheduledTask -TaskName "Championz Elo Every 31 Minutes"
  ```

> **مهم:** أول قراءة بتتسجل كـ baseline ومفيش تغييرات تظهر إلا بعد القراءة اللي بعدها. يعني بعد أول 31 دقيقة هتبدأ تشوف مين زاد كام.

## معنى "نايم" و"آخر ريسيت"

- **آخر ريسيت:** آخر قراءة اتسجلت قبل بداية اليوم (بتوقيت القاهرة).
- **الزيادة:** الفرق بين Elo اللاعب دلوقتي وآخر ريسيت.
- **إجمالي الزيادة:** مجموع زيادات كل اللاعبين النهارده (مش إجمالي Elo الجيلد).
- **نايم:** موجود في الجيلد لكن مازادش خالص من آخر ريسيت (الزيادة = 0).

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
