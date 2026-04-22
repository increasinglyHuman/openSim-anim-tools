"""
anim_parser — SL/OpenSim .anim binary format read/write.

Depends on: quat_math (U16<->F32 quantization, quaternion decode/encode)
Depended on by: bvh_writer, cli

Based on Firestorm viewer's anim_tool.py (Brad Payne / Nat Goodspeed, LGPL 2.1),
ported to Python 3 with dataclasses and type hints.

Format reference: https://wiki.secondlife.com/wiki/Internal_Animation_Format
Authoritative source: llkeyframemotion.cpp in the LL viewer (serialize/deserialize).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from typing import List, Tuple

from opensim_anim.quat_math import (
    LL_MAX_PELVIS_OFFSET,
    Quat,
    Vec3,
    decode_rotation,
    encode_rotation,
    f32_to_u16,
    u16_to_f32,
)


class BadFormat(Exception):
    """The bytes don't look like a well-formed .anim file."""


class ExtraneousData(BadFormat):
    """Parsed successfully but bytes remain — likely not an .anim at all."""


# -----------------------------------------------------------------------------
# Struct format strings. All little-endian, standard sizes, no alignment
# padding — we declare the on-disk layout explicitly rather than relying on
# native alignment.
#
# Firestorm's anim_tool.py uses '@HHhf' for the first header block, which on
# x86/x64 silently inserts 2 bytes of padding between the int16 priority and
# the float duration (total 12 bytes). Real on-disk files match that 12-byte
# layout, so we treat priority as int32 directly — it stays in int16 range
# for every priority value LL's viewer accepts (0..7), so nothing is lost.
# OpenSim's C# BinBVHAnimation.cs also encodes it as int32 for the same reason.
# -----------------------------------------------------------------------------
_HEADER_PRE_NAME = "<HHif"   # version, sub_version, base_priority (i32), duration
_HEADER_POST_NAME = "<ffiffII"  # loop_in, loop_out, loop, ease_in, ease_out, hand_pose, num_joints
_KEY = "<HHHH"               # time, x, y, z (all U16)
_I32 = "<i"
_CONSTRAINT_HEAD = "<BB"     # chain_length, constraint_type


# -----------------------------------------------------------------------------
# Binary I/O helpers — small, explicit, no hidden state.
# -----------------------------------------------------------------------------

class _Reader:
    __slots__ = ("buf", "offset")

    def __init__(self, buf: bytes) -> None:
        self.buf = buf
        self.offset = 0

    def unpack(self, fmt: str) -> Tuple:
        size = struct.calcsize(fmt)
        out = struct.unpack_from(fmt, self.buf, self.offset)
        self.offset += size
        return out

    def read_string(self, size: int = 0) -> str:
        """Read a null-terminated string (variable length if size == 0, else
        fixed field of `size` bytes truncated at the first null)."""
        if size:
            chunk = self.buf[self.offset:self.offset + size]
            self.offset += size
            return chunk.split(b"\x00", 1)[0].decode("ascii", errors="replace")
        end = self.buf.index(b"\x00", self.offset)
        out = self.buf[self.offset:end].decode("ascii", errors="replace")
        self.offset = end + 1
        return out

    def eof(self) -> bool:
        return self.offset == len(self.buf)


class _Writer:
    __slots__ = ("buf",)

    def __init__(self) -> None:
        self.buf = BytesIO()

    def pack(self, fmt: str, *args) -> None:
        self.buf.write(struct.pack(fmt, *args))

    def write_string(self, s: str, size: int = 0) -> None:
        raw = s.encode("ascii", errors="replace")
        if size:
            # Fixed width: truncate (leaving room for the terminator) and pad.
            raw = raw[:size - 1]
            self.buf.write(raw + b"\x00" * (size - len(raw)))
        else:
            self.buf.write(raw + b"\x00")

    def getvalue(self) -> bytes:
        return self.buf.getvalue()


# -----------------------------------------------------------------------------
# Keyframes
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class RotKey:
    """A rotation keyframe. `time` is in seconds; `rotation` is a unit quaternion."""
    time: float
    rotation: Quat  # (x, y, z, w)

    @classmethod
    def _unpack(cls, r: _Reader, duration: float) -> "RotKey":
        t_u16, x_u16, y_u16, z_u16 = r.unpack(_KEY)
        t = u16_to_f32(t_u16, 0.0, duration)
        x = u16_to_f32(x_u16, -1.0, 1.0)
        y = u16_to_f32(y_u16, -1.0, 1.0)
        z = u16_to_f32(z_u16, -1.0, 1.0)
        return cls(time=t, rotation=decode_rotation(x, y, z))

    def _pack(self, w: _Writer, duration: float) -> None:
        x, y, z = encode_rotation(self.rotation)
        w.pack(
            _KEY,
            f32_to_u16(self.time, 0.0, duration),
            f32_to_u16(x, -1.0, 1.0),
            f32_to_u16(y, -1.0, 1.0),
            f32_to_u16(z, -1.0, 1.0),
        )


@dataclass(slots=True)
class PosKey:
    """A position keyframe. `time` in seconds; `position` in meters."""
    time: float
    position: Vec3

    @classmethod
    def _unpack(cls, r: _Reader, duration: float) -> "PosKey":
        t_u16, x_u16, y_u16, z_u16 = r.unpack(_KEY)
        t = u16_to_f32(t_u16, 0.0, duration)
        x = u16_to_f32(x_u16, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET)
        y = u16_to_f32(y_u16, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET)
        z = u16_to_f32(z_u16, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET)
        return cls(time=t, position=(x, y, z))

    def _pack(self, w: _Writer, duration: float) -> None:
        x, y, z = self.position
        w.pack(
            _KEY,
            f32_to_u16(self.time, 0.0, duration),
            f32_to_u16(x, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET),
            f32_to_u16(y, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET),
            f32_to_u16(z, -LL_MAX_PELVIS_OFFSET, LL_MAX_PELVIS_OFFSET),
        )


# -----------------------------------------------------------------------------
# Constraints (rarely used in hand poses; preserved for round-trip fidelity)
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class Constraint:
    chain_length: int
    constraint_type: int
    source_volume: str      # fixed-width 16-byte field on disk
    source_offset: Vec3
    target_volume: str      # fixed-width 16-byte field
    target_offset: Vec3
    target_dir: Vec3
    ease_in_start: float
    ease_in_stop: float
    ease_out_start: float
    ease_out_stop: float

    @classmethod
    def _unpack(cls, r: _Reader) -> "Constraint":
        chain_length, constraint_type = r.unpack(_CONSTRAINT_HEAD)
        source_volume = r.read_string(16)
        sox, soy, soz = r.unpack("<fff")
        target_volume = r.read_string(16)
        tox, toy, toz = r.unpack("<fff")
        tdx, tdy, tdz = r.unpack("<fff")
        eis, eip, eos, eop = r.unpack("<ffff")
        return cls(
            chain_length=chain_length,
            constraint_type=constraint_type,
            source_volume=source_volume,
            source_offset=(sox, soy, soz),
            target_volume=target_volume,
            target_offset=(tox, toy, toz),
            target_dir=(tdx, tdy, tdz),
            ease_in_start=eis,
            ease_in_stop=eip,
            ease_out_start=eos,
            ease_out_stop=eop,
        )

    def _pack(self, w: _Writer) -> None:
        w.pack(_CONSTRAINT_HEAD, self.chain_length, self.constraint_type)
        w.write_string(self.source_volume, 16)
        w.pack("<fff", *self.source_offset)
        w.write_string(self.target_volume, 16)
        w.pack("<fff", *self.target_offset)
        w.pack("<fff", *self.target_dir)
        w.pack(
            "<ffff",
            self.ease_in_start,
            self.ease_in_stop,
            self.ease_out_start,
            self.ease_out_stop,
        )


# -----------------------------------------------------------------------------
# Joint
# -----------------------------------------------------------------------------

@dataclass(slots=True)
class Joint:
    """Per-joint animation data.

    `name` matches the SL skeleton (e.g. "mHandIndex1Left"). `priority`
    overrides the animation's base_priority when positive.
    """
    name: str
    priority: int = 0
    rotation_keys: List[RotKey] = field(default_factory=list)
    position_keys: List[PosKey] = field(default_factory=list)

    @classmethod
    def _unpack(cls, r: _Reader, duration: float) -> "Joint":
        name = r.read_string()
        (priority,) = r.unpack(_I32)
        (num_rot,) = r.unpack(_I32)
        rot = [RotKey._unpack(r, duration) for _ in range(num_rot)]
        (num_pos,) = r.unpack(_I32)
        pos = [PosKey._unpack(r, duration) for _ in range(num_pos)]
        return cls(name=name, priority=priority, rotation_keys=rot, position_keys=pos)

    def _pack(self, w: _Writer, duration: float) -> None:
        w.write_string(self.name)
        w.pack(_I32, self.priority)
        w.pack(_I32, len(self.rotation_keys))
        for k in self.rotation_keys:
            k._pack(w, duration)
        w.pack(_I32, len(self.position_keys))
        for k in self.position_keys:
            k._pack(w, duration)


# -----------------------------------------------------------------------------
# Top-level animation
# -----------------------------------------------------------------------------

# Supported file-format version. v0.1 is the legacy pre-Bento format and is
# rejected on read (Firestorm does the same — it never shipped publicly).
SUPPORTED_VERSION = (1, 0)


@dataclass(slots=True)
class AnimFile:
    """In-memory representation of a .anim file.

    Round-trip via `AnimFile.from_file(...).write(...)` should reproduce
    input byte-for-byte when no keys are modified, modulo that Firestorm
    and this port both clamp positions to ±5 m on encode.
    """
    version: int = 1
    sub_version: int = 0
    base_priority: int = 4
    duration: float = 0.0
    emote_name: str = ""
    loop_in_point: float = 0.0
    loop_out_point: float = 0.0
    loop: int = 0
    ease_in_duration: float = 0.0
    ease_out_duration: float = 0.0
    hand_pose: int = 0
    joints: List[Joint] = field(default_factory=list)
    constraints: List[Constraint] = field(default_factory=list)

    # Convenience accessors --------------------------------------------------

    @property
    def priority(self) -> int:
        """Alias for base_priority — the name used in the wire format docs."""
        return self.base_priority

    def find_joint(self, name: str) -> "Joint | None":
        for j in self.joints:
            if j.name == name:
                return j
        return None

    # Parsing ----------------------------------------------------------------

    @classmethod
    def from_file(cls, path: str | Path) -> "AnimFile":
        data = Path(path).read_bytes()
        return cls.from_bytes(data, source=str(path))

    @classmethod
    def from_bytes(cls, data: bytes, source: str = "<bytes>") -> "AnimFile":
        r = _Reader(data)
        try:
            out = cls._unpack(r)
        except (struct.error, UnicodeDecodeError, ValueError) as exc:
            raise BadFormat(f"error reading {source}: {exc}") from exc
        if not r.eof():
            raise ExtraneousData(
                f"extraneous data in {source} "
                f"({len(data) - r.offset} bytes unread) — is it really a .anim?"
            )
        return out

    @classmethod
    def _unpack(cls, r: _Reader) -> "AnimFile":
        version, sub_version, base_priority, duration = r.unpack(_HEADER_PRE_NAME)
        if (version, sub_version) != SUPPORTED_VERSION:
            raise BadFormat(
                f"unsupported .anim version {version}.{sub_version}; "
                f"only {SUPPORTED_VERSION[0]}.{SUPPORTED_VERSION[1]} is supported"
            )
        emote_name = r.read_string()
        (
            loop_in_point,
            loop_out_point,
            loop,
            ease_in_duration,
            ease_out_duration,
            hand_pose,
            num_joints,
        ) = r.unpack(_HEADER_POST_NAME)

        joints = [Joint._unpack(r, duration) for _ in range(num_joints)]

        (num_constraints,) = r.unpack(_I32)
        constraints = [Constraint._unpack(r) for _ in range(num_constraints)]

        return cls(
            version=version,
            sub_version=sub_version,
            base_priority=base_priority,
            duration=duration,
            emote_name=emote_name,
            loop_in_point=loop_in_point,
            loop_out_point=loop_out_point,
            loop=loop,
            ease_in_duration=ease_in_duration,
            ease_out_duration=ease_out_duration,
            hand_pose=hand_pose,
            joints=joints,
            constraints=constraints,
        )

    # Serialization ----------------------------------------------------------

    def to_bytes(self) -> bytes:
        w = _Writer()
        self._pack(w)
        return w.getvalue()

    def write(self, path: str | Path) -> None:
        Path(path).write_bytes(self.to_bytes())

    def _pack(self, w: _Writer) -> None:
        w.pack(
            _HEADER_PRE_NAME,
            self.version,
            self.sub_version,
            self.base_priority,
            self.duration,
        )
        w.write_string(self.emote_name)
        w.pack(
            _HEADER_POST_NAME,
            self.loop_in_point,
            self.loop_out_point,
            self.loop,
            self.ease_in_duration,
            self.ease_out_duration,
            self.hand_pose,
            len(self.joints),
        )
        for j in self.joints:
            j._pack(w, self.duration)
        w.pack(_I32, len(self.constraints))
        for c in self.constraints:
            c._pack(w)
