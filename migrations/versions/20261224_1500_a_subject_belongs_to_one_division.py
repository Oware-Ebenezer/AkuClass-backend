"""a subject belongs to one division, and its code is optional"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7c1e5b0a94d3"
down_revision: str | None = "4979692c7922"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _indexes(*columns: str) -> None:
    for name in ("name", "code"):
        op.drop_index(f"uq_subjects_{name}", table_name="subjects")
        op.create_index(f"uq_subjects_{name}", "subjects", [*columns, sa.literal_column(f"lower({name})")], unique=True)


def upgrade() -> None:
    op.alter_column("subjects", "code", existing_type=sa.String(length=12), nullable=True)
    _indexes("school_id", "level")
    # A shared subject becomes the one of JHS, and gets a copy for SHS that the SHS classes take instead.
    op.execute("""
        INSERT INTO subjects (id, school_id, name, code, description, level, category, status)
        SELECT gen_random_uuid(), s.school_id, s.name, s.code, s.description, 'SHS', s.category, s.status
        FROM subjects s JOIN schools ON schools.id = s.school_id
        WHERE s.level = 'BOTH' AND schools.school_type = 'JHS_SHS'
    """)
    op.execute("""
        UPDATE class_subjects SET subject_id = copy.id
        FROM subjects old, subjects copy, classes
        WHERE old.id = class_subjects.subject_id AND old.level = 'BOTH'
          AND copy.school_id = old.school_id AND copy.name = old.name AND copy.level = 'SHS'
          AND classes.id = class_subjects.class_id AND classes.level LIKE 'SHS%'
    """)
    op.execute("""
        UPDATE subjects SET level = CASE WHEN schools.school_type = 'SHS' THEN 'SHS' ELSE 'JHS' END
        FROM schools WHERE schools.id = subjects.school_id AND subjects.level = 'BOTH'
    """)
    op.execute("UPDATE subjects SET category = 'CORE' WHERE level = 'JHS'")
    op.drop_constraint(op.f("ck_subjects_level"), "subjects", type_="check")
    op.create_check_constraint(op.f("ck_subjects_level"), "subjects", "level IN ('JHS', 'SHS')")


def downgrade() -> None:
    """Stops, and changes nothing, if a subject has no code or both divisions have a subject of the same name."""
    op.drop_constraint(op.f("ck_subjects_level"), "subjects", type_="check")
    op.create_check_constraint(op.f("ck_subjects_level"), "subjects", "level IN ('JHS', 'SHS', 'BOTH')")
    _indexes("school_id")
    op.alter_column("subjects", "code", existing_type=sa.String(length=12), nullable=False)
