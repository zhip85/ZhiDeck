'''Cross-end session send keys, confirmations and task audit links (T-187/SV-02).'''

import sqlalchemy as sa
from alembic import op

revision = '0101_cross_end_session'
down_revision = '0100_device_tasks'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'cross_end_message_keys',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('client_message_id', sa.String(length=80), nullable=False),
        sa.Column('request_hash', sa.String(length=64), nullable=False),
        sa.Column('session_id', sa.Uuid(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('run_id', sa.Uuid(), nullable=True),
        sa.Column('user_seq', sa.Integer(), nullable=True),
        sa.Column('reply_seq', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['session_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'user_id', 'client_message_id', name='uq_cross_end_message_keys_client'),
    )
    op.create_index(op.f('ix_cross_end_message_keys_tenant_id'), 'cross_end_message_keys', ['tenant_id'], unique=False)

    op.create_table(
        'cross_end_confirmations',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('device_id', sa.Uuid(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Uuid(), nullable=True),
        sa.Column('action_kind', sa.String(length=64), nullable=False),
        sa.Column('action_digest', sa.String(length=64), nullable=False),
        sa.Column('summary', sa.String(length=300), nullable=False),
        sa.Column('confirm_level', sa.String(length=2), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('decided_by', sa.Uuid(), nullable=True),
        sa.Column('decided_source', sa.String(length=16), nullable=True),
        sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_reason', sa.String(length=40), nullable=True),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['session_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['decided_by'], ['users.id'], ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'task_id', 'attempt', name='uq_cross_end_confirmations_attempt'),
    )
    op.create_index(op.f('ix_cross_end_confirmations_tenant_id'), 'cross_end_confirmations', ['tenant_id'], unique=False)
    op.create_index('ix_cross_end_confirmations_owner', 'cross_end_confirmations', ['tenant_id', 'user_id', 'status'], unique=False)
    op.create_index('ix_cross_end_confirmations_session', 'cross_end_confirmations', ['session_id'], unique=False)

    op.create_table(
        'task_audit_links',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('tenant_id', sa.Uuid(), nullable=False),
        sa.Column('task_id', sa.Uuid(), nullable=False),
        sa.Column('owner_user_id', sa.Uuid(), nullable=False),
        sa.Column('audit_event_id', sa.Uuid(), nullable=False),
        sa.Column('correlation_id', sa.String(length=64), nullable=False),
        sa.Column('source', sa.String(length=16), nullable=False),
        sa.Column('stage', sa.String(length=40), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=True),
        sa.Column('confirmation_id', sa.Uuid(), nullable=True),
        sa.Column('event_key', sa.String(length=80), nullable=True),
        sa.Column('payload_hash', sa.String(length=64), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['audit_event_id'], ['audit_events.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('audit_event_id', name='uq_task_audit_links_audit_event'),
        sa.UniqueConstraint('tenant_id', 'task_id', 'source', 'event_key', name='uq_task_audit_links_event_key'),
    )
    op.create_index(op.f('ix_task_audit_links_tenant_id'), 'task_audit_links', ['tenant_id'], unique=False)
    op.create_index('ix_task_audit_links_task', 'task_audit_links', ['tenant_id', 'task_id', 'created_at'], unique=False)


def downgrade():
    op.drop_index('ix_task_audit_links_task', table_name='task_audit_links')
    op.drop_index(op.f('ix_task_audit_links_tenant_id'), table_name='task_audit_links')
    op.drop_table('task_audit_links')
    op.drop_index('ix_cross_end_confirmations_session', table_name='cross_end_confirmations')
    op.drop_index('ix_cross_end_confirmations_owner', table_name='cross_end_confirmations')
    op.drop_index(op.f('ix_cross_end_confirmations_tenant_id'), table_name='cross_end_confirmations')
    op.drop_table('cross_end_confirmations')
    op.drop_index(op.f('ix_cross_end_message_keys_tenant_id'), table_name='cross_end_message_keys')
    op.drop_table('cross_end_message_keys')
