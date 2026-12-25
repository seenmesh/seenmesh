"""Installation-wide providers and model choices, separate from website grants.

Only an explicit operator import may promote legacy workspace configuration.
"""
from alembic import op

revision = "dc40a51f37e2"
down_revision = "c89dbf0b12a7"
branch_labels = depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE system_providers (
            id uuid PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            provider_key varchar(60) NOT NULL, category varchar(40) NOT NULL,
            display_name varchar(200) NOT NULL, config jsonb NOT NULL,
            is_enabled boolean NOT NULL, status varchar(30) NOT NULL, last_checked_at timestamptz,
            analysis_model_choice varchar(120), chat_model_choice varchar(120), visibility_models jsonb,
            CONSTRAINT ck_system_provider_key CHECK
              (provider_key NOT IN ('google_search_console','google_analytics_4','bing_webmaster'))
        )
    """)
    op.execute("CREATE UNIQUE INDEX uq_system_provider_config ON system_providers(provider_key, md5(config::text))")
    op.execute("CREATE TABLE system_model_catalogs (fingerprint varchar(64) PRIMARY KEY, models jsonb NOT NULL)")
    for table in ("provider_usage", "ai_answer_observations"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN system_provider_id uuid REFERENCES system_providers(id) ON DELETE SET NULL")


def downgrade():
    for table in ("provider_usage", "ai_answer_observations"):
        op.drop_column(table, "system_provider_id")
    op.drop_table("system_model_catalogs")
    op.drop_table("system_providers")
