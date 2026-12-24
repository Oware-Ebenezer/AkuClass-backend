"""students teachers and enrollments"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "823959d2216f"
down_revision: str | None = "7c1e5b0a94d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "students",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("admission_number", sa.String(length=40), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column(
            "gender",
            sa.Enum("MALE", "FEMALE", name="gender", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("address", sa.String(length=300), nullable=True),
        sa.Column("admission_date", sa.Date(), nullable=False),
        sa.Column("guardian_name", sa.String(length=150), nullable=False),
        sa.Column("guardian_relationship", sa.String(length=80), nullable=True),
        sa.Column("guardian_phone", sa.String(length=20), nullable=False),
        sa.Column("guardian_email", sa.String(length=254), nullable=True),
        sa.Column("guardian_address", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("date_of_birth < admission_date", name=op.f("ck_students_dates")),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], name=op.f("fk_students_school_id_schools")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_students_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_students")),
        sa.UniqueConstraint("user_id", name=op.f("uq_students_user_id")),
    )
    op.create_index(
        "uq_students_admission_number",
        "students",
        ["school_id", sa.literal_column("lower(replace(admission_number, ' ', ''))")],
        unique=True,
    )
    op.create_table(
        "teachers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("staff_number", sa.String(length=40), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], name=op.f("fk_teachers_school_id_schools")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_teachers_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_teachers")),
        sa.UniqueConstraint("user_id", name=op.f("uq_teachers_user_id")),
    )
    op.create_index(
        "uq_teachers_staff_number", "teachers", ["school_id", sa.literal_column("lower(staff_number)")], unique=True
    )
    op.create_table(
        "enrollments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("student_id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "ENDED", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column(
            "outcome",
            sa.Enum(
                "PROMOTED",
                "REPEATED",
                "COMPLETED",
                "LEFT",
                name="outcome",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=True,
        ),
        sa.Column("next_class_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("(status = 'ENDED') = (end_date IS NOT NULL)", name=op.f("ck_enrollments_ended")),
        sa.CheckConstraint("end_date >= start_date", name=op.f("ck_enrollments_dates")),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["academic_years.id"], name=op.f("fk_enrollments_academic_year_id_academic_years")
        ),
        sa.ForeignKeyConstraint(["class_id"], ["classes.id"], name=op.f("fk_enrollments_class_id_classes")),
        sa.ForeignKeyConstraint(["next_class_id"], ["classes.id"], name=op.f("fk_enrollments_next_class_id_classes")),
        sa.ForeignKeyConstraint(["student_id"], ["students.id"], name=op.f("fk_enrollments_student_id_students")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_enrollments")),
    )
    op.create_index(op.f("ix_enrollments_academic_year_id"), "enrollments", ["academic_year_id"], unique=False)
    op.create_index(op.f("ix_enrollments_class_id"), "enrollments", ["class_id"], unique=False)
    op.create_index(op.f("ix_enrollments_student_id"), "enrollments", ["student_id"], unique=False)
    op.create_index(
        "uq_enrollments_active",
        "enrollments",
        ["student_id", "academic_year_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("uq_enrollments_active", table_name="enrollments", postgresql_where=sa.text("status = 'ACTIVE'"))
    op.drop_index(op.f("ix_enrollments_student_id"), table_name="enrollments")
    op.drop_index(op.f("ix_enrollments_class_id"), table_name="enrollments")
    op.drop_index(op.f("ix_enrollments_academic_year_id"), table_name="enrollments")
    op.drop_table("enrollments")
    op.drop_index("uq_teachers_staff_number", table_name="teachers")
    op.drop_table("teachers")
    op.drop_index("uq_students_admission_number", table_name="students")
    op.drop_table("students")
