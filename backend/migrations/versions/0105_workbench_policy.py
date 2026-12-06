"""Workbench effective policy, change log and offline grants (T-203/BC-01-B)

Revision ID: 0105_workbench_policy
Revises: 0104_app_registry
"""
import sqlalchemy as sa
from alembic import op

revision = '0105_workbench_policy'
down_revision = '0104_app_registry'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'policy_ceilings',
        sa.Column('scope', sa.String(length=64), primary_key=True),
        sa.Column('document', sa.JSON(), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=64)),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'policy_enterprises',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('document', sa.JSON(), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=64)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('tenant_id', name='uq_policy_enterprises_tenant'),
    )
    op.create_index('ix_policy_enterprises_tenant_id', 'policy_enterprises', ['tenant_id'])
    op.create_table(
        'policy_self_restricts',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('device_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('document', sa.JSON(), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=64)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('device_id', name='uq_policy_self_restricts_device'),
    )
    op.create_index('ix_policy_self_restricts_tenant_id', 'policy_self_restricts', ['tenant_id'])
    op.create_table(
        'policy_change_events',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('policy_version', sa.Integer(), nullable=False),
        sa.Column('mgmt_tier', sa.String(length=2), nullable=False),
        sa.Column('device_id', sa.Uuid()),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('reason', sa.String(length=40)),
        sa.Column('document', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('tenant_id', 'policy_version', name='uq_policy_change_events_version'),
    )
    op.create_index('ix_policy_change_events_tenant_id', 'policy_change_events', ['tenant_id'])
    op.create_index('ix_policy_change_events_created_at', 'policy_change_events', ['created_at'])
    op.create_table(
        'policy_signing_keys',
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('encrypted_key', sa.Text(), nullable=False),
        sa.Column('public_pem', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'offline_grants',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('device_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('policy_version', sa.Integer(), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('signature', sa.String(length=96), nullable=False),
        sa.Column('signature_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True)),
        sa.Column('revoked_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_offline_grants_tenant_id', 'offline_grants', ['tenant_id'])
    op.create_index('ix_offline_grants_device_id', 'offline_grants', ['device_id'])
    op.create_index('ix_offline_grants_tenant_user', 'offline_grants', ['tenant_id', 'user_id'])


def downgrade():
    op.drop_index('ix_offline_grants_tenant_user', table_name='offline_grants')
    op.drop_index('ix_offline_grants_device_id', table_name='offline_grants')
    op.drop_index('ix_offline_grants_tenant_id', table_name='offline_grants')
    op.drop_table('offline_grants')
    op.drop_table('policy_signing_keys')
    op.drop_index('ix_policy_change_events_created_at', table_name='policy_change_events')
    op.drop_index('ix_policy_change_events_tenant_id', table_name='policy_change_events')
    op.drop_table('policy_change_events')
    op.drop_index('ix_policy_self_restricts_tenant_id', table_name='policy_self_restricts')
    op.drop_table('policy_self_restricts')
    op.drop_index('ix_policy_enterprises_tenant_id', table_name='policy_enterprises')
    op.drop_table('policy_enterprises')
    op.drop_table('policy_ceilings')
