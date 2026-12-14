# Learning note 11: From "it works" to "it can be left alone" (Milestone 11)

The app works. This milestone asks other questions: what can a stranger do to it, what happens when
the disk dies, and how do we know that next month's change breaks nothing?

The starting point was one decision: **anyone may sign up**. That changes what "safe" means. Until now a
signed-in user was somebody you trust. From now on a signed-in user is a stranger with an account.

Read with the code open: `app/core/ratelimit.py`, `app/ai/rag/pdf_worker.py`,
`docker-compose.prod.yml`, `docker/backup/`, `.github/workflows/ci.yml`.

---

## 1. Ask what each door costs

I went through every endpoint that changes or calculates something and asked: *what if a stranger calls
this ten thousand times, or with the worst possible input?*

| Found | Why it matters | Now |
|---|---|---|
| Any user could add an instrument with an invented name and sector | The list is shared: your risk page would use a stranger's "sector" | Administrators only |
| Unlimited password guesses | Argon2 makes one guess slow, not a million guesses impossible | Three limits |
| Everyone shares one Gemini key | One person could use up the day for all | A limit per person and for the site |
| Price updates ask Yahoo from our address | Yahoo blocks the address, and nobody gets prices | A limit per person and for the site |
| A PDF is read inside the server | A crafted file can keep a thread busy for hours | Its own process, stopped after 30 s |

The first one is the most instructive. The endpoint *did* check that you are signed in. It was correct
when it was written, and the new decision made it wrong.

## 2. Counting requests

"10 attempts per 15 minutes" needs a counter with an expiry date. Redis does that in two commands:
add one, and forget it after 900 seconds.

**By what do you count?** Each choice alone fails:

* *By address:* someone with a thousand addresses gets a thousand times the attempts.
* *By account:* anyone can lock you out of your own account by typing wrong passwords for it.

So there are three counters: address, address and account together, and account alone with a high limit.

**What is the address?** Behind a proxy, the server sees only the proxy. The proxy adds the header
`X-Forwarded-For: <visitor>`. But a visitor can send that header too! If the server believes it, every
guess can come from a "new" address. So two things are needed: the proxy *replaces* the header, and the
server believes it only from the proxy. I tested it by guessing with eleven invented addresses; the
limit still held.

Before this milestone, our audit log recorded the address of the nginx container for every sign-in. Nobody
noticed, because nothing used it.

**What if Redis fails?** The cache simply stops caching. A limit must not simply stop limiting, so each
process then counts for itself. This is the difference between *failing open* and *failing closed*, and
you have to choose it for every protection.

## 3. Many thin walls

Assume that one protection fails. What does the attacker get?

* **The browser** runs scripts only from our own site (Content-Security-Policy). An injected script does
  nothing. The browser tests run under the same policy, read from the same file, so a page that breaks it
  fails the tests.
* **The app's container** has read-only files, an unprivileged user and no Linux capabilities.
* **The database user** owns the app's tables and nothing else. A PostgreSQL administrator can start
  programs on the server through SQL. The app used to connect as one.
* **The network:** only Caddy has an open port. The database cannot reach the internet, or be reached.
* **The PDF process** starts with an empty environment. If a file takes it over, there is no key to steal.

None of these is perfect, and each is cheap. Together they turn "one bug" into "several bugs at once".

## 4. A backup is a restore you have tried

Writing the backup was the easy part. Trying the restore found the real problem: the backup service was set to
wait for the app, so the restore command *started the app again* and then refused, because the database
was in use. On the day you need it, that is a bad discovery.

How it works now:

* `pg_dump` sees one consistent moment, while the app keeps running.
* A backup gets its real name only when it is complete, readable and has checksums.
* The restore loads into a **new** database and swaps the names at the end. Until then nothing is lost,
  and the old one is kept.
* "Every day at 02:00" fails on a laptop that sleeps at night. The rule is "if there is none today yet".

What I tested: deleted transactions came back; a file with one changed byte was refused; a database in use
was refused; a development backup opened in production, models included.

**Not solved:** the backups are on the same disk as the data. They protect against mistakes, not against a
stolen laptop.

## 5. Checks that run without you

Continuous integration (CI) means: on every push, a clean computer somewhere fetches the code and runs all
checks. "Clean" is the point. Your laptop has an `.env`, a filled database and packages you forgot about.

The workflow has five jobs: backend, frontend, the browser test, the production installation (it starts
everything, makes a backup and restores it), and security (secrets in any commit, packages with known
weaknesses).

Two details:

* **Every commit is scanned for secrets, not only the newest.** Deleting a key in a later commit does not
  remove it. In a public repository it is found by robots within minutes, and the only cure is a new key.
* **Foreign actions are pinned to a commit**, `actions/checkout@3d3c42e…`, not `@v7`. Their owner can move
  a tag to other code, and that code runs in your repository.

**The first runs on GitHub failed, and each time something was wrong.** First, the browser job lacked a package
that was simply present on the laptop. Then two pages were 25 pixels too wide for a phone: GitHub's machine has
another, wider font, and so do many phones. The laptop could never have shown that. The test now checks
every page with widened text as well.

## 6. Two installations from one code

Development and production differ only in settings (see the table in `docs/DEPLOYMENT.md`). The rule: **the
same image, different environment variables**. If production needed other code, we would test one thing and
run another.

Secrets are created by a script, not chosen by a person, and the script refuses to overwrite them: a
database keeps the password it was created with.

---

## Self-check questions

1. A limit of 10 per 15 minutes uses fixed windows. How many guesses are possible within two minutes?
2. Why is the limit checked *before* the password, although most attempts are honest?
3. An office with 200 people shares one address. Which of our limits could hurt them?
4. The cache fails open, the limits do not. What about the Content-Security-Policy in an old browser?
5. Someone finds a way to run any SQL through the app. What can they still do, and what not any more?
6. Why is it not enough that the backup file exists and is not empty?
7. You pushed your Gemini key by accident and deleted it one minute later. What do you do first?
8. The CI is green. Name two things that can still be broken in production.
