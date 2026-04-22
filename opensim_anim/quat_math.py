"""
quat_math — quaternion, Euler, and U16 quantization helpers.

Depends on: stdlib math only
Depended on by: anim_parser (U16<->F32), bvh_writer (quat->Euler), cli (resampling)

Pure functions, no state. All quaternions are (x, y, z, w) tuples. All Euler
angles are returned in radians in the SL BVH convention (Z, X, Y).
"""

from __future__ import annotations

import math
from typing import Tuple

Quat = Tuple[float, float, float, float]  # (x, y, z, w)
Vec3 = Tuple[float, float, float]

U16_MAX = 65535
_OO_U16_MAX = 1.0 / float(U16_MAX)

# SL pelvis position range (meters). Per-bone position is stored quantized
# to this range; positions outside are clamped on encode.
LL_MAX_PELVIS_OFFSET = 5.0


# -----------------------------------------------------------------------------
# U16 <-> F32 quantization (ports llquantize.h)
# -----------------------------------------------------------------------------

def clamp(val: float, lo: float, hi: float) -> float:
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def f32_to_u16(val: float, lower: float, upper: float) -> int:
    """Quantize a float in [lower, upper] to a U16. Matches Firestorm."""
    val = clamp(val, lower, upper)
    val -= lower
    val /= (upper - lower)
    return int(math.floor(val * U16_MAX))


def u16_to_f32(ival: int, lower: float, upper: float) -> float:
    """Dequantize a U16 to a float in [lower, upper]. Matches Firestorm.

    Values within one quantum of zero snap to exactly 0.0 — matches the
    client's behavior so tiny rounding noise doesn't leak into rest-pose checks.
    """
    if ival < 0 or ival > U16_MAX:
        raise ValueError(f"U16 out of range: {ival}")
    delta = upper - lower
    val = ival * _OO_U16_MAX * delta + lower
    max_error = delta * _OO_U16_MAX
    if abs(val) < max_error:
        val = 0.0
    return val


# -----------------------------------------------------------------------------
# Quaternion decode/encode for .anim storage
# -----------------------------------------------------------------------------
# The .anim format stores rotations as a truncated quaternion: only (x, y, z)
# are serialized, each as a U16 in [-1, +1]. The scalar component W is
# reconstructed on read as W = sqrt(max(0, 1 - x^2 - y^2 - z^2)).
#
# NOTE: OpenSim's BinBVHAnimation.cs (line ~353) uses W = 1 - (x + y + z)
# which is mathematically WRONG. Do not copy that formulation — it produces
# non-unit quaternions and visible drift. The correct reconstruction below
# matches the Firestorm viewer client.

def decode_rotation(x: float, y: float, z: float) -> Quat:
    """Reconstruct a unit quaternion from its stored (x, y, z) components.

    The stored values are assumed to already be dequantized from U16 into
    [-1, +1]. The sign of W is positive by convention (SL always stores
    quaternions in the +W hemisphere on upload).
    """
    w_sq = 1.0 - (x * x + y * y + z * z)
    w = math.sqrt(max(0.0, w_sq))
    return (x, y, z, w)


def encode_rotation(q: Quat) -> Tuple[float, float, float]:
    """Return the (x, y, z) components to store on disk.

    Flips sign if W is negative so the stored triple maps back to the same
    rotation on decode (q and -q represent the same orientation).
    """
    x, y, z, w = normalize(q)
    if w < 0.0:
        x, y, z = -x, -y, -z
    return (x, y, z)


# -----------------------------------------------------------------------------
# Quaternion ops
# -----------------------------------------------------------------------------

def normalize(q: Quat) -> Quat:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n == 0.0:
        return (0.0, 0.0, 0.0, 1.0)
    return (x / n, y / n, z / n, w / n)


def dot(a: Quat, b: Quat) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]


def slerp(a: Quat, b: Quat, t: float) -> Quat:
    """Spherical linear interpolation. t in [0, 1]."""
    a = normalize(a)
    b = normalize(b)
    d = dot(a, b)
    # Take the short path — flip b if the dot product is negative.
    if d < 0.0:
        b = (-b[0], -b[1], -b[2], -b[3])
        d = -d
    # Linear fallback when nearly parallel (avoids div-by-zero in sin(theta)).
    if d > 0.9995:
        r = (
            a[0] + t * (b[0] - a[0]),
            a[1] + t * (b[1] - a[1]),
            a[2] + t * (b[2] - a[2]),
            a[3] + t * (b[3] - a[3]),
        )
        return normalize(r)
    theta_0 = math.acos(clamp(d, -1.0, 1.0))
    theta = theta_0 * t
    sin_theta = math.sin(theta)
    sin_theta_0 = math.sin(theta_0)
    s1 = math.cos(theta) - d * sin_theta / sin_theta_0
    s2 = sin_theta / sin_theta_0
    return (
        s1 * a[0] + s2 * b[0],
        s1 * a[1] + s2 * b[1],
        s1 * a[2] + s2 * b[2],
        s1 * a[3] + s2 * b[3],
    )


def lerp_vec3(a: Vec3, b: Vec3, t: float) -> Vec3:
    return (
        a[0] + t * (b[0] - a[0]),
        a[1] + t * (b[1] - a[1]),
        a[2] + t * (b[2] - a[2]),
    )


# -----------------------------------------------------------------------------
# Quaternion <-> Euler (ZXY order — SL's BVH convention)
# -----------------------------------------------------------------------------
# BVH files written by SL tools declare channels in the order
# "Zrotation Xrotation Yrotation", meaning the per-frame rotation is applied
# as Rz * Rx * Ry (intrinsic Z, then X, then Y). The decomposition below
# returns angles in that order so they can be written directly to the BVH
# motion block.
#
# Per-bone Euler-order variations (see BinBVHAnimation.cs tail comment):
# mPelvis/mTorso/mChest/mNeck/mHead/mHipL/R/mKneeL/R behave as XYZ->ZXY;
# mCollarL/R + mElbowL/R as YZX->ZXY; mWristL/R + mShoulderL/R as ZYX->ZXY;
# mAnkleL/R as XYZ->ZXY (different swap pattern). These are NOT applied here —
# handled (when needed) by callers in bvh_writer based on bone name. For the
# RuthAndRoth finger-pose use case the default ZXY decomposition is correct.

def quat_to_euler_zxy(q: Quat) -> Tuple[float, float, float]:
    """Decompose a unit quaternion into (z, x, y) Euler angles in radians.

    Rotation order: Rz * Rx * Ry (intrinsic).
    Returns angles such that a BVH channel row "Zrot Xrot Yrot" matches.
    """
    x, y, z, w = normalize(q)

    # Derived from the rotation-matrix form of R = Rz * Rx * Ry. The X-row
    # element R21 = 2*(y*z + w*x) isolates sin(X); the Z and Y angles fall
    # out of the remaining matrix elements.
    sin_x = clamp(2.0 * (y * z + w * x), -1.0, 1.0)
    ex = math.asin(sin_x)

    # Gimbal-lock guard: when cos(X) ~ 0, Z and Y are underdetermined — fold
    # all rotation into Z (standard convention).
    if abs(sin_x) > 0.99999:
        ez = math.atan2(-2.0 * (x * y - w * z), 1.0 - 2.0 * (x * x + z * z))
        ey = 0.0
        return (ez, ex, ey)

    ez = math.atan2(2.0 * (w * z - x * y), 1.0 - 2.0 * (x * x + z * z))
    ey = math.atan2(2.0 * (w * y - x * z), 1.0 - 2.0 * (x * x + y * y))
    return (ez, ex, ey)


def euler_zxy_to_quat(ez: float, ex: float, ey: float) -> Quat:
    """Compose a unit quaternion from (z, x, y) Euler angles in radians.

    Inverse of quat_to_euler_zxy. Rotation order Rz * Rx * Ry.
    """
    cz = math.cos(ez * 0.5)
    sz = math.sin(ez * 0.5)
    cx = math.cos(ex * 0.5)
    sx = math.sin(ex * 0.5)
    cy = math.cos(ey * 0.5)
    sy = math.sin(ey * 0.5)

    qz = (0.0, 0.0, sz, cz)
    qx = (sx, 0.0, 0.0, cx)
    qy = (0.0, sy, 0.0, cy)
    return mul(mul(qz, qx), qy)


def mul(a: Quat, b: Quat) -> Quat:
    """Hamilton product: (a * b) applies b first, then a."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )
