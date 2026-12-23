"""Support repeatable room creation, response snapshots and FIFO promotion."""

import sqlalchemy as sa

from alembic import op

revision = "0003_complete_contract"
down_revision = "0002_waitlist"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint("resources_name_key", "resources", type_="unique")
    op.add_column("idempotency_keys", sa.Column("response_body", sa.JSON()))
    op.add_column(
        "waitlist", sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"))
    )
    op.add_column(
        "waitlist",
        sa.Column(
            "calendar_data_stale",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.drop_constraint("uq_waitlist_entry", "waitlist", type_="unique")
    op.create_index(
        "uq_waitlist_waiting",
        "waitlist",
        ["resource_id", "user_id", "starts_at", "ends_at"],
        unique=True,
        postgresql_where=sa.text("status = 'waiting'"),
    )
    op.create_index(
        "ix_waitlist_resource_created", "waitlist", ["resource_id", "created_at"]
    )
    op.create_index("ix_bookings_user_start", "bookings", ["user_id", "starts_at"])
    op.create_index("ix_bookings_user_created", "bookings", ["user_id", "created_at"])


def downgrade():
    op.drop_index("ix_bookings_user_created", table_name="bookings")
    op.drop_index("ix_bookings_user_start", table_name="bookings")
    op.drop_index("ix_waitlist_resource_created", table_name="waitlist")
    op.drop_index("uq_waitlist_waiting", table_name="waitlist")
    op.create_unique_constraint(
        "uq_waitlist_entry",
        "waitlist",
        ["resource_id", "user_id", "starts_at", "ends_at"],
    )
    op.drop_column("waitlist", "calendar_data_stale")
    op.drop_column("waitlist", "booking_id")
    op.drop_column("idempotency_keys", "response_body")
    op.create_unique_constraint("resources_name_key", "resources", ["name"])
