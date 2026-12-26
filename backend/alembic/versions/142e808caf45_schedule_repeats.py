"""Weekday and count-based job schedules. Daily maps to all days and weekly to Monday."""
from alembic import context, op
import sqlalchemy as sa

revision = "142e808caf45"
down_revision = "dc40a51f37e2"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE schedules
            ADD COLUMN repeat_count integer,
            ADD COLUMN repeat_period varchar(5),
            ADD COLUMN repeat_anchor timestamptz,
            ADD COLUMN weekdays integer[],
            ADD COLUMN repeat_timezone varchar(64),
            ADD CONSTRAINT ck_schedule_repeat CHECK (
                (repeat_count IS NULL AND repeat_period IS NULL AND repeat_anchor IS NULL)
                OR (repeat_count IS NOT NULL AND repeat_count > 0 AND repeat_period IS NOT NULL
                    AND repeat_period IN ('day','week','month') AND repeat_anchor IS NOT NULL))
    """)

    # Existing schedules have an absolute due time and no zone. Keep their local clock time.
    zone = context.get_x_argument(as_dictionary=True).get("schedule_timezone", "UTC")
    op.execute(sa.text("""
        UPDATE schedules SET repeat_period='week',
            repeat_count=CASE interval_minutes WHEN 1440 THEN 7 ELSE 1 END,
            weekdays=CASE interval_minutes WHEN 1440 THEN ARRAY[0,1,2,3,4,5,6] ELSE ARRAY[0] END,
            repeat_timezone=:zone, repeat_anchor=next_run_at
        WHERE interval_minutes IN (1440,10080)
    """).bindparams(zone=zone))
    op.execute("""
        WITH weekly AS (
            SELECT id, repeat_timezone, date_trunc('week', now() AT TIME ZONE repeat_timezone)
                + (next_run_at AT TIME ZONE repeat_timezone)::time AS monday
            FROM schedules WHERE interval_minutes=10080
        )
        UPDATE schedules s SET next_run_at = (
            CASE WHEN w.monday > (now() AT TIME ZONE w.repeat_timezone)
                THEN w.monday ELSE w.monday + interval '7 days' END
        ) AT TIME ZONE w.repeat_timezone
        FROM weekly w WHERE s.id=w.id
    """)


def downgrade():
    op.drop_constraint("ck_schedule_repeat", "schedules")
    for column in ("weekdays", "repeat_timezone", "repeat_anchor", "repeat_period", "repeat_count"):
        op.drop_column("schedules", column)
