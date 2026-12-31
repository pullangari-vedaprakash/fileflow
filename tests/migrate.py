from alembic import command
from alembic.config import Config

from tests.local import isolate

isolate()
config = Config("backend/alembic.ini")
command.upgrade(config, "head")
command.check(config)
