Add a health page to Casetta Fit. Our monitoring app, Casetta Ops, will call it every 30 seconds. Change the repo only. Don't deploy, don't touch the live database, and don't change SECRET_KEY.

Fit now runs on aira-cc in /opt/CasettaFit, as service casettafit and user casettafit. Gunicorn listens on a Unix socket behind Nginx.

GET /healthz:
- No sign-in, no redirect, no side effects, and no session or cookie. It must answer within 2 seconds.
- Run a real query (SELECT 1) through SQLAlchemy.
- Working: 200 with {"status": "ok"}. Not working: 503 with {"status": "fail"}. Log the error, but never show its text in the answer.
- Always send the header Cache-Control: no-store.
- If the caller is on this machine, also return "db" ("ok" or "fail") and "version" (a short version string kept in one place in the code). Everyone else gets only "status".
- The caller is on this machine only if the X-Real-IP header is a loopback address (127.0.0.0/8 or ::1). Nginx sets that header. Don't use request.remote_addr, because it's empty on a Unix socket. If the header is missing or invalid, treat the caller as outside.
- No names, user counts or file paths.

Don't add a backup check, because Fit has no backup job yet.

Add tests for: working, database broken (503), outside caller, local caller, missing or invalid X-Real-IP, and no sign-in needed. Use a temporary database. Make one commit and change nothing else. Then tell me which files changed, the test results, and whether there are any new packages, settings or migrations.