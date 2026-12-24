"""academic years terms classes and subjects"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "4979692c7922"
down_revision: str | None = "e072c72aa93a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "academic_years",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("PLANNED", "ACTIVE", "CLOSED", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("end_date > start_date", name=op.f("ck_academic_years_dates")),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], name=op.f("fk_academic_years_school_id_schools")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_academic_years")),
    )
    op.create_index(
        "uq_academic_years_active",
        "academic_years",
        ["school_id"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )
    op.create_index(
        "uq_academic_years_name", "academic_years", ["school_id", sa.literal_column("lower(name)")], unique=True
    )
    op.create_table(
        "classes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column(
            "level",
            sa.Enum(
                "JHS 1",
                "JHS 2",
                "JHS 3",
                "SHS 1",
                "SHS 2",
                "SHS 3",
                name="level",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("section", sa.String(length=40), nullable=True),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "INACTIVE", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], name=op.f("fk_classes_school_id_schools")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classes")),
    )
    op.create_index("uq_classes_name", "classes", ["school_id", sa.literal_column("lower(name)")], unique=True)
    op.create_table(
        "subjects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("school_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("code", sa.String(length=12), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column(
            "level",
            sa.Enum("JHS", "SHS", "BOTH", name="level", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column(
            "category",
            sa.Enum(
                "CORE",
                "SCIENCE",
                "BUSINESS",
                "GENERAL_ARTS",
                "VISUAL_ARTS",
                "HOME_ECONOMICS",
                "AGRICULTURE",
                "TECHNICAL",
                name="category",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "INACTIVE", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["school_id"], ["schools.id"], name=op.f("fk_subjects_school_id_schools")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subjects")),
    )
    op.create_index("uq_subjects_code", "subjects", ["school_id", sa.literal_column("lower(code)")], unique=True)
    op.create_index("uq_subjects_name", "subjects", ["school_id", sa.literal_column("lower(name)")], unique=True)
    op.create_table(
        "class_subjects",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("class_id", sa.Uuid(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["academic_years.id"], name=op.f("fk_class_subjects_academic_year_id_academic_years")
        ),
        sa.ForeignKeyConstraint(["class_id"], ["classes.id"], name=op.f("fk_class_subjects_class_id_classes")),
        sa.ForeignKeyConstraint(["subject_id"], ["subjects.id"], name=op.f("fk_class_subjects_subject_id_subjects")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_class_subjects")),
        sa.UniqueConstraint("class_id", "subject_id", "academic_year_id", name="uq_class_subjects"),
    )
    op.create_index(op.f("ix_class_subjects_academic_year_id"), "class_subjects", ["academic_year_id"], unique=False)
    op.create_index(op.f("ix_class_subjects_subject_id"), "class_subjects", ["subject_id"], unique=False)
    op.create_table(
        "terms",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("academic_year_id", sa.Uuid(), nullable=False),
        sa.Column(
            "division",
            sa.Enum("JHS", "SHS", name="division", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("PLANNED", "ACTIVE", "CLOSED", name="status", native_enum=False, create_constraint=True, length=20),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("end_date > start_date", name=op.f("ck_terms_dates")),
        sa.ForeignKeyConstraint(
            ["academic_year_id"], ["academic_years.id"], name=op.f("fk_terms_academic_year_id_academic_years")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_terms")),
        sa.UniqueConstraint(
            "academic_year_id", "division", "sequence", name=op.f("uq_terms_academic_year_id_division_sequence")
        ),
    )
    op.create_index(
        "uq_terms_active",
        "terms",
        ["academic_year_id", "division"],
        unique=True,
        postgresql_where=sa.text("status = 'ACTIVE'"),
    )


def downgrade() -> None:
    op.drop_index("uq_terms_active", table_name="terms", postgresql_where=sa.text("status = 'ACTIVE'"))
    op.drop_table("terms")
    op.drop_index(op.f("ix_class_subjects_subject_id"), table_name="class_subjects")
    op.drop_index(op.f("ix_class_subjects_academic_year_id"), table_name="class_subjects")
    op.drop_table("class_subjects")
    op.drop_index("uq_subjects_name", table_name="subjects")
    op.drop_index("uq_subjects_code", table_name="subjects")
    op.drop_table("subjects")
    op.drop_index("uq_classes_name", table_name="classes")
    op.drop_table("classes")
    op.drop_index("uq_academic_years_name", table_name="academic_years")
    op.drop_index(
        "uq_academic_years_active", table_name="academic_years", postgresql_where=sa.text("status = 'ACTIVE'")
    )
    op.drop_table("academic_years")
