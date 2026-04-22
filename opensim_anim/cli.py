"""
cli — entry points for the anim2bvh and bvh2anim console scripts.

Depends on: anim_parser, bvh_writer, skeleton
Depended on by: pyproject.toml [project.scripts]

Both commands accept either a single file or a directory (batch mode). In
batch mode, input files are converted in parallel directory layout under the
output path. bvh2anim is a scaffold — see Roadmap in README.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable, List

from opensim_anim.anim_parser import AnimFile, BadFormat
from opensim_anim.bvh_writer import bvh_write
from opensim_anim.skeleton import Skeleton


# -----------------------------------------------------------------------------
# File discovery helpers
# -----------------------------------------------------------------------------

def _iter_inputs(input_path: Path, suffix: str) -> Iterable[Path]:
    """Yield every file with the given suffix under `input_path`.

    If `input_path` is a file, yield it directly (suffix check is skipped
    so users can override names). If it's a directory, yield every file
    matching `suffix` recursively.
    """
    if input_path.is_file():
        yield input_path
        return
    if input_path.is_dir():
        yield from sorted(input_path.rglob(f"*{suffix}"))
        return
    raise FileNotFoundError(f"input path not found: {input_path}")


def _resolve_output(
    input_file: Path,
    input_root: Path,
    output_arg: Path | None,
    new_suffix: str,
) -> Path:
    """Pick the output path for a single input file.

    Single-file mode: `output_arg` is the final path (or input with new
    suffix if unspecified).
    Batch mode: `output_arg` is a directory; mirror the input's subpath
    under it, swapping the suffix.
    """
    if input_root.is_file():
        if output_arg is None:
            return input_file.with_suffix(new_suffix)
        return output_arg
    # Batch mode — output_arg must be a directory.
    out_dir = output_arg or (input_root.parent / f"{input_root.name}_{new_suffix.lstrip('.')}")
    rel = input_file.relative_to(input_root)
    return out_dir / rel.with_suffix(new_suffix)


# -----------------------------------------------------------------------------
# anim2bvh
# -----------------------------------------------------------------------------

def anim2bvh(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="anim2bvh",
        description="Convert SL/OpenSim .anim binary animations to BVH text.",
    )
    parser.add_argument("input", type=Path, help="input .anim file or directory")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output file (single mode) or directory (batch mode). "
        "Default: same path with .bvh suffix.",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=30,
        help="output frame rate (default: 30)",
    )
    parser.add_argument(
        "--skeleton",
        type=Path,
        help="path to avatar_skeleton.xml (default: bundled Bento skeleton)",
    )
    parser.add_argument(
        "--no-prune",
        action="store_true",
        help="emit the full 133-bone skeleton instead of only animated bones + ancestors",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="print one line per file converted",
    )
    args = parser.parse_args(argv)

    skel = Skeleton.load(args.skeleton) if args.skeleton else Skeleton.load_bundled()
    inputs = list(_iter_inputs(args.input, ".anim"))
    if not inputs:
        print(f"no .anim files found under {args.input}", file=sys.stderr)
        return 1

    errors = 0
    for src in inputs:
        dst = _resolve_output(src, args.input, args.output, ".bvh")
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            anim = AnimFile.from_file(src)
            bvh_write(anim, dst, fps=args.fps, skeleton=skel, prune=not args.no_prune)
        except BadFormat as exc:
            print(f"  skip {src}: {exc}", file=sys.stderr)
            errors += 1
            continue
        if args.verbose or args.input.is_file():
            print(f"  {src} -> {dst}")
    if errors:
        print(f"completed with {errors} error(s)", file=sys.stderr)
        return 1 if args.input.is_file() else 0  # batch: keep going, report non-fatal
    return 0


# -----------------------------------------------------------------------------
# bvh2anim — not yet implemented
# -----------------------------------------------------------------------------
# The reverse path requires a BVH parser (header + motion resampling + per-bone
# Euler-order quirks). See README roadmap. Surface a clear exit code and
# message so users aren't surprised by a silent failure.

def bvh2anim(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="bvh2anim",
        description="Convert BVH animations to SL/OpenSim .anim (NOT YET IMPLEMENTED).",
    )
    parser.add_argument("input", nargs="?", help="(unused; reserved for future release)")
    parser.parse_args(argv)
    print(
        "bvh2anim is not yet implemented. The .anim -> BVH path works today; "
        "the reverse direction is planned — see README Roadmap.",
        file=sys.stderr,
    )
    return 2
