"""Initial schema, built from app/models.py. Later changes need explicit op.* revisions
(alembic revision --autogenerate), and this file should then be frozen as explicit DDL."""
from alembic import op

from app import models  # noqa: F401
from app.database import Base

revision = "0001"
down_revision = None


def upgrade():
    Base.metadata.create_all(op.get_bind())


def downgrade():
    Base.metadata.drop_all(op.get_bind())
