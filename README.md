English | [Русский](README.ru.md)

# Tender Radar

Procurement teams lose deals because a relevant tender is published on a
marketplace nobody checked that day. Tender Radar watches those marketplaces for
you: it collects new tenders on a schedule, stores them in one searchable place,
downloads the attached documentation, and shows each user only the marketplaces
they are allowed to see.

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-5.1-092E20?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Celery](https://img.shields.io/badge/Celery-5.4-37814A?logo=celery&logoColor=white)](https://docs.celeryq.dev/)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](https://docs.docker.com/compose/)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-30%20passing-brightgreen)](tests/)

---

## What it does

- **Collects tenders automatically.** A scheduled job pulls new notices every
  hour. Nothing is entered by hand, and the same tender is never stored twice.
- **Keeps the paperwork.** Technical specifications, contract drafts and price
  justifications are downloaded and stored, so they stay available even if the
  marketplace takes the link down.
- **Filters the noise.** Search by keyword, customer, region, price range, law
  type, or marketplace, then sort and page through the results.
- **Controls who sees what.** An administrator decides, per user, which
  marketplaces that person can see. A user granted one marketplace cannot reach
  another one's tenders, in the interface or through the API.
- **Takes one class to extend.** Supporting a new marketplace means writing one
  adapter class. The interface, filters and permissions pick it up on their own.

## Screenshots

| Dashboard | Tender list | Tender detail |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Tender list](docs/screenshots/tenders-list.png) | ![Tender detail](docs/screenshots/tender-detail.png) |

## Tech stack

| Layer | Choice |
|---|---|
| Backend | Django 5.1, Django REST Framework |
| Database | PostgreSQL 16 (SQLite supported for a zero-setup local run) |
| Background jobs | Celery 5.4 + Redis, django-celery-beat for scheduling |
| Parsing | requests, BeautifulSoup4, tenacity (retry/backoff) |
| Frontend | Django templates + Tailwind CSS |
| Packaging | Docker Compose (web, database, Redis, worker, scheduler) |
| Tests | pytest, pytest-django, responses |

## Architecture

```
Source adapters          BaseSource subclass per marketplace, resolved
        |                through a registry by adapter key
        v
Collection               Celery beat (hourly) or a manual run; each source
        |                is fetched in isolation
        v
Deduplication            upsert on (source, external_id)
        |
        v
Storage                  tenders in PostgreSQL, documents downloaded to disk
        |
        v
Filtering & access       queryset scoped to the user's permitted sources,
        |                then keyword / region / price / law / site filters
        v
Notification             Telegram delivery (optional, off by default)
```

## Quick start

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec web python manage.py seed_demo
```

Open http://localhost:8000. The `seed_demo` command creates the demo accounts
and prints their credentials to the console — passwords are never stored in this
repository. Set `DJANGO_SUPERUSER_PASSWORD` and `DEMO_USER_PASSWORD` before
seeding to choose them yourself.

For live data from zakupki.gov.ru, read [Running in production](#running-in-production) first.

## Source status

Honest state of each marketplace:

| Marketplace | Status |
|---|---|
| EIS (zakupki.gov.ru) | **Live.** Real parsing of the public search results pages for 44-FZ and 223-FZ: registry number, subject, customer, initial price, procurement stage, publication and deadline dates, region from the notice page, plus real attachment files from each tender's documents tab. |
| Sberbank-AST | Adapter in place, served with representative sample data. Live connection is the next stage. |
| RTS-tender | Adapter in place, sample data. Live connection is the next stage. |
| B2B-Center | Adapter in place, sample data. Live connection is the next stage. |
| Fabrikant | Adapter in place, sample data. Live connection is the next stage. |
| OTC.ru | Adapter in place, sample data. Live connection is the next stage. |

The five commercial platforms require accreditation and authenticated sessions,
which is why they are scoped as a separate stage rather than claimed as done.
Each adapter already has the seam where its live fetch will go, and everything
downstream — storage, deduplication, filtering, permissions, notifications —
works for them today.

## Running in production

Two properties of the source shape the deployment rather than limiting it.

**Certificate trust.** zakupki.gov.ru is served with a certificate issued by the
Russian Trusted CA (Ministry of Digital Development), which is present in
neither the certifi bundle nor the default OS trust stores, and the server does
not send the intermediate. The project ships that chain in `certs/` and merges
it with certifi for its own requests only — the machine's trust store is left
untouched, so the extra authority is scoped to the collector and cannot affect
anything else on the host. Point `SOURCE_CA_BUNDLE` elsewhere, or clear it, to
change that.

**Network origin.** zakupki.gov.ru only answers requests from Russian IP
addresses, and Docker containers do not inherit a VPN configured on the host:

- **Recommended:** deploy on a Russian VPS. The containers reach the source
  directly and the hourly schedule runs unattended.
- **For a local run on a machine behind a system-wide Russian VPN:** run the
  collector on the host instead of inside Docker, with `USE_SQLITE=1` so no
  database service is needed.
- **Behind a proxy:** set `HTTP_PROXY_URL` and every source request and document
  download goes through it.

```bash
# Host run, no Docker, no PostgreSQL
export USE_SQLITE=1 DJANGO_SECRET_KEY=dev DOWNLOAD_DOCUMENTS=1
python manage.py migrate
python manage.py collect --source eis --limit 20
python manage.py runserver
```

Collection can also be triggered by hand at any time: `python manage.py collect`,
or the "Scan now" button on the dashboard for staff users.

Unattended, two scheduled jobs cover the work: collection every hour, and a
document drain every fifteen minutes (`download_documents`). A collection run
caps how many files it downloads so a tender with hundreds of attachments
cannot stall the cycle; the drain picks up the remainder.

## Reliability

- Every outbound request has a timeout and an exponential-backoff retry.
- A failing marketplace is isolated: the others finish their run normally.
- Errors from any source collapse into one exception type, so nothing escapes unhandled.
- Deduplication is enforced by a database constraint, not by convention.
- Amended notices republish their whole document set; identical files are
  detected by content hash and stored once, revisions are kept.
- Document downloads are capped in size and record their own failure reason.
- Every run logs what was collected, what changed and where it failed.

## Tests

```bash
docker compose exec web pytest    # inside the stack
pytest                            # local, with PostgreSQL running
USE_SQLITE=1 pytest               # local, no database service needed
```

30 tests cover permissions, models and deduplication, the EIS parser, price
parsing, collection isolation, document downloads, and view/API access scoping.

## Project structure

```
config/                       settings, urls, celery, wsgi/asgi
apps/
  accounts/                   authentication, source access on the user admin
  sources/                    Source and permission models
    adapters/                 base, registry, eis (live), commercial, sample data
  tenders/                    tender models, collection services, tasks, views, API
    management/commands/      seed_demo, collect
  notifications/              Telegram delivery
templates/                    base, login, dashboard, tender list and detail
tests/                        permissions, models, adapters, services, views, documents
docker/                       entrypoint, database wait helper
```

## API

Read-only JSON API, scoped to the requesting user's permitted sources.

| Endpoint | Description |
|---|---|
| `GET /api/tenders/` | Paginated tender list |
| `GET /api/tenders/{id}/` | One tender with its documents |

Filters: `q` (keyword), `region`, `fz_type`, `source`, `price_min`, `price_max`,
`ordering` (for example `-published_at`, `price`).

```
GET /api/tenders/?fz_type=44&price_min=1000000&ordering=-published_at
```

## Roadmap

| Stage | Scope | Status |
|---|---|---|
| 1 | Collection and parsing, deduplication, document storage, filtering, access control, notifications | Done |
| 2 | Tender scoring by client criteria, AI analysis of documentation, CRM integration | Planned |
| 3 | Live connections to the commercial ETPs | Planned |

## Author

**NodirBek Eshnazarov**
GitHub: [@nodirbekpm](https://github.com/nodirbekpm)

## License

MIT — see [LICENSE](LICENSE).
