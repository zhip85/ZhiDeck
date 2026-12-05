"""Workbench device licences, certificate authorities and device certificates (T-203/BC-01-A)

Revision ID: 0103_devices
Revises: 0102_workbench_release
"""
import sqlalchemy as sa
from alembic import op

revision = '0103_devices'
down_revision = '0102_workbench_release'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'device_licenses',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('device_limit', sa.Integer(), nullable=False),
        sa.Column('row_version', sa.Integer(), nullable=False),
        sa.Column('updated_by', sa.String(length=64)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('tenant_id', name='uq_device_licenses_tenant'),
    )
    op.create_index('ix_device_licenses_tenant_id', 'device_licenses', ['tenant_id'])
    op.create_table(
        'device_cas',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('cert_pem', sa.Text(), nullable=False),
        sa.Column('encrypted_key', sa.Text(), nullable=False),
        sa.Column('not_after', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('tenant_id', name='uq_device_cas_tenant'),
    )
    op.create_index('ix_device_cas_tenant_id', 'device_cas', ['tenant_id'])
    op.create_table(
        'device_certificates',
        sa.Column('id', sa.Uuid(), primary_key=True),
        sa.Column('tenant_id', sa.Uuid(), sa.ForeignKey('tenants.id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_id', sa.Uuid(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(length=80), nullable=False),
        sa.Column('serial', sa.String(length=64), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('cert_pem', sa.Text(), nullable=False),
        sa.Column('not_before', sa.DateTime(timezone=True), nullable=False),
        sa.Column('not_after', sa.DateTime(timezone=True), nullable=False),
        sa.Column('status', sa.String(length=12), nullable=False),
        sa.Column('issued_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('revoked_at', sa.DateTime(timezone=True)),
        sa.Column('revoked_by', sa.Uuid(), sa.ForeignKey('users.id', ondelete='SET NULL')),
        sa.Column('revoke_reason', sa.String(length=200)),
        sa.Column('last_handshake_at', sa.DateTime(timezone=True)),
        sa.Column('disabled_reported_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('serial', name='uq_device_certificates_serial'),
        sa.UniqueConstraint('fingerprint', name='uq_device_certificates_fingerprint'),
    )
    op.create_index('ix_device_certificates_tenant_id', 'device_certificates', ['tenant_id'])
    op.create_index('ix_device_certificates_user_id', 'device_certificates', ['user_id'])
    op.create_index('ix_device_certificates_tenant_status', 'device_certificates', ['tenant_id', 'status'])


def downgrade():
    op.drop_index('ix_device_certificates_tenant_status', table_name='device_certificates')
    op.drop_index('ix_device_certificates_user_id', table_name='device_certificates')
    op.drop_index('ix_device_certificates_tenant_id', table_name='device_certificates')
    op.drop_table('device_certificates')
    op.drop_index('ix_device_cas_tenant_id', table_name='device_cas')
    op.drop_table('device_cas')
    op.drop_index('ix_device_licenses_tenant_id', table_name='device_licenses')
    op.drop_table('device_licenses')
