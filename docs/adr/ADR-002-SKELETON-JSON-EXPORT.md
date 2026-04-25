# ADR-002: JSON Export of Bento Skeleton

**Status:** Accepted (implemented 2026-04-24)
**Date:** 2026-04-24
**Author:** Allen Partridge / Claude (BlackBox IK Animator team)
**Relates to:** ADR-001 (.anim ↔ BVH Converter), BlackBoxIKAnimator ADR-009/010 (finger retargeting)

## Context

[BlackBox IK Animator](https://github.com/increasinglyHuman/blackBoxIKAnimator) retargets animations onto OpenSim/SL avatars (Ruth2, Roth2). Two recent ADRs in that repo (009, 010) traced finger artifacts to bind-pose mismatches between source skeletons (Mixamo, VRM) and the canonical Linden skeleton — and to fragile DAE→Blender→GLB exports that subtly mutate bone offsets and rotations along the way.

The Animator currently has no authoritative reference for the canonical Linden skeleton. It infers structure from whichever GLB the user loaded, which may itself be off (per ADR-010, the `Ruth2v4Dev_PartialLindenSkeleton.glb` model has missing intermediate spine bones and a ~0.27 scale mismatch).

This library already parses `avatar_skeleton.xml` into a structured tree (`opensim_anim.skeleton.Skeleton`) for BVH writing. Exposing that tree as a stable JSON document would give the Animator (and any other downstream tool) a ground-truth skeleton reference to compare against, validate imports against, and use as fixture data in regression tests.

### Immediate Use Cases

1. **Bind-pose validation:** Animator compares loaded GLB's bone positions/rotations against canonical JSON. Flags drift > threshold.
2. **Regression harness:** Animator retargets Mixamo finger animations to OpenSim, diffs result against known-good Bento hand poses (Fist, Natural, etc.) using JSON-defined bone axes.
3. **Skeleton scaffolding:** Animator's auto-rig pipeline (`StandardArmatureFactory` → planned `LindenArmatureFactory`) builds the Linden skeleton from canonical data instead of importing a foreign GLB.
4. **Cross-language parity:** Three.js, Babylon.js, and any web tool can consume the JSON without running Python or parsing XML.

## Decision

Add a JSON serializer to `opensim_anim.skeleton.Skeleton` and a CLI surface to emit it.

## Proposed Schema

```json
{
  "schemaVersion": "1.0",
  "format": "OpenSim/SL Bento Skeleton",
  "source": {
    "file": "avatar_skeleton.xml",
    "viewerVersion": "Firestorm v2.0",
    "exportedAt": "2026-04-24T00:00:00Z",
    "libraryVersion": "opensim-anim-tools 0.x.y"
  },
  "coordinateSystem": {
    "up": "Z",
    "forward": "X",
    "handedness": "right",
    "units": "meters"
  },
  "bones": [
    {
      "name": "mPelvis",
      "aliases": ["hip"],
      "parent": null,
      "support": "base",
      "group": "",
      "pos":   [0.0, 0.0, 1.067],
      "rot":   [0.0, 0.0, 0.0],
      "scale": [1.0, 1.0, 1.0],
      "pivot": [0.0, 0.0, 0.0],
      "end":   [0.0, 0.0, 0.084]
    },
    {
      "name": "mHandThumb1Left",
      "aliases": [],
      "parent": "mWristLeft",
      "support": "extended",
      "group": "Extended",
      "pos":   [-0.030, 0.040, -0.025],
      "rot":   [0.0, 0.0, 0.0],
      "scale": [1.0, 1.0, 1.0],
      "pivot": [0.0, 0.0, 0.0],
      "end":   [0.0, 0.025, 0.0]
    }
  ]
}
```

Notes on schema choices:

- **Flat bone array, not nested tree** — flat lists are trivially diffable, indexable, and match how Three.js / Babylon.js consume bones internally. Parent linkage by name is sufficient; consumers reconstruct the tree if they need it.
- **`parent: null`** for the root, not `""` or omission — explicit signal a parser can branch on.
- **`support` field preserved** (`"base"` vs `"extended"`) — lets the Animator filter Bento extensions (face, wings, tail) when targeting non-Bento viewers.
- **`group` field preserved** — preserves the LL grouping (hand vs body vs face) for filtering.
- **`pos`, `rot`, `scale`, `pivot`, `end` as 3-tuples** — already 1:1 with the existing `Bone` dataclass. No data loss.
- **Rotations in radians** (matching the dataclass) — note this in schema; consumers convert to degrees if displaying.

## API

### Library

```python
from opensim_anim import Skeleton

skel = Skeleton.load_bundled()

# To dict (for piping into json.dump or further processing)
d = skel.to_dict()

# To JSON string
json_str = skel.to_json(indent=2)

# Round-trip (validation)
restored = Skeleton.from_dict(d)
```

### CLI

```bash
# Emit canonical bundled skeleton
opensim-skeleton --json -o linden_skeleton.json

# Emit from a custom XML
opensim-skeleton avatar_skeleton.xml --json -o custom.json

# Filter to base bones only (exclude Bento extensions)
opensim-skeleton --json --base-only -o linden_base.json

# Filter to specific subtree (e.g., hands only)
opensim-skeleton --json --subtree mWristLeft,mWristRight -o hands.json
```

The `--subtree` flag is particularly useful for the Animator's finger regression harness — exporting just the `mWristLeft`/`mWristRight` subtrees gives a compact ~30-bone JSON for hand-only validation.

## Implementation Sketch

`opensim_anim/skeleton.py`:

```python
@dataclass(slots=True, eq=False)
class Bone:
    # ... existing fields ...

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "aliases": list(self.aliases),
            "parent": self.parent.name if self.parent else None,
            "support": self.support,
            "group": self.group,
            "pos": list(self.pos),
            "rot": list(self.rot),
            "scale": list(self.scale),
            "pivot": list(self.pivot),
            "end": list(self.end),
        }


class Skeleton:
    SCHEMA_VERSION = "1.0"

    def to_dict(self, *, base_only: bool = False, subtree: list[str] | None = None) -> dict:
        bones = list(self._iter_filtered(base_only=base_only, subtree=subtree))
        return {
            "schemaVersion": self.SCHEMA_VERSION,
            "format": "OpenSim/SL Bento Skeleton",
            "source": self._source_metadata(),
            "coordinateSystem": {
                "up": "Z", "forward": "X",
                "handedness": "right", "units": "meters",
            },
            "bones": [b.to_dict() for b in bones],
        }

    def to_json(self, *, indent: int | None = 2, **kwargs) -> str:
        import json
        return json.dumps(self.to_dict(**kwargs), indent=indent)

    @classmethod
    def from_dict(cls, d: dict) -> "Skeleton":
        # Reverse of to_dict — validates schemaVersion, rebuilds bone tree
        ...
```

`opensim_anim/cli.py` — add `opensim-skeleton` entry point in `pyproject.toml`.

## Tests

- Round-trip equivalence: `Skeleton.from_dict(skel.to_dict())` produces a tree with identical bones (sans Python object identity).
- Schema stability: golden-file test against checked-in `tests/fixtures/linden_skeleton_v1.json`.
- Filter correctness: `base_only=True` excludes all `support == "extended"` bones; `subtree=["mWristLeft"]` includes only that subtree plus root chain (or just that subtree — TBD).

## Resolved Decisions (Implementation Notes)

1. **Subtree semantics:** Descendants-only — `--subtree mWristLeft` exports the wrist + finger subtree, no spine ancestors. Consumers wanting context pass multiple roots: `--subtree mPelvis,mWristLeft`. The pre-existing `Skeleton.required_bones()` (which DOES include ancestors back to root) is unchanged and remains the BVH writer's helper.
2. **`source.file`:** Basename only (no filesystem path leak in portable artifacts).
3. **`exportedAt`:** Omitted by default; opt-in via `--include-timestamp`. Reproducible-build friendly.
4. **Schema metadata field:** `viewerVersion` from the original draft was renamed to `skeletonFormatVersion` and read from the XML's `<linden_skeleton version="X.Y">` attribute — more accurate than guessing the viewer source.
5. **Filter parent bridging:** When filters exclude intermediate bones (e.g. `--base-only` drops Bento spine bones), each surviving bone's `parent` field is rewritten to its nearest *visible* ancestor. Parent chain stays self-consistent in the output regardless of filter combinations.

## Effort Estimate

Library: ~1 hour (small, self-contained, no new dependencies).
CLI: ~30 minutes (parallel to existing `anim2bvh`/`bvh2anim` entry points).
Tests: ~1 hour (round-trip + golden + filter cases).
**Total: ~2.5 hours.**

## Consumer Tracking

Once shipped, BlackBox IK Animator will consume this via:
- A bundled fixture: `public/data/linden_skeleton.json` (committed)
- A regression test fixture: `tests/fixtures/linden_skeleton.json`
- Optionally, a runtime fetch from a CDN'd URL (low priority; bundling is fine)

When the schema changes (v1.0 → v1.1), Animator will pin to a specific version in its fixture; major version bumps are coordinated cross-repo.
