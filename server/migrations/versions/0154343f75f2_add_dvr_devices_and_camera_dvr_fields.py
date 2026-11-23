"""add_dvr_devices_and_camera_dvr_fields

Revision ID: 0154343f75f2
Revises: 573e887c33ec
Create Date: 2026-11-20 11:17:57.814241

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0154343f75f2'
down_revision: Union[str, Sequence[str], None] = '573e887c33ec'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema to include dvr_devices and extend cameras."""
    # 1. Create dvr_devices table
    op.create_table(
        'dvr_devices',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('location_id', sa.Integer(), nullable=False),
        sa.Column('device_code', sa.String(length=100), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('vendor_profile', sa.String(length=50), server_default='hikvision', nullable=False),
        sa.Column('host', sa.String(length=255), nullable=False),
        sa.Column('rtsp_port', sa.Integer(), server_default='554', nullable=False),
        sa.Column('http_port', sa.Integer(), nullable=True),
        sa.Column('credential_secret_ref', sa.String(length=255), nullable=True),
        sa.Column('channel_count', sa.Integer(), nullable=False),
        sa.Column('substream_enabled', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("channel_count >= 1 AND channel_count <= 128", name='ck_dvr_device_channel_count'),
        sa.CheckConstraint("rtsp_port >= 1 AND rtsp_port <= 65535", name='ck_dvr_device_rtsp_port'),
        sa.CheckConstraint("http_port IS NULL OR (http_port >= 1 AND http_port <= 65535)", name='ck_dvr_device_http_port'),
        sa.CheckConstraint("vendor_profile IN ('hikvision', 'dahua', 'uniview', 'hanwha', 'custom_rtsp', 'onvif')", name='ck_dvr_device_vendor_profile'),
        sa.ForeignKeyConstraint(['location_id'], ['locations.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_dvr_devices_id'), 'dvr_devices', ['id'], unique=False)
    op.create_index(op.f('ix_dvr_devices_device_code'), 'dvr_devices', ['device_code'], unique=True)
    op.create_index(op.f('ix_dvr_devices_location_id'), 'dvr_devices', ['location_id'], unique=False)

    # 2. Add nullable columns to cameras
    op.add_column('cameras', sa.Column('dvr_device_id', sa.Integer(), nullable=True))
    op.add_column('cameras', sa.Column('channel_number', sa.Integer(), nullable=True))

    # 3. Create foreign key on cameras
    op.create_foreign_key(
        'fk_cameras_dvr_device_id',
        'cameras',
        'dvr_devices',
        ['dvr_device_id'],
        ['id'],
        ondelete='RESTRICT'
    )

    # 4. Create index and partial unique index on cameras
    op.create_index(op.f('ix_cameras_dvr_device_id'), 'cameras', ['dvr_device_id'], unique=False)
    op.create_index(
        'uq_camera_dvr_channel',
        'cameras',
        ['dvr_device_id', 'channel_number'],
        unique=True,
        postgresql_where=sa.text('dvr_device_id IS NOT NULL')
    )

    # 5. Create check constraints on cameras
    op.create_check_constraint(
        'ck_camera_channel_number_positive',
        'cameras',
        'channel_number IS NULL OR channel_number > 0'
    )
    op.create_check_constraint(
        'ck_camera_dvr_channel_pair',
        'cameras',
        '((dvr_device_id IS NULL AND channel_number IS NULL) OR (dvr_device_id IS NOT NULL AND channel_number IS NOT NULL))'
    )


def downgrade() -> None:
    """Downgrade schema reversing DVR additions."""
    # 1. Drop check constraints on cameras
    op.drop_constraint('ck_camera_dvr_channel_pair', 'cameras', type_='check')
    op.drop_constraint('ck_camera_channel_number_positive', 'cameras', type_='check')

    # 2. Drop partial unique index and foreign key index on cameras
    op.drop_index('uq_camera_dvr_channel', table_name='cameras', postgresql_where=sa.text('dvr_device_id IS NOT NULL'))
    op.drop_index(op.f('ix_cameras_dvr_device_id'), table_name='cameras')

    # 3. Drop foreign key and columns from cameras
    op.drop_constraint('fk_cameras_dvr_device_id', 'cameras', type_='foreignkey')
    op.drop_column('cameras', 'channel_number')
    op.drop_column('cameras', 'dvr_device_id')

    # 4. Drop indexes and dvr_devices table
    op.drop_index(op.f('ix_dvr_devices_location_id'), table_name='dvr_devices')
    op.drop_index(op.f('ix_dvr_devices_device_code'), table_name='dvr_devices')
    op.drop_index(op.f('ix_dvr_devices_id'), table_name='dvr_devices')
    op.drop_table('dvr_devices')
