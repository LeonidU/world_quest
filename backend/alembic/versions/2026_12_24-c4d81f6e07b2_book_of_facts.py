"""book of facts

Revision ID: c4d81f6e07b2
Revises: a7c3e91d2b40
Create Date: 2026-12-24 07:24:09.004929

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'c4d81f6e07b2'
down_revision: Union[str, Sequence[str], None] = 'a7c3e91d2b40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Finds names in the text in any case form ("Амвросия" for "Амвросий"), typos included.
    op.execute('CREATE EXTENSION IF NOT EXISTS pg_trgm')
    op.create_table('entities',
    sa.Column('campaign_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('aliases', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('character_id', sa.String(length=64), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_entities_campaign_id_campaigns'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_entities'))
    )
    op.create_index(op.f('ix_entities_campaign_id'), 'entities', ['campaign_id'], unique=False)
    op.create_table('facts',
    sa.Column('campaign_id', sa.Uuid(), nullable=False),
    sa.Column('num', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('subject_id', sa.Uuid(), nullable=False),
    sa.Column('object_id', sa.Uuid(), nullable=True),
    sa.Column('value', sa.String(length=16), nullable=True),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('source_message_id', sa.Uuid(), nullable=True),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('superseded_by', sa.Uuid(), nullable=True),
    sa.Column('pinned', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.ForeignKeyConstraint(['campaign_id'], ['campaigns.id'], name=op.f('fk_facts_campaign_id_campaigns'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['object_id'], ['entities.id'], name=op.f('fk_facts_object_id_entities'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['source_message_id'], ['messages.id'], name=op.f('fk_facts_source_message_id_messages'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['subject_id'], ['entities.id'], name=op.f('fk_facts_subject_id_entities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['superseded_by'], ['facts.id'], name=op.f('fk_facts_superseded_by_facts'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_facts'))
    )
    op.create_index(op.f('ix_facts_campaign_id'), 'facts', ['campaign_id'], unique=False)
    op.create_index(op.f('ix_facts_source_message_id'), 'facts', ['source_message_id'], unique=False)
    op.create_index(op.f('ix_facts_subject_id'), 'facts', ['subject_id'], unique=False)
    op.create_index(op.f('ix_facts_superseded_by'), 'facts', ['superseded_by'], unique=False)
    op.create_table('fact_knowers',
    sa.Column('fact_id', sa.Uuid(), nullable=False),
    sa.Column('entity_id', sa.Uuid(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['entity_id'], ['entities.id'], name=op.f('fk_fact_knowers_entity_id_entities'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['fact_id'], ['facts.id'], name=op.f('fk_fact_knowers_fact_id_facts'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('fact_id', 'entity_id', name=op.f('pk_fact_knowers'))
    )
    op.add_column('campaigns', sa.Column('memory_error', sa.Text(), nullable=True))
    op.add_column('messages', sa.Column('remembered', sa.Boolean(), server_default='false', nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('messages', 'remembered')
    op.drop_column('campaigns', 'memory_error')
    op.drop_table('fact_knowers')
    op.drop_index(op.f('ix_facts_superseded_by'), table_name='facts')
    op.drop_index(op.f('ix_facts_subject_id'), table_name='facts')
    op.drop_index(op.f('ix_facts_source_message_id'), table_name='facts')
    op.drop_index(op.f('ix_facts_campaign_id'), table_name='facts')
    op.drop_table('facts')
    op.drop_index(op.f('ix_entities_campaign_id'), table_name='entities')
    op.drop_table('entities')
