# Learning note 03: Accounts, the ledger and P&L (Milestone 3)

Two topics that look unrelated but share one idea: **never trust state you can't rebuild or
verify.** Login sessions are verified on every request; portfolio numbers are rebuilt from an
append-only ledger.

Read with the code open. Each section ends with **Try it**.

---

## Part A: Authentication

### 1. Passwords (`app/core/security.py`)

The server never stores a password, only an **Argon2id hash**: salted (two equal passwords give
different hashes) and deliberately slow and memory-hungry, so an attacker who steals the database
can try only a few thousand guesses per second per GPU instead of billions.

Password policy follows NIST SP 800-63B: **length beats complexity rules.** We require 10+
characters and reject obvious junk (your email, `aaaaaaaaaa`), but don't demand `P@ssw0rd!`
patterns. Those make people write passwords down without making them stronger.

Login gives the **same message and the same timing** for "no such user" and "wrong password".
When the email is unknown we still verify against a dummy hash, otherwise the faster response
would reveal which emails are registered (*user enumeration*).

### 2. Two tokens, two jobs (`app/core/tokens.py`)

| | Access token | Refresh token |
|---|---|---|
| What | signed JWT (`header.payload.signature`) | 256 random bits |
| Lifetime | 15 minutes | 7 days, **rotated on every use** |
| Lives in | browser memory (a JS variable) | `HttpOnly; SameSite=Strict` cookie, path `/api/v1/auth` |
| Sent | `Authorization: Bearer …` on every API call | only to `/auth/refresh` and `/auth/logout` |
| Server stores | nothing (stateless) | SHA-256 hash, so it can be revoked |

Why both? A JWT is checked with maths alone (HMAC signature + `exp`), with no database hit, but
it **cannot be revoked** before it expires. So it is kept short. The refresh token is the
revocable, long-lived half.

Why memory and not `localStorage`? Any script on the page can read `localStorage`, so a single
XSS bug would leak a token. `HttpOnly` cookies are invisible to JavaScript. After a reload the
memory is empty, and the app calls `/auth/refresh` to get a new access token from the cookie.

`SameSite=Strict` + a narrow `path` is the CSRF defence: another website cannot make your browser
send the cookie, and the cookie never travels with ordinary API calls.

Decoding pins the algorithm (`algorithms=["HS256"]`). Libraries that trusted the token's own
`alg` header once accepted `"alg": "none"` tokens with no signature. `test_forged_tokens_are_rejected`
tries exactly that.

### 3. Rotation and reuse detection (`app/services/auth_service.py`)

Each refresh **revokes** the presented token and issues a new one in the same *family* (one
login). If a revoked token is ever presented again, two parties hold copies: the user and a
thief. The server cannot tell which is which, so it revokes **the whole family** and both must
sign in again. This is the RFC 9700 recommendation.

A consequence the frontend must respect: **two refreshes must never run in parallel**, or the
second looks like theft. `refreshSession()` in `frontend/src/api/auth.ts` is *single-flight*:
concurrent callers share one promise. React StrictMode mounts components twice in development,
which made this a real bug to design against, not a theoretical one.

### 4. Authorization: 401, 403, 404

* **401** "who are you?": no token, expired, forged.
* **403** "I know you, but no": a USER calling admin-only `sync-all`.
* **404** for *someone else's portfolio*, not 403. A 403 would confirm the id exists. Every
  repository query takes the owner id (`get_owned_portfolio(id, owner_id)`): there is no function
  that loads a portfolio without one, so the check can't be forgotten.
  `test_other_users_get_404_everywhere` hits **every** portfolio endpoint as the wrong user.

The role is read from the database on every request, not trusted from the token, so a demoted or
deactivated user loses access at once.

**Try it:** in Swagger, log in, click *Authorize*, call `GET /auth/me`. Then edit one character of
the token and call it again.

---

## Part B: The ledger

### 5. Ledger as source of truth

`transactions` is **append-only**. Holdings, cash and P&L are *projections*: derived data that
can be thrown away and rebuilt. A mistake is fixed with a **reversal**: a new row pointing at the
original, which is flagged `REVERSED`. Nothing is edited or deleted, so the history explains
every number (the same principle as double-entry bookkeeping and bank statements).

Cash is not a stored balance. It is `SUM(cash_ledger_entries.amount)`, itemised as principal,
fee and tax. A stored running balance would be a second truth that could disagree.
`GET /portfolios/{id}/reconcile` replays the ledger and compares it with the stored projections.

### 6. Average cost and P&L: the worked example

Indian broker P&L screens use **weighted average cost**. Charges paid on purchase (brokerage,
STT, stamp duty, GST) are part of the cost. On a sale, cost leaves **in proportion** to the
quantity sold, and average cost does not change.

| # | Date | Event | Cash | Qty | Total cost (avg) |
|---|---|---|---|---|---|
| 1 | 01-01 | Deposit ₹1,00,000 | 1,00,000 | | |
| 2 | 01-02 | Buy 10 @ 2,500 + ₹20 fees → cost 25,020 | 74,980 | 10 | 25,020 (2,502) |
| 3 | 01-03 | Buy 10 @ 2,600 + ₹20 fees → cost 26,020 | 48,960 | 20 | 51,040 (2,552) |
| 4 | 02-01 | Sell 5 @ 2,800, fees 15, taxes 14 | 62,931 | 15 | 38,280 (2,552) |
| 5 | 03-01 | Dividend ₹150, TDS ₹15 | 63,066 | | |
| 6 | 04-01 | Split 1:2 (ratio 2) | | 30 | 38,280 (1,276) |
| 7 | 05-01 | Withdraw ₹10,000 | 53,066 | | |

Step 4 in detail:
* proceeds = 5 × 2,800 − 15 − 14 = **13,971**
* cost removed = 51,040 × 5/20 = **12,760** (= 5 × average 2,552)
* realized P&L = 13,971 − 12,760 = **+1,211**

At a mark of ₹1,300: market value 30 × 1,300 = 39,000, so **unrealized = 39,000 − 38,280 = +720**.
Check the whole thing: total value 53,066 + 39,000 = 92,066; money put in 90,000; total P&L
**2,066 = 1,211 realized + 720 unrealized + 135 dividends**. These exact numbers are asserted in
`tests/unit/test_ledger_engine.py`, in `tests/integration/test_portfolio_api.py`, and in the
frontend test.

Why remove cost *proportionally* instead of `quantity × average_cost`? With 3 shares at a total
cost of ₹3,001, the average is 1,000.333… Selling one share at a time and subtracting a rounded
average leaves paise behind. Proportional removal ends at exactly zero
(`test_average_cost_does_not_drift_over_many_partial_sells`).

*Tax note:* for capital-gains tax, Indian law uses FIFO per lot (and grandfathering rules for
pre-2018 holdings), not average cost. This app reports broker-style average-cost P&L and is not a
tax calculator.

### 7. Valid at every point in time

The ledger must make sense on **every date**, not just today. Example:
deposit 1,000 (Jan 1) → buy 800 (Mar 1). Today cash is 200. Is a withdrawal of 500 dated Feb 1
fine? Today's balance can't answer that. Replaying in date order shows Feb 1 then has 500, and
the Mar 1 buy fails. So **every write replays the whole ledger with the change** and rejects it,
naming the date where it breaks. The same check protects reversals: you can't reverse the
deposit that funded later purchases.

Ordering within a day uses `sequence`, an identity column. UUIDs are random and `now()` is the
same for every row in one database transaction, so neither can order same-day entries.

Replaying everything on each write is O(n). For a personal portfolio (thousands of rows) that
takes milliseconds. Brokers with millions of rows use checkpoints (snapshots) and replay from the
last one. This design can add that later without changing the rule.

### 8. Concurrency: the row lock

Two "buy" requests arrive together, each for most of the cash. Both read cash = enough, both
insert: overdrawn. `SELECT … FOR UPDATE OF portfolios` locks the portfolio row until commit, so
the second request waits and then sees the first one's purchase. (`OF portfolios` matters:
Postgres refuses to lock the optional side of the outer join that loads the benchmark. The tests
caught this.)

### 9. Money in code and over the wire

* `Decimal` everywhere in the ledger; `NUMERIC` in Postgres. Values are **quantised to the column
  scale before use**, so the replay, the stored row and the API response hold the same number.
* JSON carries money as **strings** (`"1341.6000"`). A JSON number becomes a float in JavaScript.
  The frontend parses only for display and sends user input back as the typed string.
* No price, no value. If an open holding has no stored close, market value and P&L are `null`
  (shown as "—") and the holding is listed in `missing_prices`. A guessed value would silently
  corrupt every downstream number.

### 10. Guard rails for humans

The trade price is compared with the stored close for that day. More than 10% away gets a
warning ("13416 is 900% away from the close of 1341.60"), but the trade is still recorded:
prices can legitimately differ (an intraday spike, a block deal), and the user decides. The fix
for a real typo is a reversal, which keeps the audit trail.

**Try it:** record a deposit, a buy, then *reverse the deposit*. Read the error. Then open
`/api/v1/portfolios/{id}/reconcile` in Swagger.

---

## Self-check questions

1. Why is a stolen access token less dangerous than a stolen refresh token, and why is the
   refresh token still the one in the safer storage?
2. What would break if `refreshSession()` were not single-flight?
3. Why does another user's portfolio return 404 and not 403?
4. You bought 10 @ 100 and 10 @ 200, then sold 10 @ 180 with no charges. What are average cost,
   realized P&L and remaining total cost? (Answer: 150; +300; 1,500.)
5. Why can a withdrawal that today's cash balance easily covers still be rejected?
6. A 1:1 bonus issue: what `split_ratio` do you enter, and what happens to average cost?
