"""Unit tests for RCA prompt rendering with full and chunk-filtered evidence."""

from __future__ import annotations

from dataclasses import dataclass

from postmortem.rca import build_rca_prompt
from postmortem.retrieval import RetrievedChunk


@dataclass(frozen=True)
class _FakeArtifact:
    id: str
    source_type: str
    source_name: str
    body: str


def _numbered_body(count: int, prefix: str = "line") -> str:
    return "\n".join(f"{prefix}-{i:03d}" for i in range(1, count + 1))


def test_build_rca_prompt_renders_full_artifacts_when_chunks_none_or_empty():
    a1 = _FakeArtifact("a1", "logs", "api.log", "first\nsecond")
    a2 = _FakeArtifact("a2", "incident_notes", "notes.md", "alpha\nbeta")

    _, user_none = build_rca_prompt([a1, a2], [])
    _, user_empty = build_rca_prompt([a1, a2], [], chunks=())

    assert user_none == user_empty
    assert "### Artifact a1 — api.log (logs)\n1: first\n2: second" in user_none
    assert "### Artifact a2 — notes.md (incident_notes)\n1: alpha\n2: beta" in user_none


def test_build_rca_prompt_renders_only_selected_contiguous_range_with_line_numbers():
    artifact = _FakeArtifact("art-1", "logs", "api.log", _numbered_body(100))
    chunks = [
        RetrievedChunk(
            chunk_id="c1",
            artifact_id="art-1",
            sequence=1,
            line_start=1,
            line_end=40,
        ),
        RetrievedChunk(
            chunk_id="c2",
            artifact_id="art-1",
            sequence=2,
            line_start=35,
            line_end=74,
        ),
    ]

    _, user = build_rca_prompt([artifact], [], chunks=chunks)

    assert "1: line-001" in user
    assert "40: line-040" in user
    assert "74: line-074" in user
    assert "75: line-075" not in user
    assert "line-090" not in user
    assert "\n...\n" not in user


def test_build_rca_prompt_merges_adjacent_and_separates_disjoint_ranges():
    artifact = _FakeArtifact("art-1", "logs", "api.log", _numbered_body(100))
    chunks = [
        # Out of order, plus adjacent (1..5 and 6..10) and overlapping (58..65 and 62..74).
        RetrievedChunk("c3", "art-1", 3, 62, 74),
        RetrievedChunk("c1", "art-1", 1, 1, 5),
        RetrievedChunk("c2", "art-1", 2, 6, 10),
        RetrievedChunk("c4", "art-1", 4, 58, 65),
    ]

    _, user = build_rca_prompt([artifact], [], chunks=chunks)

    expected_block = (
        "### Artifact art-1 — api.log (logs)\n"
        + "\n".join(f"{i}: line-{i:03d}" for i in range(1, 11))
        + "\n...\n"
        + "\n".join(f"{i}: line-{i:03d}" for i in range(58, 75))
    )
    assert expected_block in user
    assert "line-011" not in user
    assert "line-057" not in user
    assert "line-075" not in user
    assert "line-090" not in user


def test_build_rca_prompt_clamps_ranges_skips_unselected_artifacts_and_preserves_chunk_order():
    first = _FakeArtifact("art-1", "logs", "first.log", _numbered_body(10, "first"))
    unselected = _FakeArtifact("art-2", "logs", "unselected.log", "secret-unselected")
    third = _FakeArtifact("art-3", "deploy_notes", "deploy.md", _numbered_body(10, "deploy"))

    chunks = [
        # art-3 appears first in chunk order, with out-of-bounds endpoints clamped to [1, 10].
        RetrievedChunk("c1", "art-3", 1, 8, 50),
        RetrievedChunk("c2", "art-1", 2, 0, 3),
        # Invalid/out-of-bounds chunks should not crash or leak.
        RetrievedChunk("c3", "art-1", 3, 15, 20),
        RetrievedChunk("c4", "art-1", 4, 7, 5),
        RetrievedChunk("c5", "missing-art", 5, 1, 5),
    ]

    _, user = build_rca_prompt([first, unselected, third], [], chunks=chunks)

    assert "unselected.log" not in user
    assert "secret-unselected" not in user
    assert "missing-art" not in user
    assert "8: deploy-008\n9: deploy-009\n10: deploy-010" in user
    assert "1: first-001\n2: first-002\n3: first-003" in user
    assert "first-004" not in user
    assert user.index("### Artifact art-3") < user.index("### Artifact art-1")
