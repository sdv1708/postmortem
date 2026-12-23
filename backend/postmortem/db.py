from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


EVIDENCE_REF_OWNER_CHECK = """\
(CASE WHEN timeline_event_id IS NOT NULL THEN 1 ELSE 0 END) +
(CASE WHEN hypothesis_id IS NOT NULL THEN 1 ELSE 0 END) +
(CASE WHEN impact_claim_id IS NOT NULL THEN 1 ELSE 0 END) +
(CASE WHEN action_item_id IS NOT NULL THEN 1 ELSE 0 END) +
(CASE WHEN counterclaim_id IS NOT NULL THEN 1 ELSE 0 END) = 1"""
EVIDENCE_REF_ROLE_CHECK = "role IN ('supporting', 'contradicting')"
HYPOTHESIS_CHALLENGE_SEVERITY_CHECK = "severity IN ('critical', 'material', 'minor')"
# Each conclusion has one failure mechanism and may have several triggers or
# amplifiers.
CAUSAL_FACTOR_ROLE_CHECK = (
    "role IN ('failure_mechanism', 'trigger', 'amplifying_condition')"
)
ACTION_ITEM_REVIEW_STATUS_CHECK = (
    "review_status IN ('proposed', 'accepted', 'rejected', 'deferred')"
)
# Only accepted proposals can link to evidence. They require exactly one target.
ACTION_ITEM_LINK_CHECK = """\
(review_status = 'accepted' AND
 (CASE WHEN causal_factor_id IS NOT NULL THEN 1 ELSE 0 END) +
 (CASE WHEN evidence_gap_challenge_id IS NOT NULL THEN 1 ELSE 0 END) = 1)
OR
(review_status <> 'accepted' AND causal_factor_id IS NULL
 AND evidence_gap_challenge_id IS NULL)"""

# Triggers protect finalized human judgments against direct updates and deletes.
_IMMUTABLE_APPEND_ONLY_TABLES = (
    "root_cause_conclusions",
    "causal_factors",
    "conclusion_discrepancies",
    "human_assumptions",
)

_EVIDENCE_REF_INDEXES = {
    "timeline_event_id": "ix_evidence_refs_timeline_event_id",
    "hypothesis_id": "ix_evidence_refs_hypothesis_id",
    "impact_claim_id": "ix_evidence_refs_impact_claim_id",
    "action_item_id": "ix_evidence_refs_action_item_id",
    "counterclaim_id": "ix_evidence_refs_counterclaim_id",
    "artifact_id": "ix_evidence_refs_artifact_id",
}


class Base(DeclarativeBase):
    pass


def normalize_database_url(database_url: str) -> str:
    """Use psycopg 3 for Postgres URLs that omit a driver."""
    for prefix in ("postgresql+", "sqlite"):
        if database_url.startswith(prefix):
            return database_url
    if database_url.startswith("postgres://"):
        return "postgresql+psycopg://" + database_url[len("postgres://") :]
    if database_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + database_url[len("postgresql://") :]
    return database_url


def make_engine(database_url: str) -> Engine:
    url = normalize_database_url(database_url)
    if url.startswith("sqlite"):
        # Local dev: SQLite needs cross-thread access for the background executor.
        return create_engine(url, connect_args={"check_same_thread": False}, future=True)
    # Managed Postgres (Neon) autosuspends and drops idle connections; pre_ping
    # validates a pooled connection before use and recycle caps its lifetime, so a
    # request after an idle period reconnects instead of failing on a dead socket.
    return create_engine(
        url,
        future=True,
        pool_pre_ping=True,
        pool_recycle=300,
    )


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def _is_duplicate_column_error(exc: DBAPIError, dialect_name: str) -> bool:
    if dialect_name == "sqlite":
        return "duplicate column name" in str(exc.orig).lower()
    return getattr(exc.orig, "sqlstate", None) == "42701" or getattr(
        exc.orig, "pgcode", None
    ) == "42701"


def _is_duplicate_object_error(exc: DBAPIError) -> bool:
    return getattr(exc.orig, "sqlstate", None) == "42710" or getattr(
        exc.orig, "pgcode", None
    ) == "42710"


def _normalize_sql_expr(expr: str) -> str:
    return " ".join(expr.split()).lower()


def _sqlite_evidence_refs_needs_constraint_rebuild(connection) -> bool:
    checks = inspect(connection).get_check_constraints("evidence_refs")
    if not checks:
        return False
    expected = {
        _normalize_sql_expr(EVIDENCE_REF_OWNER_CHECK),
        _normalize_sql_expr(EVIDENCE_REF_ROLE_CHECK),
    }
    actual = {
        _normalize_sql_expr(check["sqltext"])
        for check in checks
        if check.get("sqltext")
    }
    return not actual.issubset(expected)


def _migrate_sqlite_evidence_refs_constraints(engine: Engine) -> None:
    """Rebuild SQLite evidence_refs when an older table-level CHECK constraint
    remains (such as the pre-counterclaim four-owner check). Preserves existing
    citations, indexes, and foreign-key references.
    """
    with engine.connect() as connection:
        if not _sqlite_evidence_refs_needs_constraint_rebuild(connection):
            return

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        prev_foreign_keys = connection.exec_driver_sql("PRAGMA foreign_keys").scalar()
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        in_tx = False
        try:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            in_tx = True
            # Re-check after acquiring the write lock in case a concurrent startup
            # already rebuilt the table.
            if not _sqlite_evidence_refs_needs_constraint_rebuild(connection):
                connection.exec_driver_sql("ROLLBACK")
                in_tx = False
                return

            existing_index_sql = [
                row[0]
                for row in connection.exec_driver_sql(
                    "SELECT sql FROM sqlite_master "
                    "WHERE type = 'index' AND tbl_name = 'evidence_refs' AND sql IS NOT NULL"
                ).fetchall()
            ]
            connection.exec_driver_sql("DROP TABLE IF EXISTS evidence_refs_new")
            connection.exec_driver_sql(
                f"""
                CREATE TABLE evidence_refs_new (
                    id VARCHAR(36) NOT NULL,
                    timeline_event_id VARCHAR(36),
                    hypothesis_id VARCHAR(36),
                    impact_claim_id VARCHAR(36),
                    action_item_id VARCHAR(36),
                    counterclaim_id VARCHAR(36),
                    role VARCHAR(16) NOT NULL DEFAULT 'supporting',
                    artifact_id VARCHAR(36) NOT NULL,
                    source_name VARCHAR(255) NOT NULL,
                    line_start INTEGER NOT NULL,
                    line_end INTEGER NOT NULL,
                    snippet TEXT NOT NULL,
                    confidence_score FLOAT NOT NULL,
                    verifier_status VARCHAR(24) NOT NULL DEFAULT 'unverified',
                    created_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT ck_evidence_refs_exactly_one_owner CHECK ({EVIDENCE_REF_OWNER_CHECK}),
                    CONSTRAINT ck_evidence_refs_allowed_role CHECK ({EVIDENCE_REF_ROLE_CHECK}),
                    FOREIGN KEY(timeline_event_id) REFERENCES timeline_events (id) ON DELETE CASCADE,
                    FOREIGN KEY(hypothesis_id) REFERENCES hypotheses (id) ON DELETE CASCADE,
                    FOREIGN KEY(impact_claim_id) REFERENCES impact_claims (id) ON DELETE CASCADE,
                    FOREIGN KEY(action_item_id) REFERENCES action_items (id) ON DELETE CASCADE,
                    FOREIGN KEY(counterclaim_id) REFERENCES counterclaims (id) ON DELETE CASCADE,
                    FOREIGN KEY(artifact_id) REFERENCES artifacts (id) ON DELETE RESTRICT
                )
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO evidence_refs_new (
                    id, timeline_event_id, hypothesis_id, impact_claim_id,
                    action_item_id, counterclaim_id, role, artifact_id,
                    source_name, line_start, line_end, snippet,
                    confidence_score, verifier_status, created_at
                )
                SELECT
                    id, timeline_event_id, hypothesis_id, impact_claim_id,
                    action_item_id, counterclaim_id,
                    COALESCE(role, 'supporting'),
                    artifact_id, source_name, line_start, line_end, snippet,
                    confidence_score,
                    COALESCE(verifier_status, 'unverified'),
                    created_at
                FROM evidence_refs
                """
            )
            connection.exec_driver_sql("DROP TABLE evidence_refs")
            connection.exec_driver_sql(
                "ALTER TABLE evidence_refs_new RENAME TO evidence_refs"
            )
            for index_sql in existing_index_sql:
                connection.exec_driver_sql(index_sql)
            for column, index in _EVIDENCE_REF_INDEXES.items():
                connection.exec_driver_sql(
                    f"CREATE INDEX IF NOT EXISTS {index} ON evidence_refs ({column})"
                )
            connection.exec_driver_sql("COMMIT")
            in_tx = False
        except Exception:
            if in_tx:
                connection.exec_driver_sql("ROLLBACK")
            raise
        finally:
            fk_state = "ON" if prev_foreign_keys else "OFF"
            connection.exec_driver_sql(f"PRAGMA foreign_keys={fk_state}")


def _ensure_evidence_ref_constraints(engine: Engine) -> None:
    if engine.dialect.name == "sqlite":
        checks = {
            "exactly_one_owner": EVIDENCE_REF_OWNER_CHECK,
            "allowed_role": EVIDENCE_REF_ROLE_CHECK,
        }
        with engine.begin() as connection:
            invalid_count = connection.scalar(
                text(
                    f"""
                    SELECT COUNT(*) FROM evidence_refs
                    WHERE NOT ({EVIDENCE_REF_OWNER_CHECK})
                       OR NOT ({EVIDENCE_REF_ROLE_CHECK})
                    """
                )
            )
            if invalid_count:
                raise RuntimeError("existing evidence_refs violate ownership or role constraints")
        _migrate_sqlite_evidence_refs_constraints(engine)
        with engine.begin() as connection:
            for name, condition in checks.items():
                for column in (
                    "timeline_event_id",
                    "hypothesis_id",
                    "impact_claim_id",
                    "action_item_id",
                    "counterclaim_id",
                    "role",
                ):
                    condition = condition.replace(column, f"NEW.{column}")
                for operation in ("INSERT", "UPDATE"):
                    # Recreate the trigger so existing databases pick up changes to
                    # the ownership check.
                    connection.execute(
                        text(f"DROP TRIGGER IF EXISTS ck_evidence_refs_{name}_{operation.lower()}")
                    )
                    connection.execute(
                        text(
                            f"""
                            CREATE TRIGGER ck_evidence_refs_{name}_{operation.lower()}
                            BEFORE {operation} ON evidence_refs
                            WHEN NOT ({condition})
                            BEGIN
                                SELECT RAISE(ABORT, 'ck_evidence_refs_{name}');
                            END
                            """
                        )
                    )
    elif engine.dialect.name == "postgresql":
        checks = {
            "ck_evidence_refs_exactly_one_owner": EVIDENCE_REF_OWNER_CHECK,
            "ck_evidence_refs_allowed_role": EVIDENCE_REF_ROLE_CHECK,
        }
        for name, condition in checks.items():
            # Replace the previous ownership constraint even when its name is
            # unchanged.
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE evidence_refs DROP CONSTRAINT IF EXISTS {name}"))
            try:
                with engine.begin() as connection:
                    connection.execute(
                        text(f"ALTER TABLE evidence_refs ADD CONSTRAINT {name} CHECK ({condition})")
                    )
            except DBAPIError as exc:
                if not _is_duplicate_object_error(exc):
                    raise


def _ensure_append_only_immutability(engine: Engine) -> None:
    """Install triggers that reject changes to finalized judgments. Recreate existing
    triggers so older databases acquire the current rules.
    """
    if engine.dialect.name == "sqlite":
        with engine.begin() as connection:
            existing = {
                row[0]
                for row in connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type = 'table'")
                )
            }
            for table in _IMMUTABLE_APPEND_ONLY_TABLES:
                if table not in existing:
                    continue
                for operation in ("UPDATE", "DELETE"):
                    trigger = f"ck_{table}_no_{operation.lower()}"
                    connection.execute(text(f"DROP TRIGGER IF EXISTS {trigger}"))
                    connection.execute(
                        text(
                            f"""
                            CREATE TRIGGER {trigger}
                            BEFORE {operation} ON {table}
                            BEGIN
                                SELECT RAISE(ABORT, '{table} are immutable');
                            END
                            """
                        )
                    )
    elif engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    CREATE OR REPLACE FUNCTION postmortem_block_mutation()
                    RETURNS trigger AS $$
                    BEGIN
                        RAISE EXCEPTION 'table % is append-only', TG_TABLE_NAME;
                    END;
                    $$ LANGUAGE plpgsql;
                    """
                )
            )
            existing_tables = set(inspect(engine).get_table_names())
            for table in _IMMUTABLE_APPEND_ONLY_TABLES:
                if table not in existing_tables:
                    continue
                trigger = f"ck_{table}_append_only"
                connection.execute(text(f"DROP TRIGGER IF EXISTS {trigger} ON {table}"))
                connection.execute(
                    text(
                        f"""
                        CREATE TRIGGER {trigger}
                        BEFORE UPDATE OR DELETE ON {table}
                        FOR EACH ROW EXECUTE FUNCTION postmortem_block_mutation()
                        """
                    )
                )


def _add_columns_if_missing(
    engine: Engine, inspector, table: str, additions: dict[str, str]
) -> None:
    """Add missing columns in separate transactions so a concurrent addition can be skipped."""
    if table not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns(table)}
    for column, ddl in additions.items():
        if column in existing:
            continue
        try:
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        except DBAPIError as exc:
            if not _is_duplicate_column_error(exc, engine.dialect.name):
                raise


def _migrate_impact_claims_to_run_level(engine: Engine, inspector) -> None:
    """Backfill each impact claim's run from its former hypothesis. Preserve claim IDs
    so existing citations remain valid.
    """
    if "impact_claims" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("impact_claims")}
    if "run_id" in columns or "hypothesis_id" not in columns:
        # Already migrated (or a fresh DB created from the current model).
        return

    if engine.dialect.name == "sqlite":
        # PRAGMA foreign_keys is connection-scoped and only effective outside a
        # transaction, so run the whole rebuild on one AUTOCOMMIT connection with
        # enforcement disabled. DROP IF EXISTS guards a re-run after a partial
        # failure (the idempotency check above otherwise re-enters this branch).
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.exec_driver_sql("DROP TABLE IF EXISTS impact_claims_new")
            connection.exec_driver_sql(
                """
                CREATE TABLE impact_claims_new (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    run_id VARCHAR(36) NOT NULL REFERENCES analysis_runs(id) ON DELETE CASCADE,
                    sequence INTEGER NOT NULL,
                    description TEXT NOT NULL,
                    assumption BOOLEAN NOT NULL DEFAULT 0,
                    support_status VARCHAR(16) NOT NULL DEFAULT 'unevaluated',
                    support_rationale TEXT,
                    created_at DATETIME NOT NULL
                )
                """
            )
            # Inner join on the former hypothesis backfills run_id; any orphaned
            # claim (its hypothesis already gone) carries no run and is dropped.
            connection.exec_driver_sql(
                """
                INSERT INTO impact_claims_new
                    (id, run_id, sequence, description, assumption,
                     support_status, support_rationale, created_at)
                SELECT ic.id, h.run_id, ic.sequence, ic.description, ic.assumption,
                       COALESCE(ic.support_status, 'unevaluated'),
                       ic.support_rationale, ic.created_at
                FROM impact_claims ic
                JOIN hypotheses h ON h.id = ic.hypothesis_id
                """
            )
            # Drop the old table, then rename the new one into its place. Renaming
            # the *new* (unreferenced) table never rewrites existing
            # evidence_refs.impact_claim_id references, so they keep resolving to
            # ``impact_claims`` and PRAGMA foreign_key_check stays clean.
            connection.exec_driver_sql("DROP TABLE impact_claims")
            connection.exec_driver_sql(
                "ALTER TABLE impact_claims_new RENAME TO impact_claims"
            )
            connection.exec_driver_sql(
                "CREATE INDEX ix_impact_claims_run_id ON impact_claims (run_id)"
            )
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    elif engine.dialect.name == "postgresql":
        with engine.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE impact_claims ADD COLUMN run_id VARCHAR(36) "
                    "REFERENCES analysis_runs(id) ON DELETE CASCADE"
                )
            )
            connection.execute(
                text(
                    """
                    UPDATE impact_claims AS ic
                    SET run_id = h.run_id
                    FROM hypotheses AS h
                    WHERE h.id = ic.hypothesis_id
                    """
                )
            )
            # Drop claims that could not be re-owned so the NOT NULL invariant can
            # be enforced without weakening it.
            connection.execute(text("DELETE FROM impact_claims WHERE run_id IS NULL"))
            connection.execute(text("ALTER TABLE impact_claims ALTER COLUMN run_id SET NOT NULL"))
            connection.execute(text("ALTER TABLE impact_claims DROP COLUMN hypothesis_id"))
            connection.execute(
                text("CREATE INDEX IF NOT EXISTS ix_impact_claims_run_id ON impact_claims (run_id)")
            )


def ensure_schema_compatibility(engine: Engine) -> None:
    """Upgrade existing tables and constraints that SQLAlchemy's create_all leaves
    untouched. Safe to run at startup on an already upgraded database.
    """
    inspector = inspect(engine)
    if "evidence_refs" not in inspector.get_table_names():
        return

    # Older runs have neither failure diagnostics, reasoning budgets, nor leases.
    _add_columns_if_missing(
        engine,
        inspector,
        "analysis_runs",
        {
            "failure_code": "VARCHAR(48)",
            "failed_substep": "VARCHAR(128)",
            "reasoning_budget": "JSON",
            "owner_id": "VARCHAR(128)",
            "lease_expires_at": "TIMESTAMP",
        },
    )

    _add_columns_if_missing(
        engine,
        inspector,
        "model_call_records",
        {"outcome": "VARCHAR(32) NOT NULL DEFAULT 'succeeded'"},
    )

    # Historical evaluations used multi-pass analysis and recorded no cost metrics.
    _add_columns_if_missing(
        engine,
        inspector,
        "evaluation_runs",
        {
            "analysis_mode": "VARCHAR(16) NOT NULL DEFAULT 'multi_pass'",
            "model_calls": "INTEGER NOT NULL DEFAULT 0",
            "total_tokens": "INTEGER NOT NULL DEFAULT 0",
            "latency_ms": "INTEGER NOT NULL DEFAULT 0",
        },
    )

    # Historical evaluations refer to scenarios. Only incident evaluations link to a
    # run.
    _add_columns_if_missing(
        engine,
        inspector,
        "evaluation_runs",
        {
            "evaluation_kind": "VARCHAR(16) NOT NULL DEFAULT 'scenario'",
            "incident_id": "VARCHAR(36)",
            "analysis_run_id": "VARCHAR(36)",
        },
    )

    _add_columns_if_missing(
        engine,
        inspector,
        "evidence_refs",
        {
            "hypothesis_id": "VARCHAR(36) REFERENCES hypotheses(id) ON DELETE CASCADE",
            "impact_claim_id": "VARCHAR(36) REFERENCES impact_claims(id) ON DELETE CASCADE",
            "action_item_id": "VARCHAR(36) REFERENCES action_items(id) ON DELETE CASCADE",
            # create_all creates the counterclaims table before this foreign key is
            # added.
            "counterclaim_id": "VARCHAR(36) REFERENCES counterclaims(id) ON DELETE CASCADE",
            "role": "VARCHAR(16) NOT NULL DEFAULT 'supporting'",
            # Existing references remain unverified until citation verification runs.
            "verifier_status": "VARCHAR(24) NOT NULL DEFAULT 'unverified'",
        },
    )
    # Existing claims remain unevaluated until the flagging stage runs.
    support_columns = {
        "support_status": "VARCHAR(16) NOT NULL DEFAULT 'unevaluated'",
        "support_rationale": "TEXT",
    }
    _add_columns_if_missing(engine, inspector, "hypotheses", support_columns)
    _add_columns_if_missing(engine, inspector, "impact_claims", support_columns)

    # All hypotheses in older databases came from the builder.
    _add_columns_if_missing(
        engine,
        inspector,
        "hypotheses",
        {"origin": "VARCHAR(16) NOT NULL DEFAULT 'initial'"},
    )

    # Preserve the builder's order. Advisory rank and rationale remain null until
    # computed.
    _add_columns_if_missing(
        engine,
        inspector,
        "hypotheses",
        {
            "advisory_rank": "INTEGER",
            "ranking_rationale": "JSON",
        },
    )

    # Only partial support and critical challenges require a qualification.
    _add_columns_if_missing(
        engine,
        inspector,
        "causal_factors",
        {
            "partial_support_acknowledgment": "TEXT",
            "critical_challenge_override": "TEXT",
        },
    )

    # Original conclusions have neither a predecessor nor a resolved discrepancy.
    _add_columns_if_missing(
        engine,
        inspector,
        "root_cause_conclusions",
        {
            "supersedes_id": (
                "VARCHAR(36) REFERENCES root_cause_conclusions(id) ON DELETE RESTRICT"
            ),
            "superseded_discrepancy_id": (
                "VARCHAR(36) REFERENCES conclusion_discrepancies(id) ON DELETE RESTRICT"
            ),
        },
    )

    # Copy support columns during the SQLite rebuild, after those columns exist.
    _migrate_impact_claims_to_run_level(engine, inspect(engine))

    # The read schema accepts current stage names. Match only legacy values on update.
    if "run_stage_events" in inspector.get_table_names():
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE run_stage_events SET stage = 'extracting_incident_facts' "
                    "WHERE stage = 'extracting_timeline_candidates'"
                )
            )
            connection.execute(
                text(
                    "UPDATE run_stage_events SET stage = 'analyzing_causal_hypotheses' "
                    "WHERE stage = 'generating_rca_hypotheses'"
                )
            )

    # Older drafts default to sufficient. Null lists are read as empty.
    _add_columns_if_missing(
        engine,
        inspector,
        "postmortems",
        {
            "evidence_sufficiency": "VARCHAR(16) NOT NULL DEFAULT 'sufficient'",
            "evidence_gaps": "JSON",
            "next_validation_steps": "JSON",
            # Historical automated drafts have no human conclusion.
            "conclusion_status": "VARCHAR(16) NOT NULL DEFAULT 'provisional'",
        },
    )

    # Existing proposals await review. The service enforces the accepted-link rule on
    # databases that predate its CHECK constraint.
    _add_columns_if_missing(
        engine,
        inspector,
        "action_items",
        {
            "review_status": "VARCHAR(16) NOT NULL DEFAULT 'proposed'",
            "decision_rationale": "TEXT",
            "decided_by_principal": "VARCHAR(255)",
            "decided_by_display": "VARCHAR(255)",
            # TIMESTAMP is portable: PostgreSQL-native, and accepted by SQLite (where
            # the model's DateTime type still governs value conversion). 'DATETIME'
            # is a SQLite-only spelling and errors on PostgreSQL.
            "decided_at": "TIMESTAMP",
            "causal_factor_id": "VARCHAR(36) REFERENCES causal_factors(id) ON DELETE SET NULL",
            "evidence_gap_challenge_id": (
                "VARCHAR(36) REFERENCES hypothesis_challenges(id) ON DELETE SET NULL"
            ),
            "evidence_gap_index": "INTEGER",
        },
    )

    with engine.begin() as connection:
        for column, index in _EVIDENCE_REF_INDEXES.items():
            connection.execute(
                text(f"CREATE INDEX IF NOT EXISTS {index} ON evidence_refs ({column})")
            )
    if "analysis_runs" in inspect(engine).get_table_names():
        with engine.begin() as connection:
            connection.execute(
                text("CREATE INDEX IF NOT EXISTS ix_analysis_runs_owner_id ON analysis_runs (owner_id)")
            )
    if "action_items" in inspect(engine).get_table_names():
        with engine.begin() as connection:
            for column, index in (
                ("causal_factor_id", "ix_action_items_causal_factor_id"),
                ("evidence_gap_challenge_id", "ix_action_items_evidence_gap_challenge_id"),
            ):
                connection.execute(
                    text(f"CREATE INDEX IF NOT EXISTS {index} ON action_items ({column})")
                )
    _ensure_evidence_ref_constraints(engine)
    _ensure_append_only_immutability(engine)
    # Replace the older run-wide unique index. Each run may have one original
    # conclusion, and each predecessor may have one successor.
    if "root_cause_conclusions" in inspect(engine).get_table_names():
        with engine.begin() as connection:
            connection.execute(
                text("DROP INDEX IF EXISTS ux_root_cause_conclusions_run_id")
            )
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_root_cause_conclusions_run_id "
                    "ON root_cause_conclusions (run_id) WHERE supersedes_id IS NULL"
                )
            )
            connection.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS "
                    "ux_root_cause_conclusions_supersedes_id "
                    "ON root_cause_conclusions (supersedes_id) WHERE supersedes_id IS NOT NULL"
                )
            )


def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
