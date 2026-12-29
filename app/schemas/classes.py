"""Contract §10.4 and §10.5."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from app.models import ClassLevel, Division, RecordStatus, SubjectCategory
from app.schemas.common import Named, PageQuery, Search, Text, TrimmedText, blank_is_none

ClassName = Annotated[TrimmedText, Field(min_length=1, max_length=60)]
Section = Annotated[Annotated[TrimmedText, Field(max_length=40)] | None, AfterValidator(blank_is_none)]
SubjectName = Annotated[TrimmedText, Field(min_length=1, max_length=100)]
SubjectCode = Annotated[
    Annotated[Text, StringConstraints(strip_whitespace=True, to_upper=True), Field(max_length=12)] | None,
    AfterValidator(blank_is_none),
]
Description = Annotated[Annotated[TrimmedText, Field(max_length=500)] | None, AfterValidator(blank_is_none)]


class ClassCreate(BaseModel):
    name: ClassName
    level: ClassLevel
    section: Section = None


class ClassUpdate(BaseModel):
    """Only what was sent is changed. `name` and `status` may be left out, but not be null."""

    name: ClassName = None
    section: Section = None
    status: RecordStatus = None


class ClassFilter(BaseModel):
    search: Search = ""
    division: Division | None = None
    status: RecordStatus | None = None
    academic_year_id: UUID | None = None


class ClassQuery(ClassFilter, PageQuery):
    pass


class PersonRef(BaseModel):
    id: UUID
    display_name: str


class ClassData(BaseModel):
    id: UUID
    name: str
    division: Division
    level: ClassLevel
    section: str | None
    student_count: int
    class_teacher: PersonRef | None
    academic_year: str  # its name, or empty when the school has none open
    status: RecordStatus


class SubjectCreate(BaseModel):
    name: SubjectName
    code: SubjectCode = None
    level: Division
    category: SubjectCategory
    description: Description = None


class SubjectUpdate(BaseModel):
    """Only what was sent is changed. `code` and `description` may be null."""

    name: SubjectName = None
    code: SubjectCode = None
    level: Division = None
    category: SubjectCategory = None
    description: Description = None
    status: RecordStatus = None


class SubjectFilter(BaseModel):
    search: Search = ""
    level: Division | None = None
    category: SubjectCategory | None = None
    status: RecordStatus | None = None


class SubjectQuery(SubjectFilter, PageQuery):
    pass


class SubjectItem(BaseModel):
    id: UUID
    name: str
    code: str | None
    level: Division
    category: SubjectCategory
    description: str | None
    class_count: int
    status: RecordStatus


class TeacherRef(PersonRef):
    staff_number: str


class SubjectDetail(SubjectItem):
    classes: list[Named]
    teachers: list[TeacherRef]


class ClassSubjectCreate(BaseModel):
    class_id: UUID
    subject_id: UUID
    academic_year_id: UUID


class ClassSubjectQuery(PageQuery):
    academic_year_id: UUID | None = None


class ClassSubjectData(BaseModel):
    id: UUID
    subject: Named
    teacher: TeacherRef | None
    teacher_assignment_id: UUID | None


class ClassTeacherUpdate(BaseModel):
    teacher_id: UUID
    academic_year_id: UUID


class SubjectTeacherUpdate(BaseModel):
    teacher_id: UUID | None  # null leaves the subject without a teacher


class MyClassRef(Named):
    division: Division
    student_count: int


class MySubject(BaseModel):
    class_subject_id: UUID
    teacher_assignment_id: UUID
    subject: Named


class MyClass(BaseModel):
    school_class: MyClassRef = Field(serialization_alias="class")
    is_class_teacher: bool
    subjects: list[MySubject]
