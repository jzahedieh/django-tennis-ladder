# Contribution Guidelines

Welcome! It is **awesome** to have you here. Feel free to get in touch about anything or open an issue—we look forward to reviewing your pull request!

## Getting a Development Environment

### Backend (Docker Compose)

[Docker Compose](https://docs.docker.com/compose/) is used for both local development and production environments:

* `docker compose up -d` starts the development stack with the environment variables defined in `.env.dev`:
  * **Django web app:** [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
  * **Adminer (MySQL database UI):** [http://127.0.0.1:8001/](http://127.0.0.1:8001/) *(see `.env.dev` for login details)*
  * **MailHog (captured emails):** [http://127.0.0.1:8002/](http://127.0.0.1:8002/)
* Run `docker compose exec web python manage.py migrate` to apply migrations and seed initial data.
* Run `docker compose exec web python manage.py createsuperuser` to create an admin user.

### Universal App (`app/`)

Requires Node.js 22+:

```bash
cd app
npm ci
npm run web
```

## Running Checks & Tests

Before submitting a pull request, make sure the backend and app checks pass (these match GitHub Actions CI):

### Backend

```bash
docker compose exec web python manage.py check
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec web python manage.py test ladder api competitions
```

*(Or with the local virtual environment: `./venv/bin/python manage.py test ladder api competitions`)*

### OpenAPI Schema & Generated Types

If you change any Django Ninja endpoint or schema in `api/` or `competitions/`, regenerate and commit both artifacts:

```bash
./venv/bin/python manage.py export_openapi --output app/src/api/openapi.json
cd app && npm run gen:api
```

### Expo App (`app/`)

```bash
cd app
npm run typecheck
npm test
npm run build:web
```

## Submitting a Pull Request

1. [Fork](https://github.com/jzahedieh/django-tennis-ladder/fork) and clone the repository.
2. Create a new branch: `git checkout -b my-branch-name`
3. Make your changes and verify all relevant checks pass.
4. Push to your fork and [submit a pull request](https://github.com/jzahedieh/django-tennis-ladder/compare).
5. Pat yourself on the back and wait for your pull request to be reviewed and merged!

## Resources

- [How to Contribute to Open Source](https://opensource.guide/how-to-contribute/)
- [About Pull Requests](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/proposing-changes-to-your-work-with-pull-requests/about-pull-requests)
- [GitHub Docs](https://docs.github.com/)
