# OpenSim Anim Tools

Python library and CLI for converting between Second Life / OpenSim `.anim` binary animation files and BVH (Biovision Hierarchy) format.

> **Status: Alpha.** `.anim → BVH` works end-to-end (library + CLI + 38 tests + validated against 22 real OpenSim `.anim` files and 42 RuthAndRoth hand poses). `bvh2anim` is a stub — see [Roadmap](#roadmap). See [ADR-001](docs/adr/ADR-001-ANIM-BVH-CONVERTER.md) for the design contract.

## Why

The SL/OpenSim `.anim` format is a compact binary encoding used for in-world animations (body, face, fingers, wings, tail — the full Bento skeleton). Despite decades of community content in this format, no reliable open-source Python converter exists.

The immediate driver is the [RuthAndRoth Hand Pose Library](https://github.com/RuthAndRoth/Extras/tree/master/HUDs/Hand%20Pose%20Library) — 42 hand pose `.anim` files by Chimera Firecaster. The longer-term goal is a general-purpose pipeline for importing and exporting SL/OpenSim animations to modern toolchains (BVH → Blender → GLB).

## Features (planned)

- **`.anim` → BVH**: Full Bento skeleton support (face, fingers, wings, tail)
- **BVH → `.anim`**: Round-trip conversion for OpenSim upload
- **Batch processing**: Convert entire directories
- **Library API**: Import and use programmatically
- **No external dependencies**: pure-Python, stdlib only

## Installation

```bash
# From source (until published to PyPI)
git clone https://github.com/increasinglyHuman/openSim-anim-tools.git
cd openSim-anim-tools
pip install -e .
```

Requires Python 3.10+.

## CLI Usage

```bash
# Single file
anim2bvh input.anim -o output.bvh
bvh2anim input.bvh -o output.anim

# Batch (directory)
anim2bvh ./anims/ -o ./bvhs/

# With options
anim2bvh input.anim --fps 30 --skeleton avatar_skeleton.xml

# Export the bundled SL Bento skeleton as JSON (ADR-002)
# — for downstream tools that need a ground-truth skeleton reference
opensim-skeleton -o linden_skeleton.json
opensim-skeleton --base-only -o linden_base.json          # 26 core bones only
opensim-skeleton --subtree mWristLeft,mWristRight -o hands.json
```

## Library Usage

```python
from opensim_anim import AnimFile, bvh_write

# Parse .anim
anim = AnimFile.from_file("Bento_HandRelax1.anim")
print(anim.joints)        # Joint names and keyframes
print(anim.duration)      # Animation duration in seconds
print(anim.priority)      # Animation priority level

# Convert to BVH
bvh_write(anim, "output.bvh", fps=30)

# Or as string
bvh_text = anim.to_bvh(fps=30)
```

### Full API reference

The example above shows the common path. For everything else, module docstrings are the authoritative reference — run `help(...)` in Python or read the source directly:

- **`opensim_anim`** — top-level: `AnimFile`, `Joint`, `RotKey`, `PosKey`, `Skeleton`, `Bone`, `bvh_write`, `to_bvh`, plus exceptions `BadFormat` and `ExtraneousData`.
- **`opensim_anim.anim_parser`** — binary I/O: `AnimFile.from_bytes` / `to_bytes` / `write` / `find_joint`, and the `Constraint` dataclass for IK metadata.
- **`opensim_anim.skeleton`** — `Skeleton.load_bundled()`, `Skeleton.load(path)`, `skel.get(name)` (resolves aliases), `skel.required_bones([names])` for subtree pruning. JSON export (ADR-002): `skel.to_dict(base_only=…, subtree=…)`, `skel.to_json(...)`, `Skeleton.from_dict(d)`. Plus `Bone` fields and `Bone.to_dict()`.
- **`opensim_anim.quat_math`** — quaternion/Euler/U16 utilities: `slerp`, `quat_to_euler_zxy`, `euler_zxy_to_quat`, `u16_to_f32`, `f32_to_u16`, `decode_rotation`, `encode_rotation`, `normalize`, `mul`, `lerp_vec3`.

Run `anim2bvh --help` for the full CLI flag list.

## Format Overview

The `.anim` binary format encodes:

- **Header**: version, priority, duration, ease in/out, loop flags, hand pose enum
- **Per joint**: name, priority, rotation keyframes (U16-quantized truncated quaternion — W reconstructed from XYZ), position keyframes (U16-quantized, ±5 m range), timestamps (U16 over duration)

Full spec and conversion strategy in [ADR-001](docs/adr/ADR-001-ANIM-BVH-CONVERTER.md).

## Skeleton Data

Includes the SL Bento skeleton definition (`avatar_skeleton.xml`) for correct bone hierarchy and rest-pose offsets in BVH output. Supports 132+ bones:

- 26 animation bones (mPelvis → mHead, arms, legs)
- 26 collision volume bones
- 46 face bones (Bento)
- 30 finger bones (Bento)
- Wings, tail, hind limbs

## Development

```bash
# Clone and set up an isolated environment
git clone https://github.com/increasinglyHuman/openSim-anim-tools.git
cd openSim-anim-tools
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Run tests (once implemented)
python -m pytest
```

### Project Layout

```
opensim_anim/
├── __init__.py          # Public API: AnimFile, bvh_write
├── anim_parser.py       # .anim binary reader/writer
├── bvh_writer.py        # BVH text output
├── skeleton.py          # avatar_skeleton.xml parser
├── quat_math.py         # Quaternion ↔ Euler, slerp
├── cli.py               # anim2bvh / bvh2anim entry points
└── data/
    └── avatar_skeleton.xml
docs/adr/
└── ADR-001-*.md         # Design decisions
tests/                   # Round-trip and fixture-based tests
```

### Contributing

This project follows the [Human-AI Codebase Standards](https://github.com/increasinglyHuman/poqpoq-world/blob/main/docs/infra/HUMAN_AI_CODEBASE_STANDARDS.md) used across the poqpoq ecosystem — spec-driven development (ADR before code), self-describing modules (structural + semantic headers), commit messages that explain *why*. Both human and AI contributions are welcome; AI co-authored work uses `Co-Authored-By:` trailers.

Before opening a PR that introduces a new subsystem, please add or update an ADR under `docs/adr/`.

## Roadmap

**Phase 1 — `.anim → BVH` (shipped):**

- [x] Project scaffold, ADR-001, skeleton data bundled
- [x] `anim_parser.py` — Firestorm parser port to Python 3 dataclasses
- [x] `skeleton.py` — `avatar_skeleton.xml` → bone tree + subtree pruning
- [x] `quat_math.py` — U16↔F32, quat decode (with correct √ W reconstruction), slerp, ZXY Euler
- [x] `bvh_writer.py` — hierarchy + motion block, uniform-fps resampling
- [x] `cli.py` — `anim2bvh` (single + batch mode)
- [x] Synthetic round-trip tests (62 passing)
- [x] Validated against 22 real OpenSim `.anim` files and 42 RuthAndRoth hand poses
- [x] **ADR-002:** JSON skeleton export (`opensim-skeleton`) with `--base-only` / `--subtree` filters and golden-fixture regression test

**Phase 2 — `BVH → .anim` (not started):**

- [ ] BVH parser (hierarchy + motion block reader)
- [ ] Euler-order-aware quat synthesis (with per-bone overrides where needed)
- [ ] `bvh2anim` CLI (currently a stub exiting with a pointer to this roadmap)
- [ ] Round-trip: `.anim → BVH → .anim` byte-near-identity for the 42 hand poses

**Phase 3 — Packaging:**

- [ ] Per-bone Euler overrides if visual validation reveals SL client quirks (see `BinBVHAnimation.cs` tail comment)
- [ ] PyPI release (0.1.0)

## Validating with real files

The built-in tests use synthetic fixtures. To validate against real hand poses without violating their license (the [RuthAndRoth Hand Pose Library](https://github.com/RuthAndRoth/Extras/tree/master/HUDs/Hand%20Pose%20Library) is under a *Non-Commercial* license and cannot be redistributed in this repo):

```bash
# Clone the corpus locally (stays out of this repo)
git clone --depth 1 https://github.com/RuthAndRoth/Extras.git /tmp/ruth_extras

# Batch-convert to BVH
anim2bvh "/tmp/ruth_extras/HUDs/Hand Pose Library/Hand Pose Libary - Animation Files/" \
         -o ./samples/handposes_bvh/ -v

# Open one in Blender: File → Import → Motion Capture (.bvh).
# The BVH imports as a new armature; inspect finger chains visually.
```

## Part of the BlackBox / poqpoq Ecosystem

This library is built to support several sister projects:

- [**BlackBox Animator**](https://github.com/increasinglyHuman/blackBoxIKStudio) — GLB animation editor with IK (imports SL/OpenSim animations for retargeting).
- [**BlackBox Avatar**](https://github.com/increasinglyHuman/Avatar) — web character creator (uses converted hand poses as layered finger animations).
- [**BlackBox Skinner**](https://github.com/increasinglyHuman/Skinner) — vertex weight painter (potential consumer for weight-transfer pipelines).
- [**poqpoq World**](https://github.com/increasinglyHuman/poqpoq-world) — AI-first metaverse (runtime consumer via Babylon.js).

The library has no runtime dependency on these projects; they consume it as a conversion utility.

## Credits

- `.anim` parser foundation: Firestorm's `anim_tool.py` by Brad Payne / Nat Goodspeed (LGPL 2.1)
- Skeleton data: `avatar_skeleton.xml` from Second Life (Linden Lab)
- Reference hand pose library: [RuthAndRoth/Extras](https://github.com/RuthAndRoth/Extras) — Chimera Firecaster et al.
- OpenSim `BinBVHAnimation.cs` — per-bone Euler order reference (OpenSimulator project)

## License

LGPL 2.1 (inherited from the Firestorm parser foundation). See [LICENSE](LICENSE).
