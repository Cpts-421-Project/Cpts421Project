"""add_user_roles_and_password_reset_tokens

Revision ID: d4e5f6a7b8c1
Revises: c3d4e5f6a7b0
Create Date: 2026-12-02 19:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4e5f6a7b8c1'
down_revision: Union[str, None] = 'c3d4e5f6a7b0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SUPER_ADMIN_USERNAMES = ("halliemeredith", "asafkedar")
_SUPER_ADMIN_EMAILS = ("hallie.meredith@lincoln.oxon.org", "asaf.kedar1@gmail.com")


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    table_names = inspector.get_table_names()

    if 'users' in table_names:
        existing_cols = {col['name'] for col in inspector.get_columns('users')}
        existing_indexes = {idx['name'] for idx in inspector.get_indexes('users')}

        if 'role' not in existing_cols:
            op.add_column(
                'users',
                sa.Column('role', sa.String(length=32), server_default=sa.text("'viewer'"), nullable=False),
            )
        if 'token_version' not in existing_cols:
            op.add_column(
                'users',
                sa.Column('token_version', sa.Integer(), server_default=sa.text("0"), nullable=False),
            )
        if 'created_at' not in existing_cols:
            if conn.dialect.name == 'sqlite':
                op.add_column(
                    'users',
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
                )
            else:
                op.add_column(
                    'users',
                    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
                )
        if 'ix_users_role' not in existing_indexes:
            op.create_index('ix_users_role', 'users', ['role'], unique=False)

        users_table = sa.table(
            'users',
            sa.column('username', sa.String(length=100)),
            sa.column('email', sa.String(length=255)),
            sa.column('is_admin', sa.Boolean()),
            sa.column('role', sa.String(length=32)),
        )
        conn.execute(
            users_table.update()
            .where(users_table.c.is_admin == sa.true())
            .values(role='admin')
        )
        conn.execute(
            users_table.update()
            .where(
                sa.or_(
                    sa.func.lower(users_table.c.username).in_(_SUPER_ADMIN_USERNAMES),
                    sa.func.lower(users_table.c.email).in_(_SUPER_ADMIN_EMAILS),
                )
            )
            .values(role='super_admin', is_admin=True)
        )

    if 'password_reset_tokens' not in table_names:
        op.create_table(
            'password_reset_tokens',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
            sa.Column('token_hash', sa.String(length=64), nullable=False, unique=True),
            sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
            sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('requested_ip', sa.String(length=64), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index('ix_password_reset_tokens_user_id', 'password_reset_tokens', ['user_id'], unique=False)
        op.create_index('ix_password_reset_tokens_token_hash', 'password_reset_tokens', ['token_hash'], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    table_names = inspector.get_table_names()

    if 'password_reset_tokens' in table_names:
        existing_indices = {idx['name'] for idx in inspector.get_indexes('password_reset_tokens')}
        for idx_name in (
            'ix_password_reset_tokens_token_hash',
            'ix_password_reset_tokens_user_id',
        ):
            if idx_name in existing_indices:
                op.drop_index(idx_name, table_name='password_reset_tokens')
        op.drop_table('password_reset_tokens')

    if 'users' in table_names:
        existing_cols = {col['name'] for col in inspector.get_columns('users')}
        existing_indexes = {idx['name'] for idx in inspector.get_indexes('users')}
        with op.batch_alter_table('users') as batch_op:
            if 'ix_users_role' in existing_indexes:
                batch_op.drop_index('ix_users_role')
            for col_name in ('created_at', 'token_version', 'role'):
                if col_name in existing_cols:
                    batch_op.drop_column(col_name)
