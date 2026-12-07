"""Step 8 cleanup: drop the gamification, habits and learning tables and the educator role.

These features were switched off in step 1 (docs/PROJECT_PLAN.md D1) and their code is deleted in
step 8. Upgrade drops their 12 tables and users.xp, and turns any "educator" account into a plain
"user" (step 1 already made the two roles act the same).

Downgrade recreates the tables and the column exactly as 0001 / 0003 made them, empty. The rows that
were in them, and which accounts were educators, cannot be brought back.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

TABLES = [
    "savings_checkins",
    "habit_checklist",
    "user_activity",
    "user_achievements",
    "xp_events",
    "quiz_attempts",
    "learning_progress",
    "assessment_questions",
    "flashcards",
    "lesson_translations",
    "lessons",
    "courses",
]  # children before parents


def upgrade() -> None:
    op.execute("UPDATE users SET role = 'user' WHERE role = 'educator'")
    for table in TABLES:
        op.drop_table(table)  # drops its indexes and constraints too
    with op.batch_alter_table("users") as batch:
        batch.drop_column("xp")


def downgrade() -> None:
    op.add_column("users", sa.Column("xp", sa.Integer(), server_default="0", nullable=False))
    op.create_table(
        "courses",
        sa.Column("slug", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("topic", sa.String(length=40), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("level", sa.String(length=20), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("is_published", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_courses")),
        sa.UniqueConstraint("slug", name=op.f("uq_courses_slug")),
    )
    op.create_index(op.f("ix_courses_created_at"), "courses", ["created_at"], unique=False)
    op.create_index(op.f("ix_courses_topic"), "courses", ["topic"], unique=False)
    op.create_table(
        "lessons",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("est_minutes", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], name=op.f("fk_lessons_course_id_courses"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lessons")),
    )
    op.create_index(op.f("ix_lessons_course_id"), "lessons", ["course_id"], unique=False)
    op.create_index(op.f("ix_lessons_created_at"), "lessons", ["created_at"], unique=False)
    op.create_table(
        "lesson_translations",
        sa.Column("lesson_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("model", sa.String(length=80), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["lesson_id"], ["lessons.id"], name=op.f("fk_lesson_translations_lesson_id_lessons"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_lesson_translations")),
        sa.UniqueConstraint("lesson_id", "language", name="uq_lesson_translations_lesson_language"),
    )
    op.create_index(op.f("ix_lesson_translations_created_at"), "lesson_translations", ["created_at"], unique=False)
    op.create_index(op.f("ix_lesson_translations_lesson_id"), "lesson_translations", ["lesson_id"], unique=False)
    op.create_table(
        "flashcards",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("front", sa.Text(), nullable=False),
        sa.Column("back", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], name=op.f("fk_flashcards_course_id_courses"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_flashcards")),
    )
    op.create_index(op.f("ix_flashcards_course_id"), "flashcards", ["course_id"], unique=False)
    op.create_index(op.f("ix_flashcards_created_at"), "flashcards", ["created_at"], unique=False)
    op.create_table(
        "assessment_questions",
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("correct_index", sa.Integer(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], name=op.f("fk_assessment_questions_course_id_courses"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assessment_questions")),
    )
    op.create_index(op.f("ix_assessment_questions_course_id"), "assessment_questions", ["course_id"], unique=False)
    op.create_index(op.f("ix_assessment_questions_created_at"), "assessment_questions", ["created_at"], unique=False)
    op.create_table(
        "learning_progress",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("completion", sa.Float(), nullable=False),
        sa.Column("completed_lessons", sa.JSON(), nullable=False),
        sa.Column("best_score", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], name=op.f("fk_learning_progress_course_id_courses"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_learning_progress_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_learning_progress")),
        sa.UniqueConstraint("user_id", "course_id", name="uq_learning_progress_user_course"),
    )
    op.create_index(op.f("ix_learning_progress_course_id"), "learning_progress", ["course_id"], unique=False)
    op.create_index(op.f("ix_learning_progress_created_at"), "learning_progress", ["created_at"], unique=False)
    op.create_index(op.f("ix_learning_progress_user_id"), "learning_progress", ["user_id"], unique=False)
    op.create_table(
        "quiz_attempts",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("course_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], name=op.f("fk_quiz_attempts_course_id_courses"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_quiz_attempts_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quiz_attempts")),
    )
    op.create_index(op.f("ix_quiz_attempts_course_id"), "quiz_attempts", ["course_id"], unique=False)
    op.create_index(op.f("ix_quiz_attempts_created_at"), "quiz_attempts", ["created_at"], unique=False)
    op.create_index(op.f("ix_quiz_attempts_user_id"), "quiz_attempts", ["user_id"], unique=False)
    op.create_table(
        "xp_events",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("ref", sa.String(length=120), nullable=False),
        sa.Column("xp", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_xp_events_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_xp_events")),
        sa.UniqueConstraint("user_id", "action", "ref", name="uq_xp_events_user_action_ref"),
    )
    op.create_index(op.f("ix_xp_events_created_at"), "xp_events", ["created_at"], unique=False)
    op.create_index(op.f("ix_xp_events_user_id"), "xp_events", ["user_id"], unique=False)
    op.create_table(
        "user_achievements",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=40), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_user_achievements_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_achievements")),
        sa.UniqueConstraint("user_id", "key", name="uq_user_achievements_user_key"),
    )
    op.create_index(op.f("ix_user_achievements_created_at"), "user_achievements", ["created_at"], unique=False)
    op.create_index(op.f("ix_user_achievements_user_id"), "user_achievements", ["user_id"], unique=False)
    op.create_table(
        "user_activity",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("activity_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_user_activity_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_activity")),
        sa.UniqueConstraint("user_id", "activity_date", "kind", name="uq_user_activity_day_kind"),
    )
    op.create_index(op.f("ix_user_activity_activity_date"), "user_activity", ["activity_date"], unique=False)
    op.create_index(op.f("ix_user_activity_created_at"), "user_activity", ["created_at"], unique=False)
    op.create_index(op.f("ix_user_activity_user_id"), "user_activity", ["user_id"], unique=False)
    op.create_table(
        "habit_checklist",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("item_key", sa.String(length=60), nullable=False),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_habit_checklist_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_habit_checklist")),
        sa.UniqueConstraint("user_id", "item_key", name="uq_habit_checklist_user_item"),
    )
    op.create_index(op.f("ix_habit_checklist_created_at"), "habit_checklist", ["created_at"], unique=False)
    op.create_index(op.f("ix_habit_checklist_user_id"), "habit_checklist", ["user_id"], unique=False)
    op.create_table(
        "savings_checkins",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("saved", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_savings_checkins_user_id_users"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_savings_checkins")),
        sa.UniqueConstraint("user_id", "week_start", name="uq_savings_checkins_user_week"),
    )
    op.create_index(op.f("ix_savings_checkins_created_at"), "savings_checkins", ["created_at"], unique=False)
    op.create_index(op.f("ix_savings_checkins_user_id"), "savings_checkins", ["user_id"], unique=False)
