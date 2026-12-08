"""seed_expanded_worker_discovery_keywords

Revision ID: e5f6a7b8c9d2
Revises: d4e5f6a7b8c1
Create Date: 2026-12-08 14:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d2'
down_revision: Union[str, None] = 'd4e5f6a7b8c1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

EXPANDED_DISCOVERY_KEYWORDS = (
    # Expanded English worker & trade keywords
    'dyer',
    'fullery',
    'glassworker',
    'goldsmith',
    'innkeeper',
    'quarryman',
    'silversmith',
    'smithy',
    'spinner',
    'stonecutter',
    'tannery',
    'vintner',
    'wet nurse',
    # European / Multilingual catalog keywords
    'artigiano',
    'atelier',
    'bottega',
    'fabbro',
    'faber',
    'forgeron',
    'fullo',
    'handwerker',
    'medicus',
    'mercator',
    'negotiator',
    'officina',
    'pistor',
    'potier',
    'schmied',
    'schuster',
    'sutor',
    'tisserand',
    'töpfer',
    'werkstatt',
)


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    table_names = inspector.get_table_names()

    if 'discovery_keywords' in table_names:
        keywords_table = sa.table(
            'discovery_keywords',
            sa.column('keyword', sa.String(length=80)),
            sa.column('is_default', sa.Boolean()),
        )
        existing = {
            row[0].lower()
            for row in conn.execute(sa.select(keywords_table.c.keyword)).fetchall()
        }
        to_insert = [
            {'keyword': kw, 'is_default': True}
            for kw in EXPANDED_DISCOVERY_KEYWORDS
            if kw.lower() not in existing
        ]
        if to_insert:
            op.bulk_insert(keywords_table, to_insert)


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    table_names = inspector.get_table_names()

    if 'discovery_keywords' in table_names:
        keywords_table = sa.table(
            'discovery_keywords',
            sa.column('keyword', sa.String(length=80)),
            sa.column('is_default', sa.Boolean()),
        )
        op.execute(
            keywords_table.delete().where(
                sa.and_(
                    keywords_table.c.is_default.is_(True),
                    keywords_table.c.keyword.in_(EXPANDED_DISCOVERY_KEYWORDS),
                )
            )
        )
