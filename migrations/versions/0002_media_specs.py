"""Add actual_resolution, fps, audio_bitrate_kbps, and codec_summary to download_jobs.

Revision ID: 0002_media_specs
Revises: 0001_initial_schema
Create Date: 2026-12-02 10:35:00
"""

from alembic import op
import sqlalchemy as sa

revision = "0002_media_specs"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("download_jobs"):
        return

    existing_cols = {col["name"] for col in inspector.get_columns("download_jobs")}
    with op.batch_alter_table("download_jobs") as batch_op:
        if "actual_resolution" not in existing_cols:
            batch_op.add_column(
                sa.Column("actual_resolution", sa.String(length=32), nullable=True)
            )
        if "fps" not in existing_cols:
            batch_op.add_column(sa.Column("fps", sa.Float(), nullable=True))
        if "audio_bitrate_kbps" not in existing_cols:
            batch_op.add_column(
                sa.Column("audio_bitrate_kbps", sa.Integer(), nullable=True)
            )
        if "codec_summary" not in existing_cols:
            batch_op.add_column(
                sa.Column("codec_summary", sa.String(length=64), nullable=True)
            )


def downgrade():
    with op.batch_alter_table("download_jobs") as batch_op:
        batch_op.drop_column("codec_summary")
        batch_op.drop_column("audio_bitrate_kbps")
        batch_op.drop_column("fps")
        batch_op.drop_column("actual_resolution")
