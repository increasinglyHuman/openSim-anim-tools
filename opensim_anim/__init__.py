"""OpenSim Anim Tools — .anim <-> BVH conversion library.

Public API:
    AnimFile   — parsed .anim file with joints, keys, header
    Joint      — per-joint rotation + position keyframes
    Skeleton   — SL Bento bone hierarchy from avatar_skeleton.xml
                 (`.to_dict() / .to_json() / .from_dict()` for ADR-002 export)
    bvh_write  — render an AnimFile to a BVH file
    to_bvh     — render an AnimFile to a BVH string
"""

from opensim_anim.anim_parser import AnimFile, BadFormat, ExtraneousData, Joint, PosKey, RotKey
from opensim_anim.bvh_writer import bvh_write, to_bvh
from opensim_anim.skeleton import Bone, Skeleton

__all__ = [
    "AnimFile",
    "BadFormat",
    "Bone",
    "ExtraneousData",
    "Joint",
    "PosKey",
    "RotKey",
    "Skeleton",
    "bvh_write",
    "to_bvh",
]
__version__ = "0.1.0"
