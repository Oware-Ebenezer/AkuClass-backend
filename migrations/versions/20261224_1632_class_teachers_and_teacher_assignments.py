"""class teachers and teacher assignments"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "8272f3b607c1"
down_revision: str | None = "823959d2216f"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "class_teachers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["academic_years.id"], name=op.f("fk_class_teachers_academic_year_id_academic_years")
        ),
        sa.ForeignKeyConstraint(["class_id"], ["classes.id"], name=op.f("fk_class_teachers_class_id_classes")),
        sa.ForeignKeyConstraint(["teacher_id"], ["teachers.id"], name=op.f("fk_class_teachers_teacher_id_teachers")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_class_teachers")),
        sa.UniqueConstraint("class_id", "academic_year_id", name="uq_class_teachers"),
    )
    op.create_index(op.f("ix_class_teachers_academic_year_id"), "class_teachers", ["academic_year_id"], unique=False)
    op.create_index(op.f("ix_class_teachers_teacher_id"), "class_teachers", ["teacher_id"], unique=False)
    op.create_table(
        "teacher_assignments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("teacher_id", sa.Uuid(), nullable=False),
        sa.Column("class_subject_id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "ENDED", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("(status = 'ENDED') = (end_date IS NOT NULL)", name=op.f("ck_teacher_assignments_ended")),
        sa.CheckConstraint("end_date >= start_date", name=op.f("ck_teacher_assignments_dates")),
        sa.ForeignKeyConstraint(
            ["academic_year_id"],
            ["academic_years.id"],
            name=op.f("fk_teacher_assignments_academic_year_id_academic_years"),
        ),
        sa.ForeignKeyConstraint(
            ["class_subject_id"],
            ["class_subjects.id"],
            name=op.f("fk_teacher_assignments_class_subject_id_class_subjects"),
        ),
        sa.ForeignKeyConstraint(
            ["teacher_id"], ["teachers.id"], name=op.f("fk_teacher_assignments_teacher_id_teachers")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teacher_assignments")),
    )
    op.create_index(
        op.f("ix_teacher_assignments_academic_year_id"), "teacher_assignments", ["academic_year_id"], unique=False
    )
    op.create_index(
        op.f("ix_teacher_assignments_class_subject_id"), "teacher_assignments", ["class_subject_id"], unique=False
    )
    op.create_index(op.f("ix_teacher_assignments_teacher_id"), "teacher_assignments", ["teacher_id"], unique=False)
    op.create_index(
        "uq_teacher_assignments_active",
        "teacher_assignments",
        ["class_subject_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_teacher_assignments_active", table_name="teacher_assignments", postgresql_where=sa.text("status = 'ACTIVE'")
    )
    op.drop_index(op.f("ix_teacher_assignments_teacher_id"), table_name="teacher_assignments")
    op.drop_index(op.f("ix_teacher_assignments_class_subject_id"), table_name="teacher_assignments")
    op.drop_index(op.f("ix_teacher_assignments_academic_year_id"), table_name="teacher_assignments")
    op.drop_table("teacher_assignments")
    op.drop_index(op.f("ix_class_teachers_teacher_id"), table_name="class_teachers")
    op.drop_index(op.f("ix_class_teachers_academic_year_id"), table_name="class_teachers")
    op.drop_table("class_teachers")
