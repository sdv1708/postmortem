from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from postmortem.app import create_app
from postmortem.config import Settings
from postmortem.db import (
    Base,
    _is_duplicate_column_error,
    _is_duplicate_object_error,
    ensure_schema_compatibility,
    make_engine,
)


def _create_issue_6_evidence_refs_table(engine):
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE evidence_refs (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    timeline_event_id VARCHAR(36),
                    artifact_id VARCHAR(36) NOT NULL,
                    source_name VARCHAR(255) NOT NULL,
                    line_start INTEGER NOT NULL,
                    line_end INTEGER NOT NULL,
                    snippet TEXT NOT NULL,
                    confidence_score FLOAT NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )


def _insert_evidence_ref(engine, ref_id, *, role="supporting", verifier_status="unverified", **owners):
    values = {
        "id": ref_id,
        "timeline_event_id": None,
        "hypothesis_id": None,
        "impact_claim_id": None,
        "action_item_id": None,
        "counterclaim_id": None,
        "role": role,
        "verifier_status": verifier_status,
        **owners,
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO evidence_refs (
                    id, timeline_event_id, hypothesis_id, impact_claim_id,
                    action_item_id, counterclaim_id, role, verifier_status, artifact_id,
                    source_name, line_start, line_end, snippet, confidence_score,
                    created_at
                ) VALUES (
                    :id, :timeline_event_id, :hypothesis_id, :impact_claim_id,
                    :action_item_id, :counterclaim_id, :role, :verifier_status, 'artifact-id',
                    'api.log', 1, 1, 'line one', 1.0, '2026-06-01 00:00:00'
                )
                """
            ),
            values,
        )


def _assert_invalid_refs_rejected(engine):
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(engine, "zero-owner")
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "multiple-owners",
            timeline_event_id="timeline-id",
            hypothesis_id="hypothesis-id",
        )
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "invalid-role",
            timeline_event_id="timeline-id",
            role="untrusted",
        )


def test_fresh_schema_enforces_evidence_ref_invariants(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/fresh.db")
    Base.metadata.create_all(engine)

    _assert_invalid_refs_rejected(engine)
    _insert_evidence_ref(engine, "valid-ref", timeline_event_id="timeline-id")


def test_create_app_upgrades_issue_6_evidence_refs_table(tmp_path):
    database_url = f"sqlite:///{tmp_path}/issue-6.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)

    create_app(
        Settings(
            database_url=database_url,
            api_token=None,
            dev_bypass=True,
            cors_origins=(),
        )
    )

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("evidence_refs")}
    assert {
        "hypothesis_id",
        "impact_claim_id",
        "action_item_id",
        "role",
        "verifier_status",
    } <= columns
    indexes = {index["name"] for index in inspector.get_indexes("evidence_refs")}
    assert {
        "ix_evidence_refs_hypothesis_id",
        "ix_evidence_refs_impact_claim_id",
        "ix_evidence_refs_action_item_id",
    } <= indexes
    _assert_invalid_refs_rejected(engine)
    _insert_evidence_ref(engine, "valid-ref", timeline_event_id="timeline-id")


def test_create_app_adds_counterclaim_owner_to_evidence_refs(tmp_path):
    """Migrating citations adds counterclaim ownership while preserving the single-owner
    constraint.
    """
    database_url = f"sqlite:///{tmp_path}/issue-28.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("evidence_refs")}
    assert "counterclaim_id" in columns
    indexes = {index["name"] for index in inspector.get_indexes("evidence_refs")}
    assert "ix_evidence_refs_counterclaim_id" in indexes

    # A counterclaim-owned citation is now a valid single owner.
    _insert_evidence_ref(engine, "counterclaim-ref", counterclaim_id="counterclaim-id")
    # Pairing the new owner with another still violates exactly-one-owner.
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "counterclaim-plus-timeline",
            counterclaim_id="counterclaim-id",
            timeline_event_id="timeline-id",
        )
    # The pre-existing invariants still hold after the owner set grew.
    _assert_invalid_refs_rejected(engine)


def _create_four_owner_evidence_refs_table(engine, *, include_counterclaim_column: bool = False):
    """Create the pre-counterclaim four-owner evidence_refs table with its table-level
    CHECK constraints, foreign keys, and indexes.
    """
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE evidence_refs (
                    id VARCHAR(36) NOT NULL,
                    timeline_event_id VARCHAR(36),
                    hypothesis_id VARCHAR(36),
                    impact_claim_id VARCHAR(36),
                    action_item_id VARCHAR(36),
                    role VARCHAR(16) NOT NULL,
                    artifact_id VARCHAR(36) NOT NULL,
                    source_name VARCHAR(255) NOT NULL,
                    line_start INTEGER NOT NULL,
                    line_end INTEGER NOT NULL,
                    snippet TEXT NOT NULL,
                    confidence_score FLOAT NOT NULL,
                    verifier_status VARCHAR(24) NOT NULL,
                    created_at DATETIME NOT NULL,
                    PRIMARY KEY (id),
                    CONSTRAINT ck_evidence_refs_exactly_one_owner CHECK (
                        (CASE WHEN timeline_event_id IS NOT NULL THEN 1 ELSE 0 END) +
                        (CASE WHEN hypothesis_id IS NOT NULL THEN 1 ELSE 0 END) +
                        (CASE WHEN impact_claim_id IS NOT NULL THEN 1 ELSE 0 END) +
                        (CASE WHEN action_item_id IS NOT NULL THEN 1 ELSE 0 END) = 1
                    ),
                    CONSTRAINT ck_evidence_refs_allowed_role CHECK (
                        role IN ('supporting', 'contradicting')
                    ),
                    FOREIGN KEY(timeline_event_id) REFERENCES timeline_events (id) ON DELETE CASCADE,
                    FOREIGN KEY(hypothesis_id) REFERENCES hypotheses (id) ON DELETE CASCADE,
                    FOREIGN KEY(impact_claim_id) REFERENCES impact_claims (id) ON DELETE CASCADE,
                    FOREIGN KEY(action_item_id) REFERENCES action_items (id) ON DELETE CASCADE,
                    FOREIGN KEY(artifact_id) REFERENCES artifacts (id) ON DELETE RESTRICT
                )
                """
            )
        )
        for column in (
            "timeline_event_id",
            "hypothesis_id",
            "impact_claim_id",
            "action_item_id",
            "artifact_id",
        ):
            connection.execute(
                text(
                    f"CREATE INDEX ix_evidence_refs_{column} ON evidence_refs ({column})"
                )
            )
        if include_counterclaim_column:
            connection.execute(
                text(
                    "ALTER TABLE evidence_refs ADD COLUMN counterclaim_id "
                    "VARCHAR(36) REFERENCES counterclaims(id) ON DELETE CASCADE"
                )
            )
            connection.execute(
                text(
                    "CREATE INDEX ix_evidence_refs_counterclaim_id "
                    "ON evidence_refs (counterclaim_id)"
                )
            )


def test_create_app_migrates_four_owner_evidence_refs_table_check_constraint(tmp_path):
    """Upgrading a pre-counterclaim four-owner SQLite schema replaces the table-level
    CHECK constraint while preserving existing citations, indexes, and foreign keys.
    """
    database_url = f"sqlite:///{tmp_path}/four-owner-upgrade.db"
    engine = make_engine(database_url)
    _create_four_owner_evidence_refs_table(engine)

    # Seed an extra index and citations across all four legacy owners before upgrading.
    with engine.begin() as connection:
        connection.execute(
            text("CREATE INDEX ix_evidence_refs_source_name ON evidence_refs (source_name)")
        )
        legacy_rows = [
            (
                "ref-tl",
                "tl-1",
                None,
                None,
                None,
                "supporting",
                "art-1",
                "api.log",
                1,
                2,
                "timeline snippet",
                0.9,
                "verified",
                "2026-06-01 00:00:00",
            ),
            (
                "ref-hyp",
                None,
                "hyp-1",
                None,
                None,
                "contradicting",
                "art-1",
                "db.log",
                10,
                12,
                "hypothesis snippet",
                0.75,
                "verified",
                "2026-06-01 00:01:00",
            ),
            (
                "ref-imp",
                None,
                None,
                "imp-1",
                None,
                "supporting",
                "art-2",
                "gateway.log",
                5,
                5,
                "impact snippet",
                0.8,
                "unverified",
                "2026-06-01 00:02:00",
            ),
            (
                "ref-act",
                None,
                None,
                None,
                "act-1",
                "supporting",
                "art-2",
                "deploy.md",
                3,
                4,
                "action snippet",
                1.0,
                "verified",
                "2026-06-01 00:03:00",
            ),
        ]
        for row in legacy_rows:
            connection.execute(
                text(
                    """
                    INSERT INTO evidence_refs (
                        id, timeline_event_id, hypothesis_id, impact_claim_id,
                        action_item_id, role, artifact_id, source_name,
                        line_start, line_end, snippet, confidence_score,
                        verifier_status, created_at
                    ) VALUES (
                        :id, :tl, :hyp, :imp, :act, :role, :art, :src,
                        :ls, :le, :snip, :conf, :vs, :created
                    )
                    """
                ),
                {
                    "id": row[0],
                    "tl": row[1],
                    "hyp": row[2],
                    "imp": row[3],
                    "act": row[4],
                    "role": row[5],
                    "art": row[6],
                    "src": row[7],
                    "ls": row[8],
                    "le": row[9],
                    "snip": row[10],
                    "conf": row[11],
                    "vs": row[12],
                    "created": row[13],
                },
            )

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    inspector = inspect(engine)
    indexes = {index["name"] for index in inspector.get_indexes("evidence_refs")}
    assert {
        "ix_evidence_refs_timeline_event_id",
        "ix_evidence_refs_hypothesis_id",
        "ix_evidence_refs_impact_claim_id",
        "ix_evidence_refs_action_item_id",
        "ix_evidence_refs_counterclaim_id",
        "ix_evidence_refs_artifact_id",
        "ix_evidence_refs_source_name",
    } <= indexes

    fks = {
        (tuple(fk["constrained_columns"]), fk["referred_table"], fk["options"].get("ondelete"))
        for fk in inspector.get_foreign_keys("evidence_refs")
    }
    assert fks == {
        (("timeline_event_id",), "timeline_events", "CASCADE"),
        (("hypothesis_id",), "hypotheses", "CASCADE"),
        (("impact_claim_id",), "impact_claims", "CASCADE"),
        (("action_item_id",), "action_items", "CASCADE"),
        (("counterclaim_id",), "counterclaims", "CASCADE"),
        (("artifact_id",), "artifacts", "RESTRICT"),
    }

    checks = {
        check["name"]: " ".join(check["sqltext"].split()).lower()
        for check in inspector.get_check_constraints("evidence_refs")
    }
    assert "counterclaim_id" in checks["ck_evidence_refs_exactly_one_owner"]

    with engine.connect() as connection:
        preserved = connection.execute(
            text(
                """
                SELECT id, timeline_event_id, hypothesis_id, impact_claim_id,
                       action_item_id, counterclaim_id, role, artifact_id,
                       source_name, line_start, line_end, snippet,
                       confidence_score, verifier_status, created_at
                FROM evidence_refs
                ORDER BY created_at
                """
            )
        ).fetchall()
    assert preserved == [
        (
            "ref-tl",
            "tl-1",
            None,
            None,
            None,
            None,
            "supporting",
            "art-1",
            "api.log",
            1,
            2,
            "timeline snippet",
            0.9,
            "verified",
            "2026-06-01 00:00:00",
        ),
        (
            "ref-hyp",
            None,
            "hyp-1",
            None,
            None,
            None,
            "contradicting",
            "art-1",
            "db.log",
            10,
            12,
            "hypothesis snippet",
            0.75,
            "verified",
            "2026-06-01 00:01:00",
        ),
        (
            "ref-imp",
            None,
            None,
            "imp-1",
            None,
            None,
            "supporting",
            "art-2",
            "gateway.log",
            5,
            5,
            "impact snippet",
            0.8,
            "unverified",
            "2026-06-01 00:02:00",
        ),
        (
            "ref-act",
            None,
            None,
            None,
            "act-1",
            None,
            "supporting",
            "art-2",
            "deploy.md",
            3,
            4,
            "action snippet",
            1.0,
            "verified",
            "2026-06-01 00:03:00",
        ),
    ]

    # A counterclaim-only citation now passes both the table CHECK and triggers.
    _insert_evidence_ref(engine, "counterclaim-ref", counterclaim_id="counterclaim-1")

    # Double ownership and other invalid shapes remain rejected.
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "counterclaim-plus-timeline",
            counterclaim_id="counterclaim-1",
            timeline_event_id="tl-1",
        )
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "counterclaim-plus-hypothesis",
            counterclaim_id="counterclaim-1",
            hypothesis_id="hyp-1",
        )
    _assert_invalid_refs_rejected(engine)

    # Re-running compatibility on the migrated table is idempotent.
    ensure_schema_compatibility(engine)
    with engine.connect() as connection:
        count = connection.scalar(text("SELECT COUNT(*) FROM evidence_refs"))
    assert count == 5


def test_upgrade_migrates_partially_upgraded_four_owner_table_with_counterclaim_column(tmp_path):
    """A four-owner database that already received the counterclaim_id column from an
    earlier startup still gets its stale table-level CHECK constraint migrated.
    """
    database_url = f"sqlite:///{tmp_path}/four-owner-partial.db"
    engine = make_engine(database_url)
    _create_four_owner_evidence_refs_table(engine, include_counterclaim_column=True)
    _insert_evidence_ref(engine, "existing-tl-ref", timeline_event_id="tl-1")

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    _insert_evidence_ref(engine, "counterclaim-ref", counterclaim_id="cc-1")
    with pytest.raises(IntegrityError):
        _insert_evidence_ref(
            engine,
            "double-owner-ref",
            counterclaim_id="cc-1",
            hypothesis_id="hyp-1",
        )
    with engine.connect() as connection:
        ids = {
            row[0]
            for row in connection.execute(text("SELECT id FROM evidence_refs")).fetchall()
        }
    assert ids == {"existing-tl-ref", "counterclaim-ref"}


def test_deploy_ambiguity_replay_completes_on_upgraded_four_owner_schema(tmp_path):
    """Upgrading a full pre-counterclaim four-owner SQLite database preserves existing
    citations and lets the deploy-ambiguity replay complete with counterclaim citations.
    """
    from postmortem.models import EvidenceRef
    from postmortem.services.scenarios import ScenarioSeedService

    database_url = f"sqlite:///{tmp_path}/four-owner-replay.db"
    engine = make_engine(database_url)
    Base.metadata.create_all(engine)

    # Replace evidence_refs with the pre-counterclaim four-owner schema and drop
    # counterclaim tables that did not exist prior to the counterclaim release.
    with engine.begin() as connection:
        connection.execute(text("DROP TABLE evidence_refs"))
        connection.execute(text("DROP TABLE counterclaims"))
        connection.execute(text("DROP TABLE hypothesis_challenges"))
    _create_four_owner_evidence_refs_table(engine)

    # Seed valid pre-upgrade records and a timeline citation to verify preservation
    # and foreign-key integrity after the upgrade + replay.
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO workspaces (id, slug, name, created_at)
                VALUES ('ws-legacy', 'legacy', 'Legacy Workspace', '2026-06-01 00:00:00')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO incidents (id, workspace_id, title, status, created_at, updated_at)
                VALUES ('inc-legacy', 'ws-legacy', 'Legacy Incident', 'open',
                        '2026-06-01 00:00:00', '2026-06-01 00:00:00')
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO artifacts (
                    id, incident_id, source_type, source_name, body,
                    line_count, included_in_analysis_run, created_at, updated_at
                ) VALUES (
                    'art-legacy', 'inc-legacy', 'log', 'legacy.log', 'error line',
                    1, 1, '2026-06-01 00:00:00', '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO analysis_runs (
                    id, incident_id, status, pipeline_version, prompt_version,
                    model_provider, retrieval_strategy, chunking_strategy,
                    verifier_version, created_at, updated_at
                ) VALUES (
                    'run-legacy', 'inc-legacy', 'succeeded', 'mvp-0', 'none-0',
                    'none', 'deterministic-0', 'source-aware-0', 'none-0',
                    '2026-06-01 00:00:00', '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO timeline_events (
                    id, run_id, sequence, uncertain, description, created_at
                ) VALUES (
                    'tl-legacy', 'run-legacy', 1, 0, 'Legacy event', '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO evidence_refs (
                    id, timeline_event_id, hypothesis_id, impact_claim_id,
                    action_item_id, role, artifact_id, source_name,
                    line_start, line_end, snippet, confidence_score,
                    verifier_status, created_at
                ) VALUES (
                    'ref-legacy', 'tl-legacy', NULL, NULL, NULL,
                    'supporting', 'art-legacy', 'legacy.log',
                    1, 1, 'error line', 1.0, 'verified', '2026-06-01 00:00:00'
                )
                """
            )
        )
    engine.dispose()

    app = create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )
    try:
        with app.state.session_factory() as session:
            _, run = ScenarioSeedService(session).seed_and_run("deploy-ambiguity")
            session.commit()
            assert run.status == "succeeded"
            assert run.error is None

            counterclaim_refs = (
                session.query(EvidenceRef)
                .filter(EvidenceRef.counterclaim_id.is_not(None))
                .all()
            )
            assert len(counterclaim_refs) > 0
            assert all(ref.verifier_status == "verified" for ref in counterclaim_refs)

            legacy_ref = session.get(EvidenceRef, "ref-legacy")
            assert legacy_ref is not None
            assert legacy_ref.timeline_event_id == "tl-legacy"
            assert legacy_ref.snippet == "error line"

        # Foreign-key integrity stays clean across the upgraded schema + replay rows.
        with app.state.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            violations = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            assert violations == []

        # Double ownership continues to be rejected on the upgraded database.
        with pytest.raises(IntegrityError):
            _insert_evidence_ref(
                app.state.engine,
                "double-owner-after-replay",
                counterclaim_id=counterclaim_refs[0].counterclaim_id,
                timeline_event_id="tl-legacy",
            )
    finally:
        app.state.engine.dispose()


def _create_issue_7_claim_tables(engine):
    """Create legacy claim tables from before support classification."""
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE hypotheses (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    run_id VARCHAR(36) NOT NULL,
                    rank INTEGER NOT NULL,
                    title VARCHAR(255) NOT NULL,
                    summary TEXT NOT NULL,
                    assumption BOOLEAN NOT NULL,
                    review_status VARCHAR(16) NOT NULL,
                    unknowns JSON NOT NULL,
                    validation_steps JSON NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE impact_claims (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    hypothesis_id VARCHAR(36) NOT NULL,
                    sequence INTEGER NOT NULL,
                    description TEXT NOT NULL,
                    assumption BOOLEAN NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )


def test_create_app_upgrades_issue_7_claim_tables(tmp_path):
    database_url = f"sqlite:///{tmp_path}/issue-7.db"
    engine = make_engine(database_url)
    # The upgrade runs only when evidence_refs already exists.
    _create_issue_6_evidence_refs_table(engine)
    _create_issue_7_claim_tables(engine)

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    inspector = inspect(engine)
    for table in ("hypotheses", "impact_claims"):
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert {"support_status", "support_rationale"} <= columns


def test_create_app_migrates_impact_claims_to_run_level(tmp_path):
    """Migrating impact ownership to the run preserves existing claims."""
    database_url = f"sqlite:///{tmp_path}/issue-27.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)
    _create_issue_7_claim_tables(engine)

    # Seed a legacy impact claim owned by a hypothesis.
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO hypotheses (
                    id, run_id, rank, title, summary, assumption, review_status,
                    unknowns, validation_steps, created_at
                ) VALUES (
                    'hyp-1', 'run-xyz', 1, 'Cause', 'Summary', 0, 'proposed',
                    '[]', '[]', '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO impact_claims (
                    id, hypothesis_id, sequence, description, assumption, created_at
                ) VALUES (
                    'imp-1', 'hyp-1', 1, 'Users saw 500s', 0, '2026-06-01 00:00:00'
                )
                """
            )
        )

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    columns = {column["name"] for column in inspect(engine).get_columns("impact_claims")}
    # Re-owned to the run; the former hypothesis ownership column is gone.
    assert "run_id" in columns
    assert "hypothesis_id" not in columns
    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT id, run_id, description FROM impact_claims")
        ).all()
    # The impact data is preserved and its run_id is backfilled from the hypothesis.
    assert rows == [("imp-1", "run-xyz", "Users saw 500s")]


def test_impact_migration_keeps_evidence_ref_foreign_keys_valid(tmp_path):
    """Existing citations must keep pointing at the migrated impact claim."""
    database_url = f"sqlite:///{tmp_path}/issue-27-fk.db"
    engine = make_engine(database_url)
    _create_issue_7_claim_tables(engine)
    # This schema already supports citations owned by impact claims.
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE evidence_refs (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    timeline_event_id VARCHAR(36),
                    hypothesis_id VARCHAR(36),
                    impact_claim_id VARCHAR(36) REFERENCES impact_claims(id) ON DELETE CASCADE,
                    action_item_id VARCHAR(36),
                    role VARCHAR(16) NOT NULL DEFAULT 'supporting',
                    artifact_id VARCHAR(36) NOT NULL,
                    source_name VARCHAR(255) NOT NULL,
                    line_start INTEGER NOT NULL,
                    line_end INTEGER NOT NULL,
                    snippet TEXT NOT NULL,
                    confidence_score FLOAT NOT NULL,
                    verifier_status VARCHAR(24) NOT NULL DEFAULT 'unverified',
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO hypotheses (
                    id, run_id, rank, title, summary, assumption, review_status,
                    unknowns, validation_steps, created_at
                ) VALUES (
                    'hyp-1', 'run-xyz', 1, 'Cause', 'Summary', 0, 'proposed',
                    '[]', '[]', '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO impact_claims (
                    id, hypothesis_id, sequence, description, assumption, created_at
                ) VALUES (
                    'imp-1', 'hyp-1', 1, 'Users saw 500s', 0, '2026-06-01 00:00:00'
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO evidence_refs (
                    id, impact_claim_id, role, artifact_id, source_name,
                    line_start, line_end, snippet, confidence_score, verifier_status, created_at
                ) VALUES (
                    'ref-1', 'imp-1', 'supporting', 'art-1', 'api.log',
                    1, 1, 'line one', 1.0, 'verified', '2026-06-01 00:00:00'
                )
                """
            )
        )

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        # The impact-owned citation still references the rebuilt impact_claims table
        # (not a dropped legacy/temp table), so the FK integrity check is clean.
        fk_tables = {
            row[2] for row in connection.exec_driver_sql(
                "PRAGMA foreign_key_list(evidence_refs)"
            ).fetchall()
        }
        assert "impact_claims" in fk_tables
        assert "impact_claims_legacy" not in fk_tables
        assert "impact_claims_new" not in fk_tables
        # Only evidence_refs foreign keys are under test. This fixture omits the parent analysis
        # run.
        violations = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        evidence_ref_violations = [row for row in violations if row[0] == "evidence_refs"]
        assert evidence_ref_violations == []
        # The citation and its migrated, re-owned impact claim both survive.
        ref = connection.exec_driver_sql(
            "SELECT impact_claim_id FROM evidence_refs WHERE id = 'ref-1'"
        ).fetchall()
        claim = connection.exec_driver_sql(
            "SELECT run_id FROM impact_claims WHERE id = 'imp-1'"
        ).fetchall()
    assert ref == [("imp-1",)]
    assert claim == [("run-xyz",)]


def _create_legacy_run_stage_events_table(engine):
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE run_stage_events (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    run_id VARCHAR(36) NOT NULL,
                    sequence INTEGER NOT NULL,
                    stage VARCHAR(64) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    attempt INTEGER NOT NULL,
                    warning_codes JSON NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        for seq, stage in enumerate(
            [
                "normalizing_evidence",
                "extracting_timeline_candidates",
                "generating_rca_hypotheses",
                "verifying_citations",
            ],
            start=1,
        ):
            connection.execute(
                text(
                    """
                    INSERT INTO run_stage_events (
                        id, run_id, sequence, stage, status, attempt, warning_codes, created_at
                    ) VALUES (
                        :id, 'run-1', :seq, :stage, 'succeeded', 1, '[]', '2026-06-01 00:00:00'
                    )
                    """
                ),
                {"id": f"evt-{seq}", "seq": seq, "stage": stage},
            )


def test_create_app_renames_legacy_run_stage_identifiers(tmp_path):
    """Migrate persisted stage names so historical runs still validate against the API schema."""
    from postmortem.schemas import RunStageEventRead

    database_url = f"sqlite:///{tmp_path}/issue-27-stages.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)
    _create_legacy_run_stage_events_table(engine)

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        stages = [
            row[0]
            for row in connection.exec_driver_sql(
                "SELECT stage FROM run_stage_events ORDER BY sequence"
            ).fetchall()
        ]
    assert stages == [
        "normalizing_evidence",
        "extracting_incident_facts",
        "analyzing_causal_hypotheses",
        "verifying_citations",
    ]
    # The migrated values are all accepted by the API response schema.
    for seq, stage in enumerate(stages, start=1):
        RunStageEventRead.model_validate(
            {
                "id": f"evt-{seq}",
                "sequence": seq,
                "stage": stage,
                "status": "succeeded",
                "attempt": 1,
                "started_at": None,
                "completed_at": None,
                "duration_ms": None,
                "usage": None,
                "warning_codes": [],
                "error": None,
            }
        )


def _create_issue_11_postmortems_table(engine):
    """Create the legacy postmortem schema without evidence-sufficiency fields."""
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE postmortems (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    run_id VARCHAR(36) NOT NULL UNIQUE,
                    summary TEXT NOT NULL,
                    lessons_learned JSON NOT NULL,
                    composer_version VARCHAR(64) NOT NULL,
                    created_at DATETIME NOT NULL
                )
                """
            )
        )


def test_create_app_upgrades_issue_11_postmortems_table(tmp_path):
    database_url = f"sqlite:///{tmp_path}/issue-11.db"
    engine = make_engine(database_url)
    # Compatibility currently starts from the evidence_refs-era schema.
    _create_issue_6_evidence_refs_table(engine)
    _create_issue_11_postmortems_table(engine)

    create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )

    columns = {column["name"] for column in inspect(engine).get_columns("postmortems")}
    assert {
        "evidence_sufficiency",
        "evidence_gaps",
        "next_validation_steps",
        "conclusion_status",
    } <= columns


def test_schema_compatibility_rejects_existing_orphaned_evidence_ref(tmp_path):
    database_url = f"sqlite:///{tmp_path}/orphaned-ref.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO evidence_refs (
                    id, timeline_event_id, artifact_id, source_name, line_start,
                    line_end, snippet, confidence_score, created_at
                ) VALUES (
                    'orphaned-ref', NULL, 'artifact-id', 'api.log', 1, 1,
                    'line one', 1.0, '2026-06-01 00:00:00'
                )
                """
            )
        )

    with pytest.raises(RuntimeError, match="existing evidence_refs violate"):
        create_app(
            Settings(
                database_url=database_url,
                api_token=None,
                dev_bypass=True,
                cors_origins=(),
            )
        )


def test_schema_compatibility_tolerates_concurrent_column_additions(tmp_path, monkeypatch):
    engine = make_engine(f"sqlite:///{tmp_path}/concurrent-upgrade.db")
    _create_issue_6_evidence_refs_table(engine)
    barrier = Barrier(2)
    real_inspect = inspect

    def synchronized_inspect(bind):
        inspector = real_inspect(bind)
        real_get_columns = inspector.get_columns

        def get_columns(table_name):
            columns = real_get_columns(table_name)
            barrier.wait()
            return columns

        inspector.get_columns = get_columns
        return inspector

    monkeypatch.setattr("postmortem.db.inspect", synchronized_inspect)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(ensure_schema_compatibility, engine) for _ in range(2)]
        for future in futures:
            future.result()


def test_duplicate_column_classifier_recognizes_postgres_sqlstate():
    class DuplicateColumnError(Exception):
        sqlstate = "42701"

    exc = DBAPIError("", {}, DuplicateColumnError())

    assert _is_duplicate_column_error(exc, "postgresql") is True


def test_duplicate_object_classifier_recognizes_postgres_sqlstate():
    class DuplicateObjectError(Exception):
        sqlstate = "42710"

    exc = DBAPIError("", {}, DuplicateObjectError())

    assert _is_duplicate_object_error(exc) is True


def _fresh_compat_engine(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/conclusion.db")
    Base.metadata.create_all(engine)
    ensure_schema_compatibility(engine)
    return engine


def test_conclusion_tables_and_immutability_triggers_are_created(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    tables = set(inspect(engine).get_table_names())
    assert {"root_cause_conclusions", "causal_factors"} <= tables

    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }
    assert {
        "ck_root_cause_conclusions_no_update",
        "ck_root_cause_conclusions_no_delete",
        "ck_causal_factors_no_update",
        "ck_causal_factors_no_delete",
    } <= triggers


def test_conclusion_discrepancy_table_and_immutability_triggers_are_created(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    assert "conclusion_discrepancies" in set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }
    assert {
        "ck_conclusion_discrepancies_no_update",
        "ck_conclusion_discrepancies_no_delete",
    } <= triggers


def test_conclusion_discrepancy_row_rejects_update_and_delete(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO conclusion_discrepancies
                    (id, conclusion_id, run_id, explanation, raised_by_principal, created_at)
                VALUES ('d1', 'c1', 'r1', 'original', 'reviewer-1', '2026-06-19 00:00:00')
                """
            )
        )
    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE conclusion_discrepancies SET explanation = 'edited' WHERE id = 'd1'")
            )
    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM conclusion_discrepancies WHERE id = 'd1'"))
    with engine.connect() as connection:
        explanation = connection.scalar(
            text("SELECT explanation FROM conclusion_discrepancies WHERE id = 'd1'")
        )
    assert explanation == "original"


def test_finalized_conclusion_row_rejects_update_and_delete(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    # Foreign keys are not enforced by default on SQLite, so a bare row is enough
    # to exercise the immutability triggers without seeding a full run.
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO root_cause_conclusions
                    (id, run_id, summary, finalized_by_principal, finalized_at, created_at)
                VALUES ('c1', 'r1', 'original', 'reviewer-1',
                        '2026-06-18 00:00:00', '2026-06-18 00:00:00')
                """
            )
        )

    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE root_cause_conclusions SET summary = 'edited' WHERE id = 'c1'")
            )

    with pytest.raises(DBAPIError):
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM root_cause_conclusions WHERE id = 'c1'"))

    # The row is preserved unchanged after the blocked mutations.
    with engine.connect() as connection:
        summary = connection.scalar(
            text("SELECT summary FROM root_cause_conclusions WHERE id = 'c1'")
        )
    assert summary == "original"


def test_one_conclusion_per_run_is_enforced_at_db_level(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO root_cause_conclusions
                    (id, run_id, summary, finalized_by_principal, finalized_at, created_at)
                VALUES ('c1', 'shared-run', 'first', 'reviewer-1',
                        '2026-06-18 00:00:00', '2026-06-18 00:00:00')
                """
            )
        )
    # A unique index prevents concurrent requests from finalizing two original conclusions.
    with pytest.raises((IntegrityError, DBAPIError)):
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO root_cause_conclusions
                        (id, run_id, summary, finalized_by_principal, finalized_at, created_at)
                    VALUES ('c2', 'shared-run', 'racing', 'reviewer-2',
                            '2026-06-18 00:00:01', '2026-06-18 00:00:01')
                    """
                )
            )


def test_idempotent_compatibility_reruns_keep_immutability_triggers(tmp_path):
    engine = _fresh_compat_engine(tmp_path)
    # Re-running the compatibility pass drops and recreates the triggers without error.
    ensure_schema_compatibility(engine)
    with engine.connect() as connection:
        triggers = {
            row[0]
            for row in connection.execute(
                text("SELECT name FROM sqlite_master WHERE type = 'trigger'")
            )
        }
    assert "ck_causal_factors_no_delete" in triggers


def test_create_app_migrates_legacy_model_call_records_outcome_column(tmp_path):
    database_url = f"sqlite:///{tmp_path}/legacy-model-call-records.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE model_call_records (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    run_id VARCHAR(36) NOT NULL,
                    sequence INTEGER NOT NULL,
                    role VARCHAR(32) NOT NULL,
                    substep VARCHAR(128) NOT NULL,
                    prompt_version VARCHAR(64) NOT NULL,
                    schema_version VARCHAR(64) NOT NULL,
                    model_identity VARCHAR(128) NOT NULL,
                    input_hash VARCHAR(64),
                    output_hash VARCHAR(64),
                    usage JSON,
                    structured_output JSON,
                    retrieval_trace_id VARCHAR(36),
                    created_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO model_call_records (
                    id, run_id, sequence, role, substep,
                    prompt_version, schema_version, model_identity, created_at
                ) VALUES (
                    'mcr-1', 'run-1', 1, 'builder', 'generate',
                    'rca-5', 'rca-output-1', 'fake-model', '2026-06-18 00:00:00'
                )
                """
            )
        )

    app = create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )
    try:
        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns("model_call_records")
        }
        assert "outcome" in columns
        assert columns["outcome"]["nullable"] is False

        with engine.connect() as connection:
            outcome = connection.scalar(
                text("SELECT outcome FROM model_call_records WHERE id = 'mcr-1'")
            )
        assert outcome == "succeeded"

        # Migration is idempotent across repeated startup checks.
        ensure_schema_compatibility(engine)
    finally:
        app.state.engine.dispose()
        engine.dispose()


def test_create_app_migrates_legacy_analysis_runs_ownership_and_lease_columns(tmp_path):
    database_url = f"sqlite:///{tmp_path}/legacy-analysis-runs-lease.db"
    engine = make_engine(database_url)
    _create_issue_6_evidence_refs_table(engine)
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE analysis_runs (
                    id VARCHAR(36) NOT NULL PRIMARY KEY,
                    incident_id VARCHAR(36) NOT NULL,
                    status VARCHAR(16) NOT NULL,
                    error TEXT,
                    failure_code VARCHAR(48),
                    failed_substep VARCHAR(128),
                    pipeline_version VARCHAR(64) NOT NULL,
                    prompt_version VARCHAR(64) NOT NULL,
                    model_provider VARCHAR(64) NOT NULL,
                    retrieval_strategy VARCHAR(64) NOT NULL,
                    chunking_strategy VARCHAR(64) NOT NULL,
                    verifier_version VARCHAR(64) NOT NULL,
                    reasoning_budget JSON,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    started_at DATETIME,
                    completed_at DATETIME
                )
                """
            )
        )

    app = create_app(
        Settings(database_url=database_url, api_token=None, dev_bypass=True, cors_origins=())
    )
    try:
        columns = {
            column["name"] for column in inspect(engine).get_columns("analysis_runs")
        }
        assert {"owner_id", "lease_expires_at"} <= columns
        indexes = {index["name"] for index in inspect(engine).get_indexes("analysis_runs")}
        assert "ix_analysis_runs_owner_id" in indexes
        ensure_schema_compatibility(engine)
    finally:
        app.state.engine.dispose()
        engine.dispose()
