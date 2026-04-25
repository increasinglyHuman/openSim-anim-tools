"""
cli — entry points for the anim2bvh, bvh2anim, and opensim-skeleton scripts.

Depends on: anim_parser, bvh_writer, skeleton
Depended on by: pyproject.toml [project.scripts]

`anim2bvh` and `bvh2anim` accept either a single file or a directory (batch
mode); in batch mode, output mirrors the input directory layout.
`opensim-skeleton` (per ADR-002) emits the SL Bento skeleton as JSON for
downstream tools that need a ground-truth reference. bvh2anim is a scaffold.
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


# -----------------------------------------------------------------------------
# opensim-skeleton — JSON export of the Bento skeleton (ADR-002)
# -----------------------------------------------------------------------------

def opensim_skeleton(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opensim-skeleton",
        description="Export the SL/OpenSim Bento skeleton as JSON "
        "for downstream tools (BlackBox IK Animator, retargeting validation, etc.).",
    )
    parser.add_argument(
        "input",
        type=Path,
        nargs="?",
        help="path to avatar_skeleton.xml (default: bundled Bento skeleton)",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        help="output JSON file (default: stdout)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit JSON (currently the only supported format; reserved for future formats)",
    )
    parser.add_argument(
        "--base-only",
        action="store_true",
        help="exclude Bento extended bones (face, fingers, wings, tail, extra spine)",
    )
    parser.add_argument(
        "--subtree",
        type=lambda s: [n.strip() for n in s.split(",") if n.strip()],
        metavar="BONE[,BONE...]",
        help="export only these bones and their descendants (comma-separated, "
        "e.g. mWristLeft,mWristRight for hand-only)",
    )
    parser.add_argument(
        "--include-timestamp",
        action="store_true",
        help="add UTC `exportedAt` to source metadata (off by default for "
        "reproducible builds)",
    )
    parser.add_argument(
        "--indent",
        type=int,
        default=2,
        help="JSON indentation (default: 2; use 0 for compact)",
    )
    args = parser.parse_args(argv)

    skel = Skeleton.load(args.input) if args.input else Skeleton.load_bundled()

    # `--json` is currently the implicit default since it's the only format,
    # but accepting the flag now keeps the CLI stable when other formats
    # (e.g. --three-js, --babylon) get added.
    text = skel.to_json(
        indent=args.indent if args.indent > 0 else None,
        base_only=args.base_only,
        subtree=args.subtree,
        include_timestamp=args.include_timestamp,
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    else:
        print(text)
    return 0
