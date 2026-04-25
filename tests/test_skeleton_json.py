"""ADR-002 skeleton JSON export: round-trip, filter correctness, schema stability."""

import json
from pathlib import Path

import pytest

from opensim_anim import Skeleton


# Path to the golden fixture — committed JSON we diff against to detect
# accidental schema or data drift.
FIXTURE = Path(__file__).parent / "fixtures" / "linden_skeleton_v1.json"


@pytest.fixture(scope="module")
def skel() -> Skeleton:
    return Skeleton.load_bundled()


class TestSchemaShape:
    def test_top_level_keys(self, skel: Skeleton):
        d = skel.to_dict()
        assert set(d.keys()) == {
            "schemaVersion",
            "format",
            "source",
            "coordinateSystem",
            "bones",
        }
        assert d["schemaVersion"] == "1.0"
        assert d["format"] == "OpenSim/SL Bento Skeleton"

    def test_coordinate_system(self, skel: Skeleton):
        cs = skel.to_dict()["coordinateSystem"]
        assert cs == {
            "up": "Z",
            "forward": "X",
            "handedness": "right",
            "units": "meters",
        }

    def test_source_metadata(self, skel: Skeleton):
        src = skel.to_dict()["source"]
        assert src["file"] == "avatar_skeleton.xml"
        assert src["skeletonFormatVersion"] == "2.0"
        assert "libraryVersion" in src
        # Timestamp omitted by default for reproducibility.
        assert "exportedAt" not in src

    def test_timestamp_opt_in(self, skel: Skeleton):
        d = skel.to_dict(include_timestamp=True)
        assert "exportedAt" in d["source"]
        # Format is ISO 8601 UTC.
        assert d["source"]["exportedAt"].endswith("+00:00")

    def test_bone_shape(self, skel: Skeleton):
        b = skel.to_dict()["bones"][0]
        assert set(b.keys()) == {
            "name", "aliases", "parent", "support", "group",
            "pos", "rot", "scale", "pivot", "end",
        }


class TestRootAndCount:
    def test_full_skeleton_count(self, skel: Skeleton):
        # avatar_skeleton.xml v2.0 declares num_bones="133".
        assert len(skel.to_dict()["bones"]) == 133

    def test_root_is_pelvis_with_null_parent(self, skel: Skeleton):
        b0 = skel.to_dict()["bones"][0]
        assert b0["name"] == "mPelvis"
        assert b0["parent"] is None

    def test_pelvis_aliases(self, skel: Skeleton):
        b0 = skel.to_dict()["bones"][0]
        assert "hip" in b0["aliases"]


class TestFilterBaseOnly:
    def test_count_matches_documented(self, skel: Skeleton):
        # README says 26 animation bones — Bento "extended" set strips the
        # face / fingers / wings / tail / extra-spine extensions.
        assert len(skel.to_dict(base_only=True)["bones"]) == 26

    def test_no_extended_bones(self, skel: Skeleton):
        for b in skel.to_dict(base_only=True)["bones"]:
            assert b["support"] == "base"

    def test_parent_chain_bridged(self, skel: Skeleton):
        # mTorso's true parent is mSpine2 (extended); after base_only filter,
        # mTorso should reference mPelvis (nearest visible ancestor) instead.
        bones = skel.to_dict(base_only=True)["bones"]
        torso = next(b for b in bones if b["name"] == "mTorso")
        assert torso["parent"] == "mPelvis"

    def test_every_referenced_parent_is_present(self, skel: Skeleton):
        bones = skel.to_dict(base_only=True)["bones"]
        names = {b["name"] for b in bones}
        for b in bones:
            if b["parent"] is not None:
                assert b["parent"] in names, (
                    f"{b['name']} references absent parent {b['parent']!r}"
                )


class TestFilterSubtree:
    def test_single_root(self, skel: Skeleton):
        d = skel.to_dict(subtree=["mWristLeft"])
        bones = d["bones"]
        # 1 wrist + 5 finger chains × 3 segments each = 16
        assert len(bones) == 16
        assert bones[0]["name"] == "mWristLeft"
        # Subtree root reports parent: null even though mWristLeft has a real
        # parent (mElbowLeft) — descendants-only, ancestors NOT included.
        assert bones[0]["parent"] is None

    def test_multiple_roots(self, skel: Skeleton):
        d = skel.to_dict(subtree=["mWristLeft", "mWristRight"])
        bones = d["bones"]
        assert len(bones) == 32  # 16 each side
        names = [b["name"] for b in bones]
        assert "mWristLeft" in names
        assert "mWristRight" in names

    def test_unknown_bone_silently_skipped(self, skel: Skeleton):
        # mFakeBone doesn't exist; mWristLeft does — output has just the wrist subtree.
        d = skel.to_dict(subtree=["mFakeBone", "mWristLeft"])
        assert len(d["bones"]) == 16


class TestRoundTrip:
    def test_full_round_trip(self, skel: Skeleton):
        d = skel.to_dict()
        restored = Skeleton.from_dict(d)
        assert restored.to_dict() == d

    def test_filtered_round_trip(self, skel: Skeleton):
        d = skel.to_dict(base_only=True)
        restored = Skeleton.from_dict(d)
        # source.file changes on round-trip (input was 'avatar_skeleton.xml',
        # restored has whatever was in the JSON — same value here). Compare
        # bones and structure.
        assert restored.to_dict()["bones"] == d["bones"]
        assert restored.root.name == "mPelvis"

    def test_subtree_round_trip(self, skel: Skeleton):
        d = skel.to_dict(subtree=["mWristLeft"])
        restored = Skeleton.from_dict(d)
        assert restored.root.name == "mWristLeft"
        assert restored.root.parent is None  # no ancestors reattached

    def test_to_json_parses_back(self, skel: Skeleton):
        # to_json -> json.loads -> from_dict round-trip.
        text = skel.to_json()
        restored = Skeleton.from_dict(json.loads(text))
        assert len(list(restored.root.walk())) == 133


class TestFromDictValidation:
    def test_unsupported_schema_version_rejected(self):
        with pytest.raises(ValueError, match="schemaVersion"):
            Skeleton.from_dict({"schemaVersion": "99.0", "bones": []})

    def test_unknown_parent_rejected(self):
        with pytest.raises(ValueError, match="unknown parent"):
            Skeleton.from_dict({
                "schemaVersion": "1.0",
                "bones": [
                    {"name": "a", "parent": "ghost"},
                ],
            })

    def test_no_root_rejected(self):
        # Every bone has a parent reference — no bone is the export root.
        with pytest.raises(ValueError, match="no root bone"):
            Skeleton.from_dict({
                "schemaVersion": "1.0",
                "bones": [
                    {"name": "a", "parent": "b"},
                    {"name": "b", "parent": "a"},
                ],
            })

    def test_multiple_roots_rejected(self):
        with pytest.raises(ValueError, match="multiple root"):
            Skeleton.from_dict({
                "schemaVersion": "1.0",
                "bones": [
                    {"name": "a", "parent": None},
                    {"name": "b", "parent": None},
                ],
            })


class TestGoldenFixture:
    """Locks the bundled-skeleton export against an in-tree fixture so
    accidental schema or data drift breaks a test instead of silently
    breaking downstream consumers."""

    def test_bundled_export_matches_fixture(self, skel: Skeleton):
        if not FIXTURE.exists():
            pytest.skip(f"fixture not present at {FIXTURE} — regenerate it")
        actual = skel.to_dict()
        # libraryVersion drifts as we bump the package — exclude from compare.
        actual["source"].pop("libraryVersion", None)
        expected = json.loads(FIXTURE.read_text())
        expected["source"].pop("libraryVersion", None)
        assert actual == expected
