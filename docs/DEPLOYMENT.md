# Deployment, backups and updates

Two separate installations can live on one computer:

| | Development (`docker-compose.yml`) | Production (`docker-compose.prod.yml`) |
|---|---|---|
| Address | http://localhost:3000 | https://localhost, or your domain |
| Settings | `.env` | `.env.production` |
| Open ports | app, database, Redis, MLflow (this computer only) | 80 and 443 only |
| API description (`/docs`) | yes | no |
| Database user of the app | administrator | its own, without administrator rights |
| Files in the app's container | writable | read-only |

They have different databases. Docker needs about 1.2 GB of memory for either one, and more while
models are trained. With 3 GB or less, run one at a time.

## On this laptop

```powershell
py -3.12 scripts/make_production_env.py
```

This writes `.env.production` with new random secrets and prints the backup folder. Put a copy of the
file in a password manager: **it is not in the backups**. To use the assistant, add your
`GEMINI_API_KEY` to it.

```powershell
docker compose stop
```

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production up -d --build
```

Open https://localhost. The browser warns about the certificate, because it comes from a private
authority inside the Caddy container and not from a public one. For your own computer you can go
past the warning. To remove it, copy the authority's certificate out and import it under "Trusted
Root Certification Authorities" (Windows: double-click the file, Install Certificate). Only do that
with a certificate you copied out yourself: your computer will trust everything it signs.

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production cp caddy:/data/caddy/pki/authorities/local/root.crt .\root.crt
```

Make your account an administrator, then load prices and train the models:

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production exec worker python -m app.cli set-role you@example.com ADMIN
```

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production exec worker python -m app.cli sync-all
```

```powershell
docker compose -f docker-compose.prod.yml --env-file .env.production exec worker python -m app.cli train-models
```

Or bring everything over from development: see "Moving to another installation".

## On a Linux server

Not tried yet on a rented server; the same files run in the GitHub checks on Linux.

1. A server with 4 GB of memory, Docker with the compose plugin, and a domain whose DNS record points
   to it. Allow only ports 22, 80 and 443 in the provider's firewall.
2. Clone the repository and run `python3 scripts/make_production_env.py --site invest.example.com`.
   This also opens the site to the network and tells browsers to insist on HTTPS for a year.
3. Start it with the same command as above. Caddy gets a real certificate within a minute.
4. Copy the backups to another machine regularly. A backup on the server's own disk does not survive
   the loss of the server.

**Before you open it to strangers:** Yahoo's data may not be redistributed, and this app shows it to
everyone who signs up. Use a licensed data source first (one new adapter, see
`backend/app/providers`), or keep the site to yourself. There is also no email confirmation and no
"forgot password": an administrator cannot reset one either.

## Backups

The `backup` container makes one backup a day, at 02:00 or as soon as the computer is on. It keeps the
newest of the last 7 days and of the last 4 weeks in which there was one. Folder:
`mini-aladdin-backups` in your home folder (`BACKUP_DIR` changes it).

A backup holds the app's database, MLflow's database and the trained models. It does **not** hold
`.env` or `.env.production`, and it is **not encrypted**: whoever can read the folder can read every
portfolio and uploaded document.

In the commands below, `docker compose` means the development installation. For production, write
`docker compose -f docker-compose.prod.yml --env-file .env.production`.

```powershell
docker compose exec backup bash /scripts/backup.sh now
```

```powershell
docker compose exec backup bash /scripts/backup.sh list
```

### Restore

```powershell
docker compose stop backend worker mlflow
```

```powershell
docker compose run --rm backup /scripts/restore.sh 2026-12-14_020000
```

```powershell
docker compose up -d
```

The backup is first loaded into new databases. The current ones are replaced only if that worked, and
are kept as `mini_aladdin_before_<time>`. When you are sure you do not need one any more:

```powershell
docker compose exec db sh -c 'dropdb -U "$POSTGRES_USER" mini_aladdin_before_20261214_071239'
```

### Moving to another installation

Make a backup, copy its folder into the other installation's backup folder (for example from
`development` to `production`), and restore it there. Accounts, passwords, portfolios and models come
along. MCP tokens too; sign-ins do not if the secrets differ.

## Updates

```powershell
git pull
```

Then the same `up -d --build` command. The backend applies database migrations when it starts, so make
a backup first: a migration cannot always be undone.

## When something is wrong

| Symptom | Look at |
|---|---|
| A container restarts | `docker compose -f docker-compose.prod.yml --env-file .env.production logs --tail 50 backend` |
| `run scripts/make_production_env.py first` | `--env-file .env.production` is missing from the command |
| Port 80 or 443 is in use | Another web server runs on this computer |
| `backup` is "unhealthy" | The newest backup is older than two days: read its log |
| The database refuses the password | `.env.production` was replaced after the database was created. Put the old file back |
| Is the whole installation sound? | `bash scripts/smoke_test.sh`, on a fresh and empty installation only |
