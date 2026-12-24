# AkuClass backend

FastAPI, SQLAlchemy and PostgreSQL. The rules it must follow are in the web app's repository: `docs/api-contract.md`. What to build next is in `docs/backlog.md` there.

## First time

1. Install PostgreSQL from postgresql.org and keep the password you choose.
2. Install the packages: `.venv\Scripts\python -m pip install -r requirements-dev.txt`
3. Copy `.env.example` to `.env` and fill in `DB_PASSWORD`.
4. Create the databases: `.venv\Scripts\python -m app.create_databases`

## Every day

| To | Run |
|---|---|
| Start the API on http://localhost:8000 | `.venv\Scripts\python -m uvicorn --factory app.main:create_app --reload` |
| See its documentation | http://localhost:8000/docs |
| Run the tests | `.venv\Scripts\python -m pytest` |
| Check the code style | `.venv\Scripts\python -m ruff check .` |
| Bring the database up to date | `.venv\Scripts\python -m alembic upgrade head` |
| Make a migration after changing a model | `.venv\Scripts\python -m alembic revision --autogenerate -m "what changed"`, then read it before using it |

Tests use their own database, `akuclass_test`. Without PostgreSQL the database tests are skipped, and pytest says so.

## Where things go

Contract §2.3: routes → controllers → services → repositories → database.

| Folder | Holds |
|---|---|
| `app/core` | Settings, database connection, errors, request reference |
| `app/routes` | Addresses, and what each accepts and returns |
| `app/controllers` | Turns a request into service calls and an answer |
| `app/services` | Rules and permissions. Saves (commits) the change. |
| `app/repositories` | Database queries |
| `app/models` | Tables. Import each one in `app/models/__init__.py`. |
| `app/schemas` | The shapes of requests and answers |
| `migrations` | Every change to the tables, in order |

`controllers`, `services` and `repositories` are added with the first module that needs them.

To refuse a request, raise `ApiError` (`app/core/errors.py`). `GET /api/v1/health` is for monitoring, is not in the contract, and answers `503` when the database is down.
