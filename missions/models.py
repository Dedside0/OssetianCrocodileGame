"""Persistent vocabulary. Mission records are not public lobby data."""

from sqlalchemy import JSON, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Mission(Base):
    __tablename__ = "missions"
    __table_args__ = (
        UniqueConstraint("category_id", "word"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Stable seed identity; teacher-authored entries leave it null.
    seed_key: Mapped[str | None] = mapped_column(String(80), unique=True)
    title: Mapped[str] = mapped_column(String(160), unique=True)
    teacher_description: Mapped[str]
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"))
    word: Mapped[str]
    translation_ru: Mapped[str]
    accepted_answers: Mapped[list[str]] = mapped_column(JSON)
    source_url: Mapped[str]
