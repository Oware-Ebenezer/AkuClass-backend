from alembic import context

from app.core.config import get_settings
from app.core.database import make_engine
from app.models import Base

target_metadata = Base.metadata


def run(**options) -> None:
    context.configure(target_metadata=target_metadata, compare_server_default=True, **options)
    with context.begin_transaction():
        context.run_migrations()


# Tests pass their own database in; the command line uses the one in .env.
url = context.config.attributes.get("url") or get_settings().database_url
if context.is_offline_mode():
    run(url=url, literal_binds=True)
else:
    engine = make_engine(url)
    with engine.connect() as connection:
        run(connection=connection)
    engine.dispose()
