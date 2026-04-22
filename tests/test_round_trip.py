"""End-to-end round-trip: AnimFile -> bytes -> AnimFile.

Keyframe values go through U16 quantization both ways so we compare with a
tolerance equal to one quantum of the respective encoding range.
"""

import math

import pytest

from opensim_anim import AnimFile, BadFormat, Joint, PosKey, RotKey
from opensim_anim.anim_parser import ExtraneousData
from opensim_anim.quat_math import LL_MAX_PELVIS_OFFSET, U16_MAX, normalize


ROT_QUANTUM = 2.0 / U16_MAX          # range [-1, +1]
POS_QUANTUM = 2.0 * LL_MAX_PELVIS_OFFSET / U16_MAX  # range [-5, +5]
TIME_QUANTUM_FACTOR = 1.0 / U16_MAX  # scaled by duration
# W is reconstructed from sqrt(1 - x² - y² - z²), so quantization error in
# XYZ propagates (amplified by up to ~|xyz|/|w| of a quantum each). Four
# quanta is a comfortable margin that still catches real regressions.
ROT_W_TOLERANCE = ROT_QUANTUM * 4


def _sample_anim() -> AnimFile:
    return AnimFile(
        duration=2.5,
        base_priority=4,
        emote_name="test_pose",
        loop_in_point=0.1,
        loop_out_point=2.4,
        loop=1,
        ease_in_duration=0.2,
        ease_out_duration=0.3,
        hand_pose=1,
        joints=[
            Joint(
                name="mPelvis",
                priority=4,
                rotation_keys=[
                    RotKey(time=0.0, rotation=(0.0, 0.0, 0.0, 1.0)),
                    RotKey(time=1.25, rotation=normalize((0.2, 0.1, 0.05, 0.973))),
                    RotKey(time=2.5, rotation=(0.0, 0.0, 0.0, 1.0)),
                ],
                position_keys=[
                    PosKey(time=0.0, position=(0.0, 0.0, 1.067)),
                    PosKey(time=2.5, position=(0.0, 0.0, 1.067)),
                ],
            ),
            Joint(
                name="mHandIndex1Left",
                priority=4,
                rotation_keys=[
                    RotKey(time=0.0, rotation=(0.0, 0.0, 0.0, 1.0)),
                    RotKey(time=2.5, rotation=normalize((0.3, 0.0, 0.0, 0.954))),
                ],
            ),
        ],
    )


class TestHeaderRoundTrip:
    def test_header_fields_preserved(self):
        original = _sample_anim()
        parsed = AnimFile.from_bytes(original.to_bytes())
        assert parsed.version == original.version
        assert parsed.sub_version == original.sub_version
        assert parsed.base_priority == original.base_priority
        assert parsed.duration == pytest.approx(original.duration)
        assert parsed.emote_name == original.emote_name
        assert parsed.loop == original.loop
        assert parsed.loop_in_point == pytest.approx(original.loop_in_point)
        assert parsed.loop_out_point == pytest.approx(original.loop_out_point)
        assert parsed.ease_in_duration == pytest.approx(original.ease_in_duration)
        assert parsed.ease_out_duration == pytest.approx(original.ease_out_duration)
        assert parsed.hand_pose == original.hand_pose

    def test_joint_count_and_names_preserved(self):
        original = _sample_anim()
        parsed = AnimFile.from_bytes(original.to_bytes())
        assert len(parsed.joints) == len(original.joints)
        assert [j.name for j in parsed.joints] == [j.name for j in original.joints]


class TestKeyframeRoundTrip:
    def test_rotation_keys_within_quantization(self):
        original = _sample_anim()
        parsed = AnimFile.from_bytes(original.to_bytes())
        for orig_j, parsed_j in zip(original.joints, parsed.joints):
            assert len(orig_j.rotation_keys) == len(parsed_j.rotation_keys)
            for ok, pk in zip(orig_j.rotation_keys, parsed_j.rotation_keys):
                # Time is quantized against the animation's duration.
                time_tol = original.duration * TIME_QUANTUM_FACTOR * 2
                assert abs(ok.time - pk.time) < time_tol
                # X, Y, Z components quantize directly to U16; W is
                # reconstructed and gets propagated error (see constant above).
                for idx, (o, p) in enumerate(zip(ok.rotation, pk.rotation)):
                    tol = ROT_W_TOLERANCE if idx == 3 else ROT_QUANTUM * 2
                    assert abs(o - p) < tol, (idx, o, p)

    def test_position_keys_within_quantization(self):
        original = _sample_anim()
        parsed = AnimFile.from_bytes(original.to_bytes())
        pelvis_orig = original.find_joint("mPelvis")
        pelvis_parsed = parsed.find_joint("mPelvis")
        assert len(pelvis_orig.position_keys) == len(pelvis_parsed.position_keys)
        for ok, pk in zip(pelvis_orig.position_keys, pelvis_parsed.position_keys):
            for o, p in zip(ok.position, pk.position):
                assert abs(o - p) < POS_QUANTUM * 2


class TestErrorHandling:
    def test_bad_format_on_truncated_header(self):
        with pytest.raises(BadFormat):
            AnimFile.from_bytes(b"\x00\x00\x00")

    def test_extraneous_data_on_trailing_bytes(self):
        data = _sample_anim().to_bytes() + b"garbage"
        with pytest.raises(ExtraneousData):
            AnimFile.from_bytes(data)

    def test_unsupported_version_rejected(self):
        # Force version 0.1 (legacy) — should raise.
        import struct
        bad = struct.pack("<HHhf", 0, 1, 0, 1.0) + b"\x00" + struct.pack(
            "<ffiffII", 0.0, 0.0, 0, 0.0, 0.0, 0, 0
        ) + struct.pack("<i", 0)
        with pytest.raises(BadFormat):
            AnimFile.from_bytes(bad)
