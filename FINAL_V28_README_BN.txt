AYNOVA QORE V29 — DISTRIBUTOR-STYLE BILLING + PWA INTEGRATION
====================================================

এই ZIP-এ V28-এর সমন্বিত সোর্স কোড, SQLite database, HTML templates এবং offline check script রয়েছে। মূল aynova.db-তে বর্তমানে কোনো medicine/supplier/purchase/sales/customer/expense sample row নেই; তাই বাস্তব বিক্রয়/ক্রয় workflow-কে sample data দিয়ে end-to-end যাচাই করা হয়নি। নিজের আসল ডেটা ব্যবহারের আগে database-এর আলাদা backup রাখুন।

সমন্বিত মডিউল
-------------
- Medicine / stock management
- Purchase, supplier ledger, supplier payment allocation ও purchase return
- Sales & billing এবং sales return/refund (returned stock quarantine-এ থাকে; স্বয়ংক্রিয়ভাবে বিক্রিযোগ্য stock-এ ফেরে না)
- Customer management ও customer due/collection
- Expense management ও Profit & Loss report
- GST settings / purchase tax register (পূর্ণ GSTR-1/3B filing নয়)
- Barcode/SKU ও print templates
- Dashboard, user login, admin/staff management
- SQLite database এবং backup/restore utility

V28-এ সম্পন্ন করা অতিরিক্ত কাজ
-----------------------------
- App debug mode বন্ধ করা হয়েছে।
- Local install-এ session secret key restart-এর পরও স্থায়ী রাখার ব্যবস্থা যোগ হয়েছে (.aynova_secret_key প্রথম চালুর সময় তৈরি হবে; এটি কাউকে দেবেন না)। Managed deployment-এ AYNOVA_SECRET_KEY environment variable ব্যবহার করুন।
- Backup filename-এ microsecond timestamp যোগ হয়েছে, যাতে একই সেকেন্ডে backup ও restore-এর safety backup একই ফাইল overwrite না করে।
- integration_check.py যোগ হয়েছে: isolated DB migration/idempotence, foreign-key check, Jinja template parse এবং temporary database-এ backup/restore round-trip পরীক্ষা করে।

যাচাইয়ের ফলাফল
---------------
- Python compile: PASS (12টি Python file)
- SQLite integrity: PASS
- DB migration idempotence: PASS
- SQLite foreign-key check: PASS
- HTML/Jinja template parse: PASS (31টি template)
- Backup + restore round-trip: PASS (temporary test DB)
- Flask app/browser route integration: NOT RUN — এই build environment-এ Flask/werkzeug ইনস্টল নেই এবং network বন্ধ; তাই route test করা যায়নি।
- Android/Termux device test: NOT RUN
- Physical barcode scanner / 58mm / 80mm printer test: NOT RUN
- Real purchase-to-stock-to-sale-to-return-to-ledger accounting reconciliation: NOT RUN; bundled database-এ sample transaction নেই।

চালানোর নিয়ম (Android/Termux বা কম্পিউটার)
-----------------------------------------
1. ZIP extract করুন। aynova ফোল্ডারে প্রবেশ করুন।
2. Python ও pip উপলব্ধ আছে নিশ্চিত করুন।
3. Dependency install: pip install -r requirements.txt
4. Basic check: python final_check.py
5. Extended offline check: python integration_check.py
6. App start: python app.py
7. একই ডিভাইসের browser-এ http://127.0.0.1:5000 খুলুন। অন্য ডিভাইস থেকে ব্যবহার করলে একই Wi-Fi/LAN-এর local IP ও port 5000 ব্যবহার করতে হবে।
8. প্রথমবার /setup-এ Admin account তৈরি করুন। Username 4–32 অক্ষর; password কমপক্ষে 10 অক্ষর। Password নিরাপদে সংরক্ষণ করুন।

Backup / Restore
----------------
- Backup: python backup_restore.py backup
- Backup list: python backup_restore.py list
- Database check: python backup_restore.py check
- Restore: python backup_restore.py restore backups/<backup-file>.db
Restore-এর আগে app বন্ধ করুন। Restore confirmation-এ RESTORE লিখুন। Backup ফাইল ফোনের বাইরে নিরাপদ স্থানে কপি রাখুন।

গুরুত্বপূর্ণ
------------
এটি সমন্বিত handoff build; বাস্তব pharmacy-তে production-ready বলে প্রত্যয়ন করা হচ্ছে না। Browser/route, Android, scanner, printer এবং হিসাবের end-to-end পরীক্ষা বাস্তব ডিভাইসে করতে হবে। GST statutory filing, drug licensing compliance, staff permission policy ও printed invoice format স্থানীয় নিয়ম/প্রয়োজন অনুযায়ী যাচাই করুন।


V29 Billing update (13-12-2026)
------------------------------
- Distributor-style invoice columns: product, batch, expiry, HSN, quantity, free quantity, rate, GST, SGST, CGST and net amount.
- Bill discount percentage and amount calculation.
- GST rate selection per line: 0%, 5%, 12%, 18%, 28%. Verify each medicine tax classification before use; software does not decide the legally applicable rate.
- Free quantity is deducted from stock.
- PWA install support merged from ERP PWA patch. App still requires the local Termux server to be running.
- Existing sales records remain compatible through additive SQLite migrations.
- Not yet device-certified: test on a backup database, Android Chrome, printer and real transactions before live use. GST invoice compliance and HSN/rates must be verified by the pharmacy/accountant.
