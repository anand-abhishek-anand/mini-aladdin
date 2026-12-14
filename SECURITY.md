# Security

This is an educational prototype by one person. It has automated security checks but no independent
audit. Do not keep real financial records in an installation that strangers can reach.

**Reporting a problem:** use "Report a vulnerability" on the repository's Security tab, not a public
issue.

## What protects what

| Threat | Protection | Where |
|---|---|---|
| Guessing passwords | Argon2id; limits per address, per address and account, and per account; the same answer for "no such user" and "wrong password" | `core/ratelimit.py`, `services/auth_service.py` |
| A stolen session | 15-minute access token kept in memory; refresh token in an `HttpOnly`, `Secure`, `SameSite=Strict` cookie, changed on every use; reuse of an old one ends the session | `services/auth_service.py` |
| Reading other people's data | Every query is filtered by owner; someone else's id answers "not found" | `repositories/` |
| Injected scripts (XSS) | React escapes text; a Content-Security-Policy allows scripts only from this site | `frontend/nginx.conf` |
| Hostile files | Type checked against the content; PDFs are read in a separate process with limits on time, memory, pages and text, and without secrets | `ai/rag/` |
| Text that gives the AI orders | The model that can call tools never sees document text; no tool changes data | `ai/agents/assistant.py` |
| Formulas in exported files | Text can never become a formula in Excel or CSV | `reports/` |
| One user exhausting the site | Limits on requests, calculations, price updates, uploads, questions, portfolios | `core/ratelimit.py`, `api/deps.py` |
| A hole in the app | Unprivileged user, read-only files, no Linux capabilities, a database user without administrator rights | `docker-compose.prod.yml` |
| Secrets in git | `.env*` is ignored; every commit is scanned in CI | `.github/workflows/ci.yml` |

## Known limits

* **Registering reveals whether an email has an account** ("already exists"). Avoiding that needs email
  confirmation, which this app does not send. The limit on new accounts slows down such checks.
* Signing out everywhere leaves an access token valid for up to 15 minutes.
* No two-factor sign-in and no password reset.
* Limits count an address. People behind one address share them, and an attacker with many addresses
  gets more attempts.
* Outside AI apps (MCP) read documents and choose tools with the same model, so the wall described in
  learning note 09 does not exist there.
* Backups are not encrypted.
* On Gemini's free tier, Google may use the questions and figures sent to it.
