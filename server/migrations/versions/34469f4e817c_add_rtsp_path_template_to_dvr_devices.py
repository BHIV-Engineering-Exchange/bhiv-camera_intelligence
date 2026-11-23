"""add_rtsp_path_template_to_dvr_devices

Revision ID: 34469f4e817c
Revises: 0154343f75f2
Create Date: 2026-11-21 12:29:04.115538

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '34469f4e817c'
down_revision: Union[str, Sequence[str], None] = '0154343f75f2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema: Add optional rtsp_path_template to dvr_devices."""
    op.add_column(
        'dvr_devices',
        sa.Column('rtsp_path_template', sa.String(length=255), nullable=True)
    )


def downgrade() -> None:
    """Downgrade schema: Remove rtsp_path_template from dvr_devices."""
    op.drop_column('dvr_devices', 'rtsp_path_template')
