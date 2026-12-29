# AkuClass backend

FastAPI, SQLAlchemy and PostgreSQL. The rules it must follow are in the web app's repository: `docs/api-contract.md`. What to build next is in `docs/backlog.md` there.

## First time

1. Install PostgreSQL from postgresql.org and keep the password you choose.
2. Install the packages: `.venv\Scripts\python -m pip install -r requirements-dev.txt`
3. Copy `.env.example` to `.env` and fill in `DB_PASSWORD` and `JWT_SECRET`. The file says how to make the second one.
4. Create the databases: `.venv\Scripts\python -m app.create_databases`
5. Create the tables: `.venv\Scripts\python -m alembic upgrade head`
6. Create yourself as Super Admin: `.venv\Scripts\python -m app.super_admin create you@example.com --first-name Ama --last-name Mensah`. It shows a temporary password once.

## Every day

| To | Run |
|---|---|
| Start the API on http://localhost:8000 | `.venv\Scripts\python -m uvicorn --factory app.main:create_app --reload` |
| See its documentation | http://localhost:8000/docs |
| Run the tests | `.venv\Scripts\python -m pytest` |
| Manage Super Admins | `.venv\Scripts\python -m app.super_admin --help` |
| Check the code style | `.venv\Scripts\python -m ruff check .` |
| Bring the database up to date | `.venv\Scripts\python -m alembic upgrade head` |
| Make a migration after changing a model | `.venv\Scripts\python -m alembic revision --autogenerate -m "what changed"`, then read it before using it |

Tests use their own database, `akuclass_test`. Without PostgreSQL the database tests are skipped, and pytest says so.

## Where things go

Contract §2.3: routes → controllers → services → repositories → database.

| Folder | Holds |
|---|---|
| `app/core` | Settings, database connection, errors, passwords and tokens, permissions, audit log, repeated requests |
| `app/routes` | Addresses, and what each accepts and returns |
| `app/controllers` | Turns a request into service calls and an answer. Saves (commits) the change. |
| `app/services` | Rules and permissions |
| `app/repositories` | Database queries |
| `app/models` | Tables. Import each one in `app/models/__init__.py`. |
| `app/schemas` | The shapes of requests and answers |
| `migrations` | Every change to the tables, in order |

## Writing an endpoint

- **Who may call it.** Ask for `SuperAdmin`, `SchoolAdmin`, `OnlyTeacher`, `SchoolStaff` or `SignedIn` (`app/core/permissions.py`). For divisions, use `need_division`, `check_division` (when a form names one), `need_whole_school` and `not_found(..., outside_scope=True)` from the same file.
- **What a teacher may read.** Use `app/services/access.py`: their classes in the active year, and `has_whole_class` for what only the class teacher sees (contract §7.6).
- **Audit log.** Anything that changes or exports data gets `dependencies=[audited("student.create")]`, and its service calls `trail.success(db)`. Refusals and failures are recorded by themselves. A test fails if a changing route has no `audited`.
- **Repeated requests.** Every `POST` that is not exempt (contract §3.6) asks for `SaveOnce` and runs its change with `once.run(...)`, which also commits. The answer is stored, so it must not hold a password. For a new account, `finish` adds the temporary password (see `app/controllers/school_admins.py`).
- **Accounts of other people.** Use `app/services/accounts.py` for the first password, a new password, the status and the email address.
- **Lists.** Base the query on `PageQuery`, read it with `one_page` (`app/repositories/paging.py`) and answer with `PageResponse` (`app/schemas/common.py`). At most 100 rows a page.
- **Exports.** Answer with `csv_response` (`app/core/csv_file.py`). It stops a spreadsheet from running a cell as a formula.
- **Something that must fit the school** (its code, divisions, status or academic calendar): take `schools.lock` first, then `users.lock`.
- **Refusing.** Raise `ApiError`, or use `conflict`, `field_problem` and `refuse_duplicate` (`app/core/errors.py`).

 ## On a real server

- Set `ENVIRONMENT=production`, a new `JWT_SECRET` and the exact `WEB_ORIGINS`. Use HTTPS.
- Behind a proxy, start Uvicorn with `--proxy-headers` and `--forwarded-allow-ips` set to the proxy's address. Otherwise every school seems to share one address, and 50 wrong passwords in 15 minutes would block everyone.
- Run `python -m app.cleanup` once a day. It deletes what may no longer be kept, such as audit entries older than 24 months.

`GET /api/v1/health` is for monitoring, is not in the contract, and answers `503` when the database is down.
