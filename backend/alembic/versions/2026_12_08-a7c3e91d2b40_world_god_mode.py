"""world god mode

Revision ID: a7c3e91d2b40
Revises: f3aa5e533e44
Create Date: 2026-12-08 08:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'a7c3e91d2b40'
down_revision: Union[str, Sequence[str], None] = 'f3aa5e533e44'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('worlds', sa.Column('god_mode', sa.Boolean(), server_default='false', nullable=False))
    op.add_column('worlds', sa.Column('god_reply_limit', sa.Integer(), server_default='12', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('worlds', 'god_reply_limit')
    op.drop_column('worlds', 'god_mode')
