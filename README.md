# Highgate Tennis Ladder & Competitions (`django-tennis-ladder`)

[![CI](https://github.com/jzahedieh/django-tennis-ladder/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/jzahedieh/django-tennis-ladder/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Django 5.2](https://img.shields.io/badge/django-5.2-092E20.svg)](https://www.djangoproject.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Live Site](https://img.shields.io/badge/live-highgate--ladder.co.uk-brightgreen)](https://highgate-ladder.co.uk/)

Monorepo powering the tennis ladder, knockout tournaments, API, and universal web/mobile app for Highgate Cricket & Lawn Tennis Club.

**Live at:** [https://highgate-ladder.co.uk/](https://highgate-ladder.co.uk/)

---

## Repository Structure

| Path | Description |
| :--- | :--- |
| `ladder/` | Core seasonal ladder app (round-robin divisions, match results, stats, Excel export, Django templates, email digests). |
| `competitions/` | Knockout tournaments app (Brookside & Club Championships, handicap/seed support, organiser workspace, Plate opt-outs, Finals Day Order of Play, CSV importers, Excel export). |
| `api/` | Versioned Django Ninja REST API mounted at `/v1/` (auth, ladder, players, account, notifications, OpenAPI export). |
| `app/` | Universal Expo (React Native / React Native Web) frontend consuming the generated OpenAPI client (`openapi-fetch` + `openapi-typescript`). |
| `tennis/` | Django project settings, root URL routing, and WSGI configuration. |
| `docker/` | Container build definitions for `web`, `expo-web`, `nginx`, `db`, and `backup-sync`. |

## Tech Stack

- **Backend:** Python 3.12+, Django 5.2, Django Ninja, PyJWT, openpyxl
- **Frontend:** Expo (SDK 58), React Native, React Native Web, Expo Router, TanStack Query, TypeScript
- **Database:** MySQL 8.4
- **Serving & Infra:** WhiteNoise, Gunicorn, Nginx, Docker & Docker Compose, GitHub Actions, EAS Updates

## Quick Start (Local Development)

### Backend (Docker Compose)

1. Start the development stack (uses environment variables in `.env.dev`):
   ```bash
   docker compose up -d
   ```
   - **Django Web App:** [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
   - **Adminer (MySQL UI):** [http://127.0.0.1:8001/](http://127.0.0.1:8001/) *(see `.env.dev` for login details)*
   - **MailHog (Email testing):** [http://127.0.0.1:8002/](http://127.0.0.1:8002/)

2. Run database migrations and create an admin user:
   ```bash
   docker compose exec web python manage.py migrate
   docker compose exec web python manage.py createsuperuser
   ```

### Universal App (`app/`)

```bash
cd app
npm ci
npm run web      # or: npm start / npm run android / npm run ios
```

### Keeping API Schema & Types in Sync

After changing `api/` or `competitions/` endpoints or schemas, regenerate the committed OpenAPI spec and TypeScript types:

```bash
./venv/bin/python manage.py export_openapi --output app/src/api/openapi.json
cd app && npm run gen:api
```

## Running Checks & Tests

### Backend

With Docker Compose:
```bash
docker compose exec web python manage.py check
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec web python manage.py test ladder api competitions
```

Or with the local virtual environment (configured via `.env.local`):
```bash
./venv/bin/python manage.py check
./venv/bin/python manage.py makemigrations --check --dry-run
./venv/bin/python manage.py test ladder api competitions
```

### Expo App (`app/`)

```bash
cd app
npm run typecheck
npm test
npm run build:web
```

## Contributing & Issues

- **Bug Reports & Feature Requests:** Please open an issue on the [GitHub Issue Tracker](https://github.com/jzahedieh/django-tennis-ladder/issues).
- **Pull Requests:** Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

Released under the [MIT License](LICENSE).
