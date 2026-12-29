# TB-Shared-Lib

Single source of truth for all SQLAlchemy models, Pydantic schemas, Alembic migrations, Redis key helpers, and the Telegram notifier. Every Python service depends on this library.

## Commands

```bash
venv/bin/pytest                                                 # tests
venv/bin/pre-commit run --all-files                             # lint + format
venv/bin/alembic revision --autogenerate -m "describe change"  # generate migration
venv/bin/alembic upgrade head                                   # apply migration

# Re-install in a service after changes
pip install -e ../../libs/tb-shared-lib   # run inside service venv
```

## Key Modules

```
src/tb_utils/
├── models/             SQLAlchemy ORM models (source of truth for all tables)
├── schemas/            Pydantic v2 schemas — use ConfigDict(from_attributes=True)
├── config/
│   ├── db_session.py   get_session_factory() + get_db() FastAPI dependency
│   └── settings.py     Base env-var config
├── redis/
│   ├── keys.py         Redis key builders — always use these, never hardcode strings
│   └── sync_market_store.py  store_regime_state(), store_watchlist(), get_regime_state()
├── options/            Option analytics — shared by backend, research-agent & trade-engine
│   ├── resolver.py     Single-contract resolution by target delta
│   ├── strategy_builder.py  Multi-leg construction (hedge-first ordering)
│   ├── payoff.py       Payoff curve (expiry + T+n), breakevens, max P/L, net greeks — pure, N-leg
│   ├── margin.py       SPAN scenarios, exposure, short-option minimum (estimate, `validated=False`)
│   ├── exit_rules.py   `exit_basis` — what exit percentages are applied to (T+n for non-verticals)
│   ├── ideas.py        `suggest_strategies` — bullish + bearish defined-risk strategies straight from a chain, on demand (pure)
│   ├── contracts.py    `option_contract_symbol` — the exchange symbol an option order needs (checked against all 37,910 Upstox options)
│   ├── execution_rules.py  how a saved strategy runs: buys before sells, rollback, P&L, expiry exit; builder strategies exit at
│   │                   50% of the max profit at expiry or a loss of 50% of max loss (`builder_exit_levels`; owner 18 Dec 2026,
│   │                   was 50% of exit_basis from 9 Dec) (pure)
│   ├── gex.py          Gamma exposure by strike, GEX profile and flip level (estimate: calls +, puts -; gamma recomputed from IV) — pure;
│   │                   `gex_walls(rows, spot, as_of)` takes stored rows or the cached chain dicts (never pass dicts to compute_gex)
│   ├── probability.py  Exact POP and expected value at expiry (lognormal; market and view-tilted) — pure
│   ├── vol_view.py     Are an expiry's options cheap or rich? ATM IV vs a HAR-RV forecast from 5-minute bars on IV's own
│   │                   calendar clock; CHEAP < 0.97 < FAIR < 1.08 < RICH (NIFTY weekly study, 4-8 days out; else `tested: false`) — pure
│   └── templates.py    Named structures as strike-step offsets (`resolve_template`) — shared by the builder picker and the generator;
│                       1:2:1 butterflies go through `resolve_butterfly_by_premium` (sold strike 40-50% of the first buy's premium, wing <= 30%)
├── ai/                 The AI gateway: the ONLY way any service asks a model (see *AI gateway* below). config.py (model order,
│                       timeout, budget, prices), backends.py (one adapter per provider), client.py (failover, daily budget,
│                       recording in `ai_call`), schema.py (strict JSON schema for OpenAI), transcript.py (stored bodies -> text)
├── http/               ExternalClient (limit, break, retry, redact, store every request/response) + gemini.py: GeminiClient
│                       (structured JSON, two API keys with 429 failover, model fallback, daily call/rupee budget)
├── greeks.py           Black-Scholes greeks + implied_volatility solver
├── costs.py            Trading charges per broker and segment (equity intraday, delivery, options) from the owner's
│                       contract notes, 18 Dec 2026: brokerage, STT, stamp, exchange, SEBI, GST; unseen charges marked
│                       unconfirmed (DP charges 0 until a note shows one). Upstox = Upstox Plus table (₹30 cap; options ₹30
│                       an order); options brokerage is per order whatever the lots. `option_round_trip` prices a
│                       basket's open + close. Used by the engine's fee estimate, the builder and the suggestions'
│                       cost check (bid-ask + charges ≤ 15% of max profit) — pure
├── announcements.py    Gemini reading of NSE filing PDFs: categories worth reading, answer schema, prompt, `ground` (drops
│                       any number not in the PDF text) — used by tb-research-agent, stored in `announcement_insight`
├── fundamentals.py     Screener universe: the 55 export columns parsed, derived ratios (P/E vs own 5-year, margin
│                       expansion, deleveraging, capex pipeline, FCF yield, smart money), our own market metrics
│                       (trend, relative strength, liquidity, delivery, deals, filings, OI), pillar percentile scores,
│                       a composite and red/green flags — pure; stored in fundamental_universe by tb-collector
├── global_markets.py   Global indices, commodities, currencies and yields stored daily in `global_market_daily`
│                       (code, Yahoo ticker, region, whether it closes after NSE) — collector fetches, backend compares
├── stock_view/         Per-stock view (range, rejections, swings, relative strength, futures build-up, delivery, option
│                       walls, news vs price, confirmations, invalidation, implied move): rules.py (pure, thresholds as
│                       constants), wording.json (every sentence, placeholders only, no logic), view.py (`build_stock_view`).
│                       Inputs in shares; `futures_oi.volume` is contracts, multiply by the lot. Bump `VIEW_VERSION` when a
│                       rule, threshold or wording changes. Stored by tb-collector (nightly all stocks, 15 min F&O) in
│                       `stock_view` (model `StockView`) and Redis (`get_stock_view_key`); `view_signature` = "changed?"
│                       v2 (16 Dec 2026): high delivery reads as real buyers/sellers only on a clear move (half the typical
│                       daily move) and normal volume; the two largest block deals of 30 days are context lines
├── chart_patterns/     Chart structure from daily bars (pure): support/resistance zones (swing points within half an ATR),
│                       the best trendline still holding near price, Fibonacci of the last major swing, the range (stock view's
│                       rule) and its tests, double top/bottom, head and shoulders, triangles, each with the points to draw it.
│                       Thresholds in ATRs; context, not signals. Served by tb-backend `/analysis/pro/{symbol}/patterns`
├── market_events.py    Market-wide events (RBI policy, FOMC, Union Budget, elections) from market_events.json, a curated
│                       source-checked list; `india_session` = first NSE session that can react (FOMC lands after the close).
│                       Loaded into `market_event` (model `MarketEvent`) by tb-collector's sync_market_events. Add dates in the JSON
├── strategy_catalog.py Every signal strategy name: LIVE / SHADOW / RETIRED, rule, evidence; only LIVE/SHADOW subscribable,
│                       never a `measure_only` one (shadow strategies whose backtest lost: movers, OI build-up)
├── signal_alerts.py    Telegram alert text for a new BUY/SELL signal with Gemini's verdict and whether any account trades it;
│                       sent by tb-research-agent once the gatekeeper has answered (never raises)
├── models/weekly_recap.py  `WeeklyRecap`: one row per week (facts, AI wording, DRAFT -> APPROVED -> PUBLISHED). Written by
│                       tb-research-agent (`tasks/weekly_recap.py`), approved through tb-backend `/weekly-recaps`
└── telegram.py         The ONLY Telegram alert path across all services (`from tb_utils import send_telegram_alert`)
```

## Option Analytics Live Here

Payoff curves, max profit/loss, breakevens, net position greeks and margin estimation belong in
`src/tb_utils/options/` — **never** reimplemented in a service or in the frontend. Three
consumers need the identical numbers:

| Consumer | Needs it for |
|---|---|
| `tb-backend` | `POST /options/analyze-basket` powering the strategy-builder UI |
| `tb-research-agent` | EV gate; `strategy_builder` max P/L and R:R at construction |
| `tb-trade-engine` | `spread_risk_manager` exit thresholds; pre-trade margin checks |

Two rules:

- **Pure functions only.** No DB session, no Redis, no HTTP in `payoff.py` / `margin.py`. Plain
  dataclasses in and out, so they are callable from a request path, a Celery task and a backtest
  alike, and testable without infrastructure.
- **Compute server-side, never in TypeScript.** The UI calls the API. A second implementation in
  the frontend will drift from this one — the same failure that produced the
  `strategy_builder` / `resolver` keyword mismatch and the duplicated 15m/5m STC skills.

`strategy_builder.py` and `tb-trade-engine`'s `spread_risk_manager` both go through `payoff.py` /
`exit_rules.py` now. Exit percentages must be applied to `exit_basis(...)`, never to a stored
`max_profit` and never to the expiry maximum of a non-vertical structure (unreachable pre-expiry).
See `tb-ai-brain/upcoming/OPTION_STRATEGY_BUILDER_AND_MARGIN_DESIGN.md` §5A.3.

## AI gateway (`tb_utils.ai`)

`get_ai_client(redis).generate(AiPurposeEnum.X, system, user, schema, validate=..., symbol=..., signal_id=...)` asks the models
of `AI_MODELS` in order (default `openai:gpt-6-luna,gemini:gemini-3.8-flash`), up to `AI_TIMEOUT_SECONDS` (60) each. Any failure
(timeout, outage, quota, wrong key, bad JSON, or `validate` raising `AiSchemaInvalid`) asks the next. Never call a provider directly.

- **Switch models:** change `AI_MODELS`, or `AI_MODELS_<PURPOSE>` for one job. No code. A provider without a key is skipped.
- **Add a provider:** a backend class with `configured` and `ask()` in `backends.py`, a line in `BACKENDS`, and an
  `ApiProviderEnum` value in `http/providers.py` (also in `AI_PROVIDERS`). Callers do not change.
- **Add a job:** a value in `AiPurposeEnum` (32 characters at most) and its label in tb-ui `lib/ai-requests.ts`.
- **Every attempt is stored:** a readable row in `ai_call` (purpose, model, tokens, cost, error, `is_fallback`; attempts at one
  question share `call_id`) and the full redacted request and response in `external_api_request`, joined on `request_id` when
  set (history copied by the migration), else `correlation_id`. AI rows are never purged. Shown on System > AI Requests.
- **Budget:** `AI_MAX_CALLS_PER_DAY` / `AI_DAILY_BUDGET_INR` cover all models together (default: the `GEMINI_*` limits).
- `ai_unavailable(redis)` is true only when every usable model's circuit breaker is open.
- Names holding "gemini" in stored data (`gemini_gatekeeper`, `require_gemini_approval`, `GEMINI_*` skip codes) are historical.

## Schema drift

A model column with no migration behind it breaks every query that selects the model
(`column trade.unrealized_pnl does not exist`) while the tests, which run on the models, stay green.
`python scripts/check_schema_drift.py` (read-only, uses `DATABASE_URL`, exits 1 on any gap) lists the
tables and columns the models declare that the live database lacks; `tb_utils.schema_drift.find_drift`
is the library form. Run it after every deploy, and fix a gap with an Alembic migration — never by hand.

## Adding a Model

```python
# src/tb_utils/models/my_model.py
from sqlalchemy import Column, Integer, String, Date
from tb_utils.models.base import Base, PostgresUpsertMixin

class MyModel(Base, PostgresUpsertMixin):
    __tablename__ = "my_table"
    id = Column(Integer, primary_key=True)
    # ...
```

## Migration Workflow

```bash
# 1. Modify model in src/tb_utils/models/
# 2. Generate
venv/bin/alembic revision --autogenerate -m "add my_table"
# 3. Review the generated file in alembic/versions/ — always review before applying
# 4. Apply
venv/bin/alembic upgrade head
# 5. Re-install in all affected services
```

## Session Lifecycle (non-FastAPI)

```python
session = get_session_factory()()
try:
    session.commit()
except Exception:
    session.rollback()
    raise
finally:
    session.close()
```

## Hard Rules

- All services import models from here — never define models locally in a service
- Option payoff / margin / greeks maths lives in `options/` + `greeks.py` — never duplicated in a
  service or the frontend (see *Option Analytics Live Here* above)
- After every model change → generate + review + apply an Alembic migration
- Redis keys → add builders to `redis/keys.py` — never hardcode in services
- Telegram → `tb_utils/telegram.py` is the only alert path
- **Credentials** → store them on `client_account` in an `EncryptedString` column
  (`models/types.py`), never in a plain `String`, and never in the environment.
  They are encrypted at rest with `CREDENTIALS_ENCRYPTION_KEY` and masked on the
  way out by `ClientAccountResponse`: settable through the API, never readable.
  Add a new credential to `CREDENTIAL_FIELDS` in `schema/account.py` so it is
  masked and flagged — a test fails if the column is left unencrypted.

## Credential Encryption

```bash
# Generate the key (back it up outside the host — losing it loses the credentials)
venv/bin/python -c "from tb_utils.security import generate_key; print(generate_key())"
```

Set `CREDENTIALS_ENCRYPTION_KEY` in `deployment/.env`; `env_file` passes it to
every container. To rotate, put the old key in `CREDENTIALS_ENCRYPTION_KEY_PREVIOUS`
while the new one is in `CREDENTIALS_ENCRYPTION_KEY`, re-save each account, then
drop the previous key. Rows written before encryption keep working — a value that
is not a Fernet token is returned as-is.

## Git

Separate sub-repo. Commit locally → push → `ssh optiplex "cd ~/nx-trade/libs/tb-shared-lib && git pull"`.
