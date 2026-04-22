"""
bvh_writer — render a parsed AnimFile as a BVH text file.

Depends on: anim_parser (AnimFile, Joint, keys), skeleton (Bone, Skeleton), quat_math (slerp, lerp, quat->Euler)
Depended on by: cli (anim2bvh command)

Output format: BVH (Biovision Hierarchy) with the SL channel convention
(Zrotation Xrotation Yrotation) and the bundled Bento skeleton for bone
offsets. Keyframes are resampled from arbitrary .anim timestamps to uniform
frame times via slerp (rotation) and lerp (position).
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Dict, List, Optional

from opensim_anim.anim_parser import AnimFile, Joint
from opensim_anim.quat_math import (
    Quat,
    Vec3,
    lerp_vec3,
    quat_to_euler_zxy,
    slerp,
)
from opensim_anim.skeleton import Bone, Skeleton


# -----------------------------------------------------------------------------
# Interpolation samplers
# -----------------------------------------------------------------------------
# A "sampler" wraps a sorted list of keyframes and answers "what's the value
# at time t?" via slerp/lerp. Keys are pre-sorted by time at construction so
# sampling is O(log n) per frame.

@dataclass
class _RotSampler:
    times: List[float]
    rots: List[Quat]
    default: Quat = (0.0, 0.0, 0.0, 1.0)

    @classmethod
    def from_joint(cls, joint: Joint) -> "_RotSampler":
        keys = sorted(joint.rotation_keys, key=lambda k: k.time)
        return cls(
            times=[k.time for k in keys],
            rots=[k.rotation for k in keys],
        )

    def sample(self, t: float) -> Quat:
        if not self.times:
            return self.default
        if t <= self.times[0]:
            return self.rots[0]
        if t >= self.times[-1]:
            return self.rots[-1]
        i = bisect.bisect_right(self.times, t)
        t0, t1 = self.times[i - 1], self.times[i]
        span = t1 - t0
        frac = 0.0 if span <= 0.0 else (t - t0) / span
        return slerp(self.rots[i - 1], self.rots[i], frac)


@dataclass
class _PosSampler:
    times: List[float]
    positions: List[Vec3]
    default: Vec3 = (0.0, 0.0, 0.0)

    @classmethod
    def from_joint(cls, joint: Joint, default: Vec3) -> "_PosSampler":
        keys = sorted(joint.position_keys, key=lambda k: k.time)
        return cls(
            times=[k.time for k in keys],
            positions=[k.position for k in keys],
            default=default,
        )

    def sample(self, t: float) -> Vec3:
        if not self.times:
            return self.default
        if t <= self.times[0]:
            return self.positions[0]
        if t >= self.times[-1]:
            return self.positions[-1]
        i = bisect.bisect_right(self.times, t)
        t0, t1 = self.times[i - 1], self.times[i]
        span = t1 - t0
        frac = 0.0 if span <= 0.0 else (t - t0) / span
        return lerp_vec3(self.positions[i - 1], self.positions[i], frac)


# -----------------------------------------------------------------------------
# Hierarchy selection
# -----------------------------------------------------------------------------
# BVH files carry a full bone hierarchy even when only a few joints are
# animated. Two selection policies are offered:
#   prune=True  : minimum tree covering animated joints + ancestors (compact,
#                 good for hand-pose-only animations)
#   prune=False : full bundled skeleton (133 bones; heavy but deterministic,
#                 good for retargeting pipelines that expect a known rig)

def _select_hierarchy(
    skel: Skeleton,
    anim: AnimFile,
    prune: bool,
) -> List[Bone]:
    if not prune:
        return list(skel.root.walk())
    animated_names = [j.name for j in anim.joints]
    required = skel.required_bones(animated_names)
    # Fall back to the full skeleton if the anim references no known bones —
    # better to produce something valid than an empty hierarchy.
    return required or list(skel.root.walk())


# -----------------------------------------------------------------------------
# HIERARCHY block
# -----------------------------------------------------------------------------

def _write_hierarchy(
    out: StringIO,
    bones: List[Bone],
    root: Bone,
    indent: str = "  ",
) -> List[Bone]:
    """Emit the HIERARCHY block. Returns the flat, pre-order list of bones
    actually written — this is the exact order MOTION channel values must
    follow (root channels first, then each child's channels in DFS order).
    """
    included = set(bones)
    written: List[Bone] = []

    def pos_str(v: Vec3) -> str:
        return f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}"

    def recurse(bone: Bone, depth: int, is_root: bool) -> None:
        pad = indent * depth
        label = "ROOT" if is_root else "JOINT"
        out.write(f"{pad}{label} {bone.name}\n{pad}{{\n")
        out.write(f"{pad}{indent}OFFSET {pos_str(bone.pos)}\n")
        if is_root:
            out.write(
                f"{pad}{indent}CHANNELS 6 Xposition Yposition Zposition "
                "Zrotation Xrotation Yrotation\n"
            )
        else:
            out.write(f"{pad}{indent}CHANNELS 3 Zrotation Xrotation Yrotation\n")
        written.append(bone)

        # Emit children that are in the included set.
        kept_kids = [c for c in bone.children if c in included]
        for kid in kept_kids:
            recurse(kid, depth + 1, is_root=False)

        # If this bone has no surviving children, BVH requires an End Site
        # with an OFFSET so consumers know where the bone tip is.
        if not kept_kids:
            out.write(f"{pad}{indent}End Site\n{pad}{indent}{{\n")
            out.write(f"{pad}{indent}{indent}OFFSET {pos_str(bone.end)}\n")
            out.write(f"{pad}{indent}}}\n")
        out.write(f"{pad}}}\n")

    recurse(root, depth=0, is_root=True)
    return written


# -----------------------------------------------------------------------------
# MOTION block
# -----------------------------------------------------------------------------

def _build_samplers(
    bones: List[Bone],
    anim: AnimFile,
) -> tuple[Dict[str, _RotSampler], Dict[str, _PosSampler]]:
    """Index the anim's joints by name and wrap each in a sampler. Bones not
    referenced by the anim get an empty sampler that returns the rest-pose
    default — the BVH still needs a channel row for them every frame.
    """
    by_name: Dict[str, Joint] = {j.name: j for j in anim.joints}
    # Aliases (e.g. legacy "hip" -> mPelvis) resolved via the skeleton on
    # lookup; we key samplers by the canonical bone name to avoid dup work.
    rot_samplers: Dict[str, _RotSampler] = {}
    pos_samplers: Dict[str, _PosSampler] = {}
    for bone in bones:
        joint = by_name.get(bone.name)
        if joint is None:
            # Check aliases — some .anim files use the legacy BVH names.
            for alias in bone.aliases:
                if alias in by_name:
                    joint = by_name[alias]
                    break
        if joint is None:
            rot_samplers[bone.name] = _RotSampler(times=[], rots=[])
            pos_samplers[bone.name] = _PosSampler(times=[], positions=[], default=bone.pos)
        else:
            rot_samplers[bone.name] = _RotSampler.from_joint(joint)
            pos_samplers[bone.name] = _PosSampler.from_joint(joint, default=bone.pos)
    return rot_samplers, pos_samplers


def _write_motion(
    out: StringIO,
    bones: List[Bone],
    root: Bone,
    anim: AnimFile,
    fps: int,
) -> None:
    duration = anim.duration if anim.duration > 0.0 else 1.0 / fps
    frame_time = 1.0 / fps
    # +1 so we include both endpoints [0, duration]. A 1s/30fps anim writes 31 frames.
    num_frames = max(1, int(math.floor(duration * fps)) + 1)

    rot_samp, pos_samp = _build_samplers(bones, anim)

    out.write("MOTION\n")
    out.write(f"Frames: {num_frames}\n")
    out.write(f"Frame Time: {frame_time:.6f}\n")

    to_deg = 180.0 / math.pi
    for frame in range(num_frames):
        t = min(frame * frame_time, duration)
        row: List[str] = []
        for bone in bones:
            if bone is root:
                # Root position channels first. BVH order is X Y Z (file
                # format spec), matching the SL pelvis position in meters.
                px, py, pz = pos_samp[bone.name].sample(t)
                row.append(f"{px:.6f}")
                row.append(f"{py:.6f}")
                row.append(f"{pz:.6f}")
            q = rot_samp[bone.name].sample(t)
            ez, ex, ey = quat_to_euler_zxy(q)
            row.append(f"{ez * to_deg:.6f}")
            row.append(f"{ex * to_deg:.6f}")
            row.append(f"{ey * to_deg:.6f}")
        out.write(" ".join(row) + "\n")


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------

def to_bvh(
    anim: AnimFile,
    fps: int = 30,
    skeleton: Optional[Skeleton] = None,
    prune: bool = True,
) -> str:
    """Render `anim` as BVH text.

    :param fps: output frame rate in Hz (default 30). Keyframes are resampled
        to this uniform rate via slerp/lerp.
    :param skeleton: bone hierarchy to use. Defaults to the bundled Bento
        skeleton (avatar_skeleton.xml v2.0).
    :param prune: if True, emit only the subtree of bones animated by this
        file plus their ancestors. If False, emit the full skeleton.
    """
    if skeleton is None:
        skeleton = Skeleton.load_bundled()
    bones = _select_hierarchy(skeleton, anim, prune=prune)
    # `bones` is a flat list; the root is always the first entry in pre-order
    # because `required_bones` walks from root and `root.walk()` starts there.
    root = bones[0]

    out = StringIO()
    out.write("HIERARCHY\n")
    written = _write_hierarchy(out, bones, root)
    _write_motion(out, written, root, anim, fps)
    return out.getvalue()


def bvh_write(
    anim: AnimFile,
    path: str | Path,
    fps: int = 30,
    skeleton: Optional[Skeleton] = None,
    prune: bool = True,
) -> None:
    """Render `anim` as BVH and write it to `path`."""
    text = to_bvh(anim, fps=fps, skeleton=skeleton, prune=prune)
    Path(path).write_text(text)
