# ADR-001: .anim ↔ BVH Converter Architecture

**Status:** Accepted
**Date:** 2026-04-22
**Author:** Allen Partridge

## Context

The BlackBox creative suite (Avatar, Animator, World) needs to work with Second Life / OpenSim hand pose animations and other Bento bone animations. The primary source is the [RuthAndRoth/Extras Hand Pose Library](https://github.com/RuthAndRoth/Extras/tree/master/HUDs/Hand%20Pose%20Library) — 14 hand poses (42 `.anim` files) by Chimera Firecaster, plus community animations in `.anim` format.

The `.anim` format is SL's internal binary animation format. Our tools consume BVH (for retargeting in Animator) and GLB (for runtime in Avatar/World via Babylon.js). No reliable open-source Python converter exists.

### Immediate Need

Convert 42 hand pose `.anim` files → BVH → animation-only GLBs for the BlackBox Avatar hand pose system (layered finger-only animations on top of Mixamo body idles).

### Longer-Term Value

- Import any SL/OpenSim animation into the BlackBox pipeline
- Export animations from Animator back to `.anim` for OpenSim upload
- Batch processing for asset migration from OAR archives

## Decision

Build a standalone Python library + CLI for bidirectional `.anim` ↔ BVH conversion.

## Architecture

### Module Breakdown

```
opensim_anim/
├── __init__.py          # Public API: AnimFile, bvh_write
├── anim_parser.py       # .anim binary parser (from Firestorm anim_tool.py)
├── bvh_writer.py        # BVH text output with skeleton hierarchy
├── skeleton.py          # avatar_skeleton.xml parser → bone tree
├── quat_math.py         # Quaternion ↔ Euler, slerp interpolation
├── cli.py               # argparse entry points
└── data/
    └── avatar_skeleton.xml  # SL Bento skeleton definition (132+ bones)
```

### Core Data Flow

```
.anim binary
    → AnimFile (dataclass: header, joints[], keyframes[])
        → skeleton.py resolves bone hierarchy + rest-pose offsets
            → quat_math.py converts quaternions → Euler angles
                → bvh_writer.py outputs BVH text (uniform fps, resampled)
```

### `.anim` Binary Format (from SL Wiki)

```
Header:
  version       U16
  sub_version   U16
  priority      S32
  duration      F32
  emote_name    null-terminated string
  loop_in       F32
  loop_out      F32
  loop          S32
  ease_in       F32
  ease_out      F32
  hand_pose     U32
  num_joints    U32

Per Joint:
  name          null-terminated string
  priority      S32
  num_rot_keys  S32
  rot_keys[]    time(U16) + x(U16) + y(U16) + z(U16)
  num_pos_keys  S32
  pos_keys[]    time(U16) + x(U16) + y(U16) + z(U16)

Encoding:
  Rotations: U16 → [-1.0, +1.0], truncated quaternion (x,y,z), W = sqrt(1-x²-y²-z²)
  Positions: U16 → [-5.0m, +5.0m]
  Time:      U16 → [0, duration]
```

### BVH Output Strategy

- **Hierarchy**: Built from `avatar_skeleton.xml` bone tree, filtered to only include bones present in the `.anim` file (plus required ancestors to maintain chain)
- **Rest-pose offsets**: `pos` attribute from `avatar_skeleton.xml` (in meters)
- **Channel order**: `Zrotation Xrotation Yrotation` (SL convention — see OpenSim's `BinBVHAnimation.cs` for per-bone axis mapping)
- **Frame rate**: Default 30fps, configurable. Keyframes resampled via slerp (rotation) and lerp (position) from arbitrary `.anim` timestamps to uniform intervals
- **Euler conversion**: Quaternion → ZXY Euler (matches SL's BVH import expectations)

### Key Implementation Notes

1. **Firestorm's `anim_tool.py`** (`phoenix-firestorm/scripts/content_tools/anim_tool.py`) is the parser foundation. Needs Python 3 fixes:
   - `"\000"` → `b"\000"` for binary string splitting
   - `StringIO` → `BytesIO` for binary reads
   - Add type hints and dataclass wrappers

2. **OpenSim's `BinBVHAnimation.cs`** has per-bone rotation order mappings (commented out at bottom of file) — reference for correct Euler decomposition per bone.

3. **Skeleton filtering**: Hand pose `.anim` files only contain ~30 finger joints. The BVH hierarchy must still include parent chain (mPelvis → mTorso → ... → mWristLeft → mHandIndex1Left) but can zero-out non-animated bones.

4. **Round-trip fidelity**: `.anim` uses U16 quantized values. BVH uses decimal text. Round-trip will have quantization noise (~0.003° rotation). Acceptable for hand poses.

## Reference Files (Local)

| Resource | Path |
|----------|------|
| Firestorm anim_tool.py | `/home/p0qp0q/openSimClient/phoenix-firestorm/scripts/content_tools/anim_tool.py` |
| avatar_skeleton.xml | `/home/p0qp0q/openSimClient/phoenix-firestorm/indra/newview/character/avatar_skeleton.xml` |
| OpenSim BinBVHAnimation.cs | `/home/p0qp0q/opensim/OpenSim/Region/Framework/Scenes/Animation/BinBVHAnimation.cs` |
| Hand pose .anim files | Download from [RuthAndRoth/Extras](https://github.com/RuthAndRoth/Extras/tree/master/HUDs/Hand%20Pose%20Library) |
| bentohandrelaxedP1.bvh | `/home/p0qp0q/blackbox/Max/Contrib/Ai Austin/bentohandrelax/bentohandrelaxedP1.bvh` |

## Test Strategy

1. **Round-trip**: `.anim` → BVH → `.anim` — compare keyframe values within quantization tolerance
2. **Visual validation**: Load output BVH in Blender with Ruth2 skeleton, confirm hand poses look correct
3. **Reference comparison**: Convert `bentohandrelaxedP1.bvh` → `.anim` → BVH, compare with original BVH
4. **Integration**: Load converted BVH in Animator, retarget to Ruth2, verify fingers pose correctly

## Consumers

- **BlackBox Avatar**: Hand pose GLBs (BVH → Blender → GLB pipeline, or direct BVH → Babylon.js)
- **BlackBox Animator**: Import SL animations for retargeting
- **Asset migration**: Bulk convert OAR-extracted animations
- **Community**: Standalone tool for SL/OpenSim creators

## Alternatives Considered

| Option | Verdict |
|--------|---------|
| dreamflyer/anim-to-bvh (web) | Works but TypeScript/browser-only, no batch CLI, no round-trip |
| Blender pose library export | Requires manual per-pose work, doesn't scale |
| Avastar/Bento Buddy (commercial) | Closed source, paid, not embeddable in pipeline |
| Skip conversion, use .blend file directly | Only covers the 14 Chimera poses, not general-purpose |
