"""Application registry: app entries and credentials (T-204/BC-02-A)

Revision ID: 0104_app_registry
Revises: 0103_devices
"""
import sqlalchemy as sa
from alembic import op

revision = '0104_app_registry'
down_revision = '0103_devices'
branch_labels = None
depends_on = None

_LIVE = sa.text('revoked_at IS NULL AND superseded_at IS NULL')


def upgrade():
    op.create_table(
        'registered_apps',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('app_key', sa.String(length=40), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('description', sa.String(length=500), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('created_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('offlined_at', sa.DateTime(timezone=True)),
        sa.Column('offlined_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=64)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('app_key', name='uq_registered_apps_app_key'),
    )
    op.create_index('uq_registered_apps_name_lower', 'registered_apps', [sa.text('lower(name)')], unique=True)
    op.create_table(
        'app_credentials',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('app_id', sa.Uuid(), sa.ForeignKey('registered_apps.id', ondelete='CASCADE'), nullable=False),
        sa.Column('channel_id', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('key_hash', sa.String(length=64), nullable=False),
        sa.Column('masked', sa.String(length=40), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True)),
        sa.Column('last_used_at', sa.DateTime(timezone=True)),
        sa.Column('superseded_at', sa.DateTime(timezone=True)),
        sa.Column('rotated_from_id', sa.Uuid(), sa.ForeignKey('app_credentials.id', ondelete='SET NULL')),
        sa.Column('created_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('revoked_at', sa.DateTime(timezone=True)),
        sa.Column('revoked_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('revoke_reason', sa.String(length=200)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('key_hash', name='uq_app_credentials_key_hash'),
    )
    op.create_index('ix_app_credentials_tenant_id', 'app_credentials', ['tenant_id'])
    op.create_index('ix_app_credentials_app_id', 'app_credentials', ['app_id'])
    op.create_index(
        'uq_app_credentials_live_binding', 'app_credentials', ['app_id', 'tenant_id', 'channel_id'], unique=True,
        sqlite_where=_LIVE, postgresql_where=_LIVE,
    )


def downgrade():
    op.drop_index('uq_app_credentials_live_binding', table_name='app_credentials')
    op.drop_index('ix_app_credentials_app_id', table_name='app_credentials')
    op.drop_index('ix_app_credentials_tenant_id', table_name='app_credentials')
    op.drop_table('app_credentials')
    op.drop_index('uq_registered_apps_name_lower', table_name='registered_apps')
    op.drop_table('registered_apps')
