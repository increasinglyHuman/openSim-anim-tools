# OpenSim Anim Tools

## Project

Python library + CLI for converting between SL/OpenSim `.anim` binary animation format and BVH.

**Stack:** Python 3.10+, no external dependencies (pure stdlib + math)
**License:** LGPL 2.1 (inherited from Firestorm parser)

## Architecture

See `docs/adr/ADR-001-ANIM-BVH-CONVERTER.md` for full design.

Core modules:
- `anim_parser.py` — .anim binary reader/writer (based on Firestorm's anim_tool.py)
- `bvh_writer.py` — BVH text output with skeleton hierarchy
- `skeleton.py` — avatar_skeleton.xml parser for bone tree + offsets
- `quat_math.py` — quaternion ↔ Euler, slerp interpolation
- `cli.py` — `anim2bvh` and `bvh2anim` commands

## Key Reference Files

- Firestorm parser: `/home/p0qp0q/openSimClient/phoenix-firestorm/scripts/content_tools/anim_tool.py`
- Skeleton XML: bundled at `opensim_anim/data/avatar_skeleton.xml`
- OpenSim C# parser: `/home/p0qp0q/opensim/OpenSim/Region/Framework/Scenes/Animation/BinBVHAnimation.cs`
- Test BVH: `/home/p0qp0q/blackbox/Max/Contrib/Ai Austin/bentohandrelax/bentohandrelaxedP1.bvh`

## Development

```bash
pip install -e .
anim2bvh input.anim -o output.bvh
```

## Git

- Main branch: `main`
- Conventional commits (feat/fix/docs)
- GitHub: will be at increasinglyHuman org
