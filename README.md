# budget-sms

My bank has no API. It does send me a text for every card payment.

So the phone forwards those texts to a tiny service, the service turns them into transactions, and they land in [Actual Budget](https://actualbudget.org) a few seconds after I pay. No manual entry, no CSV imports, no bank login handed to a third party.

```
card payment -> bank SMS -> phone automation -> POST /ingest -> budget-sms -> Actual Budget
                                                                  |
                                                                SQLite (dedupe, history, CSV export)
```

It's built for banks in North Macedonia (Halkbank and UNI Bank so far), but adding a bank is one small file with a regex.

## What it does

- **Parses card SMS** into amount, currency, merchant, time and balance. Only known templates are accepted. Everything else (one time codes, 3D Secure, marketing) is ignored and never stored or logged.
- **Categorizes** with your regex rules first. Optionally, Claude Haiku picks a category for merchants no rule matches. Each new merchant is asked once, then remembered, so it costs next to nothing.
- **Pushes to Actual Budget** with a stable import id, so retries never create duplicates. One account per person, optionally one budget file per person.
- **Budget alerts.** When a payment takes a category past 80% or 100% of this month's budget, the reply says so, and your phone can show it as a notification.
- **Works for a household.** Each phone gets its own token, and its payments go to that person's account.

## Supported banks

| Bank | Messages | File |
|---|---|---|
| Halkbank (MK) | successful card payment, failed card payment | `budget_sms/banks/halkbank.py` |
| UNI Bank (MK) | successful card payment (no time in the text, arrival time is used) | `budget_sms/banks/unibank.py` |

### Adding your bank

1. Copy `budget_sms/banks/unibank.py` to `yourbank.py`.
2. Write a regex for the payment text. It needs the groups `card`, `amount`, `currency` and `merchant`. `balance`, `date` and `time` are optional.
3. Add its `TEMPLATES` in `budget_sms/banks/__init__.py`.
4. Add a few **made up** messages to `tests/fixtures.py` and a test in `tests/test_parser.py`. Never commit a real SMS: change the amounts, the card digits, the balance and the merchant.

PRs welcome.

## Quick start with Docker Compose

Three ways to run it: Docker Compose on any machine, the Proxmox script, or the Helm chart. All three bring Actual Budget along.

```bash
cp .env.example .env
# put two long random tokens in .env: openssl rand -hex 32
docker compose up -d --build
```

1. Open Actual at http://localhost:5006, set a server password, create a budget file and an account (for example "Checking").
2. Put the password, file name and account in `.env` (`ACTUAL_PASSWORD`, `ACTUAL_FILE`, `ACTUAL_ACCOUNTS`) and run `docker compose up -d` again.
3. Test it:

```bash
curl -X POST http://localhost:8080/ingest \
  -H "Authorization: Bearer <your ingest token>" \
  -H "content-type: application/json" \
  -d '{"text":"USPESNA TRN so VISA*0000 na iznos 120,00 MKD Raspolozlivo saldo 1.000,00 MKD 21.12.2026 god 10:00h WOLT SKOPJE"}'
```

You should get `"status":"stored"` back and see the payment in Actual.

Categories in Actual are never created by budget-sms. A rule that points to a category Actual doesn't have lands as uncategorized, so create your categories in Actual first.

## Getting the texts off your phone

Your phone has to be able to reach the service, so it needs an HTTPS address on the internet or a VPN like Tailscale. Use a long random token per phone.

### iPhone (Shortcuts)

1. Shortcuts > Automation > New > **Message**.
2. Sender: your bank, if you can pick it. **Message Contains**: a phrase only payment texts have (for Halkbank `USPESNA TRN`, for UNI Bank `USPESNO plakanje`). This way code messages never leave the phone.
3. Set it to **Run Immediately**.
4. Action **Get Contents of URL**: `https://<your host>/ingest`, method POST, header `Authorization: Bearer <token>`, JSON body with key `text` = Shortcut Input.
5. Optional: add **Get Dictionary Value** `alert` from the result, and **If** it has any value, **Show Notification**. That's your budget alert.

### Android

Any automation app that can react to an incoming SMS and send an HTTP request works (Tasker, MacroDroid and similar). Same rules: filter on the bank's sender and a phrase only payment texts have, POST `{"text": "<sms body>"}` with the bearer token.

## Proxmox (LXC container or VM)

One script installs Docker, the app and Actual Budget on a fresh Debian or Ubuntu container or VM, makes random tokens and starts everything.

1. Create a Debian 12 container (1 core, 1 GB RAM, 8 GB disk is plenty) or a VM.
2. For an LXC container, turn on nesting and keyctl so Docker can run inside it. On the Proxmox host:

```bash
pct set <CTID> --features nesting=1,keyctl=1
pct reboot <CTID>
```

3. Inside the container or VM, as root:

```bash
apt-get update && apt-get install -y curl
curl -fsSL https://raw.githubusercontent.com/Icko9/budget-sms/main/deploy/proxmox/install.sh -o install.sh
less install.sh   # read it first
bash install.sh
```

It prints the addresses when it's done. Then set up Actual and put its password in `/opt/budget-sms/.env` as the script tells you. Run it again any time to update. Your `.env` and data stay.

To reach it from your phone outside the house, put it behind Tailscale or a reverse proxy with HTTPS.

## Kubernetes (Helm)

The chart runs both the SMS app and Actual Budget. Already have Actual? Set `actualServer.enabled=false` and `actual.url` to it.

The image is published to `ghcr.io/icko9/budget-sms` for amd64 and arm64. Then:

```bash
kubectl create namespace budget
kubectl -n budget create secret generic budget-sms \
  --from-literal=INGEST_TOKENS='{"me":"'"$(openssl rand -hex 32)"'"}' \
  --from-literal=READ_TOKEN="$(openssl rand -hex 32)"

helm install budget-sms ./chart/budget-sms -n budget
```

1. Open Actual (`kubectl -n budget port-forward svc/budget-sms-actual 5006`, or turn on `actualServer.ingress`), set a password, make a budget "My Budget" with an account "Checking".
2. Add the password to the secret and restart the app:

```bash
kubectl -n budget patch secret budget-sms \
  -p '{"stringData":{"ACTUAL_PASSWORD":"<your Actual password>"}}'
kubectl -n budget rollout restart deploy/budget-sms
```

3. Give the phone a way in: turn on `ingress` for the SMS app (HTTPS), or use Tailscale.

Use Sealed Secrets or External Secrets instead of a plain Secret if the setup lives in git. Rules, accounts and LLM categories are all in `values.yaml`. One replica only, because SQLite has one writer.

## Configuration

| Variable | Default | What |
|---|---|---|
| `INGEST_TOKENS` | `{}` | JSON, person -> token. Extra people can also use `INGEST_TOKEN_<NAME>` |
| `READ_TOKEN` | | token for the read endpoints and `/sync-actual` |
| `ACTUAL_URL` | `http://localhost:5006` | Actual server |
| `ACTUAL_PASSWORD` | | Actual server password. Empty means store only, push later |
| `ACTUAL_FILE` | `My Budget` | budget file |
| `ACTUAL_ACCOUNTS` | `{}` | JSON, person -> Actual account |
| `ACTUAL_FILES` | `{}` | JSON, person -> their own budget file |
| `ACTUAL_ENCRYPTION_PASSWORD` | | if the budget file is end to end encrypted. Per person: `ACTUAL_ENCRYPTION_PASSWORD_<NAME>` |
| `ANTHROPIC_API_KEY` | | turns on LLM categories (with `LLM_CATEGORIES`) |
| `LLM_CATEGORIES` | `[]` | JSON list the LLM must pick from |
| `LLM_MODEL` | `claude-haiku-5-5` | |
| `LLM_COUNTRY` | `North Macedonia` | hint for the LLM about where merchants are |
| `BUDGET_TZ` | `Europe/Skopje` | time zone of the times in the texts |
| `HOME_CURRENCY` | `MKD` | foreign currency payments go to Actual as 0 with a note, since the text has no exchange rate |
| `CATEGORIES_PATH` | `/config/categories.json` | regex rules, see `categories.example.json` |
| `DB_PATH` | `/data/budget.db` | SQLite file |

## API

| Endpoint | Auth | What |
|---|---|---|
| `POST /ingest` | ingest token | `{"text": "..."}` -> `stored`, `duplicate` or `ignored` (with a reason, never the text) |
| `POST /sync-actual` | read token | push anything that didn't reach Actual yet |
| `GET /transactions` | read token | JSON, filters `owner`, `since`, `until`, `spending_only` |
| `GET /export.csv` | read token | CSV for a spreadsheet or dashboard |
| `GET /healthz` | none | |

## Privacy and safety

- **Allowlist, not denylist.** Only known payment templates become rows. Anything with code or OTP words, a full card number, or Cyrillic card notices is dropped even if a template matched.
- **Ignored texts are never stored or logged.** Logs carry only the reason.
- **Dedupe** is a hash of the person and the text, so a phone retrying the same text is safe.
- **Holds** (`HOLD ONLY` card checks) and failed payments are stored but never count as spending.
- Your data stays on your server. The only outside call is the optional LLM, and it only gets the merchant name and city.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

`actualpy` has to match your Actual server version. `actualpy 0.22.4` works with Actual `26.6.0` (that's what the compose file runs). Newer actualpy expects a newer server, so upgrade both together.

## License

MIT
