"""drop six unused tables: candle, derivative_tick, system_command, watchlist_focus,
corporate_sentiment, news_embedding

Checked in production on 2026-12-08 (tb-ai-brain backlog L1):
- candle, derivative_tick, system_command, watchlist_focus, corporate_sentiment: 0 rows, no writer;
- news_embedding: 5,001 rows, but no code reads or writes it any more.
None is a hypertable, and no other table or view depends on them.

The code that read them is removed in tb-backend and tb-research-agent (chore/drop-unused-tables):
deploy those first. downgrade() recreates the tables exactly as they were (empty).

Revision ID: 5ad260bdf049
Revises: 62f86b5fc525
Create Date: 2026-12-08 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5ad260bdf049"
down_revision: Union[str, None] = "62f86b5fc525"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = (
    "news_embedding",
    "corporate_sentiment",
    "watchlist_focus",
    "system_command",
    "derivative_tick",
    "candle",
)

# pg_dump --schema-only of the six tables, production, 2026-12-08.
RECREATE = [
    """CREATE TABLE candle (
    ts timestamp with time zone NOT NULL,
    symbol character varying(30) NOT NULL,
    timeframe character varying(10) NOT NULL,
    open numeric(14,4) NOT NULL,
    high numeric(14,4) NOT NULL,
    low numeric(14,4) NOT NULL,
    close numeric(14,4) NOT NULL,
    volume bigint NOT NULL,
    vwap numeric(14,4),
    source character varying(10) NOT NULL
)""",
    """CREATE TABLE corporate_sentiment (
    id integer NOT NULL,
    announcement_id integer NOT NULL,
    symbol character varying(20) NOT NULL,
    sentiment_direction smallint,
    sentiment_magnitude character varying(10),
    sentiment_horizon character varying(10),
    sentiment_is_material boolean,
    sentiment_confidence numeric(4,3),
    sentiment_score numeric(6,4),
    sentiment_reasoning text,
    sentiment_model character varying(50),
    scored_at timestamp with time zone NOT NULL
)""",
    """CREATE SEQUENCE corporate_sentiment_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1""",
    """ALTER SEQUENCE corporate_sentiment_id_seq OWNED BY corporate_sentiment.id""",
    """CREATE TABLE derivative_tick (
    id bigint NOT NULL,
    "timestamp" timestamp with time zone NOT NULL,
    symbol character varying(50) NOT NULL,
    contract_type character varying(10) NOT NULL,
    strike numeric(18,2),
    expiry date NOT NULL,
    price numeric(18,4),
    bid numeric(18,4),
    ask numeric(18,4),
    volume bigint,
    open_interest bigint,
    implied_vol numeric(10,4),
    created_at timestamp with time zone NOT NULL
)""",
    """CREATE SEQUENCE derivative_tick_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1""",
    """ALTER SEQUENCE derivative_tick_id_seq OWNED BY derivative_tick.id""",
    """CREATE TABLE news_embedding (
    id integer NOT NULL,
    announcement_id integer,
    news_id integer,
    source character varying(50) NOT NULL,
    symbol character varying(20) NOT NULL,
    chunk_text text NOT NULL,
    published_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    embedding vector(768)
)""",
    """CREATE SEQUENCE news_embedding_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1""",
    """ALTER SEQUENCE news_embedding_id_seq OWNED BY news_embedding.id""",
    """CREATE TABLE system_command (
    id integer NOT NULL,
    command_type character varying(50) NOT NULL,
    status character varying(20) DEFAULT 'PENDING'::character varying NOT NULL,
    issued_by character varying(100),
    broker character varying(50),
    reason text,
    payload json DEFAULT '{}'::json,
    issued_at timestamp with time zone DEFAULT now() NOT NULL,
    acknowledged_at timestamp with time zone,
    result_message text
)""",
    """CREATE SEQUENCE system_command_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1""",
    """ALTER SEQUENCE system_command_id_seq OWNED BY system_command.id""",
    """CREATE TABLE watchlist_focus (
    "timestamp" timestamp with time zone NOT NULL,
    symbol character varying(50) NOT NULL,
    xgboost_prob numeric(5,4) NOT NULL,
    technical_score numeric(5,2),
    features_json jsonb,
    created_at timestamp with time zone NOT NULL
)""",
    """ALTER TABLE ONLY corporate_sentiment ALTER COLUMN id SET DEFAULT nextval('corporate_sentiment_id_seq'::regclass)""",
    """ALTER TABLE ONLY derivative_tick ALTER COLUMN id SET DEFAULT nextval('derivative_tick_id_seq'::regclass)""",
    """ALTER TABLE ONLY news_embedding ALTER COLUMN id SET DEFAULT nextval('news_embedding_id_seq'::regclass)""",
    """ALTER TABLE ONLY system_command ALTER COLUMN id SET DEFAULT nextval('system_command_id_seq'::regclass)""",
    """ALTER TABLE ONLY candle
    ADD CONSTRAINT candle_pkey PRIMARY KEY (ts, symbol, timeframe)""",
    """ALTER TABLE ONLY corporate_sentiment
    ADD CONSTRAINT corporate_sentiment_pkey PRIMARY KEY (id)""",
    """ALTER TABLE ONLY derivative_tick
    ADD CONSTRAINT derivative_tick_pkey PRIMARY KEY (id)""",
    """ALTER TABLE ONLY news_embedding
    ADD CONSTRAINT news_embedding_pkey PRIMARY KEY (id)""",
    """ALTER TABLE ONLY system_command
    ADD CONSTRAINT system_command_pkey PRIMARY KEY (id)""",
    """ALTER TABLE ONLY derivative_tick
    ADD CONSTRAINT uq_deriv_tick_ts_sym_typ_strk_exp UNIQUE ("timestamp", symbol, contract_type, strike, expiry)""",
    """ALTER TABLE ONLY watchlist_focus
    ADD CONSTRAINT watchlist_focus_pkey PRIMARY KEY ("timestamp", symbol)""",
    """CREATE INDEX ix_corporate_sentiment_scored_at ON corporate_sentiment USING btree (scored_at)""",
    """CREATE INDEX ix_corporate_sentiment_symbol ON corporate_sentiment USING btree (symbol)""",
    """CREATE INDEX ix_derivative_tick_expiry ON derivative_tick USING btree (expiry)""",
    """CREATE INDEX ix_derivative_tick_symbol ON derivative_tick USING btree (symbol)""",
    """CREATE INDEX ix_derivative_tick_timestamp ON derivative_tick USING btree ("timestamp")""",
    """CREATE INDEX ix_news_embedding_embedding_hnsw ON news_embedding USING hnsw (embedding public.vector_cosine_ops)""",
    """CREATE INDEX ix_news_embedding_symbol ON news_embedding USING btree (symbol)""",
    """CREATE INDEX ix_system_command_command_type ON system_command USING btree (command_type)""",
    """CREATE INDEX ix_system_command_issued_at ON system_command USING btree (issued_at)""",
    """CREATE INDEX ix_system_command_status ON system_command USING btree (status)""",
    """ALTER TABLE ONLY corporate_sentiment
    ADD CONSTRAINT corporate_sentiment_announcement_id_fkey FOREIGN KEY (announcement_id) REFERENCES corporate_announcement(id) ON DELETE CASCADE""",
    """ALTER TABLE ONLY news_embedding
    ADD CONSTRAINT news_embedding_announcement_id_fkey FOREIGN KEY (announcement_id) REFERENCES corporate_announcement(id) ON DELETE SET NULL""",
    """ALTER TABLE ONLY news_embedding
    ADD CONSTRAINT news_embedding_news_id_fkey FOREIGN KEY (news_id) REFERENCES news(news_id) ON DELETE SET NULL""",
]


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table}")


def downgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    for statement in RECREATE:
        op.execute(statement)
