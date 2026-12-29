"""teaching confirmations"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4d253b1863c"
down_revision: str | None = "8272f3b607c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teaching_confirmations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["academic_year_id"],
            ["academic_years.id"],
            name=op.f("fk_teaching_confirmations_academic_year_id_academic_years"),
        ),
        sa.ForeignKeyConstraint(["class_id"], ["classes.id"], name=op.f("fk_teaching_confirmations_class_id_classes")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teaching_confirmations")),
        sa.UniqueConstraint("class_id", "academic_year_id", name="uq_teaching_confirmations"),
    )
    op.create_index(
        op.f("ix_teaching_confirmations_academic_year_id"), "teaching_confirmations", ["academic_year_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_teaching_confirmations_academic_year_id"), table_name="teaching_confirmations")
    op.drop_table("teaching_confirmations")
