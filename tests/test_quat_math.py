"""Quaternion math: U16 quantization, decode, slerp, and Euler round-trip."""

import math

import pytest

from opensim_anim.quat_math import (
    U16_MAX,
    decode_rotation,
    encode_rotation,
    euler_zxy_to_quat,
    f32_to_u16,
    normalize,
    quat_to_euler_zxy,
    slerp,
    u16_to_f32,
)


class TestQuantization:
    def test_u16_round_trip_at_endpoints(self):
        # -1 -> 0, +1 -> 65535, 0 -> midpoint
        assert f32_to_u16(-1.0, -1.0, 1.0) == 0
        assert f32_to_u16(1.0, -1.0, 1.0) == U16_MAX
        # Values outside range clamp to the endpoint, not overflow.
        assert f32_to_u16(-5.0, -1.0, 1.0) == 0
        assert f32_to_u16(5.0, -1.0, 1.0) == U16_MAX

    def test_u16_round_trip_quantization_error_under_bound(self):
        # Round-trip error must stay under one quantum (delta * 1/U16_MAX).
        delta = 2.0
        max_err = delta / U16_MAX
        for val in [-0.999, -0.5, 0.0, 0.333, 0.5, 0.999]:
            q = f32_to_u16(val, -1.0, 1.0)
            back = u16_to_f32(q, -1.0, 1.0)
            assert abs(back - val) < max_err * 2, (val, back)

    def test_u16_snaps_near_zero(self):
        # The Firestorm snap-to-zero behavior for values within one quantum
        # of zero — prevents rest-pose drift from round-trip noise.
        u = f32_to_u16(0.0, -1.0, 1.0)
        assert u16_to_f32(u, -1.0, 1.0) == 0.0


class TestQuaternionReconstruction:
    def test_decode_identity(self):
        q = decode_rotation(0.0, 0.0, 0.0)
        assert q == (0.0, 0.0, 0.0, 1.0)

    def test_decode_is_unit(self):
        for xyz in [(0.1, 0.0, 0.0), (0.3, 0.4, 0.5), (0.707, 0.0, 0.0)]:
            x, y, z, w = decode_rotation(*xyz)
            norm = math.sqrt(x * x + y * y + z * z + w * w)
            assert abs(norm - 1.0) < 1e-9

    def test_encode_flips_negative_w_hemisphere(self):
        # q and -q represent the same rotation; we canonicalize to +W on encode.
        # Normalize first so the tolerance is quantization-level not normalize-drift.
        q = normalize((0.1, 0.2, 0.3, -0.9273))
        x, y, z = encode_rotation(q)
        assert x == pytest.approx(-q[0], abs=1e-9)
        assert y == pytest.approx(-q[1], abs=1e-9)
        assert z == pytest.approx(-q[2], abs=1e-9)


class TestSlerp:
    def test_endpoints(self):
        a = (0.0, 0.0, 0.0, 1.0)
        # Use a pre-normalized b so endpoint comparison isn't fighting
        # normalization roundoff.
        b = normalize((0.7071, 0.0, 0.0, 0.7071))
        assert slerp(a, b, 0.0) == pytest.approx(a, abs=1e-9)
        assert slerp(a, b, 1.0) == pytest.approx(b, abs=1e-9)

    def test_midpoint_between_identity_and_90deg(self):
        # Halfway between 0 and 90° around X = 45° around X
        a = (0.0, 0.0, 0.0, 1.0)
        b = (math.sin(math.pi / 4), 0.0, 0.0, math.cos(math.pi / 4))
        mid = slerp(a, b, 0.5)
        expected = (math.sin(math.pi / 8), 0.0, 0.0, math.cos(math.pi / 8))
        for actual_c, expected_c in zip(mid, expected):
            assert actual_c == pytest.approx(expected_c, abs=1e-6)

    def test_takes_short_path_across_antipodal(self):
        # Slerp from +Q to -Q (same rotation) must not wind around the long way.
        a = (0.5, 0.5, 0.5, 0.5)
        b = (-0.5, -0.5, -0.5, -0.5)
        mid = slerp(a, b, 0.5)
        # Normalized mid should equal a (same rotation).
        mid_n = normalize(mid)
        a_n = normalize(a)
        for m, expected in zip(mid_n, a_n):
            assert abs(m - expected) < 1e-6 or abs(m + expected) < 1e-6


class TestEulerRoundTrip:
    @pytest.mark.parametrize("ez,ex,ey", [
        (0.0, 0.0, 0.0),
        (0.3, 0.0, 0.0),
        (0.0, 0.5, 0.0),
        (0.0, 0.0, 0.4),
        (0.2, 0.3, 0.4),
        (-0.1, -0.2, -0.3),
    ])
    def test_zxy_round_trip(self, ez, ex, ey):
        # Non-singular angles only (gimbal lock is tested separately).
        q = euler_zxy_to_quat(ez, ex, ey)
        ez2, ex2, ey2 = quat_to_euler_zxy(q)
        assert ez2 == pytest.approx(ez, abs=1e-6)
        assert ex2 == pytest.approx(ex, abs=1e-6)
        assert ey2 == pytest.approx(ey, abs=1e-6)

    @pytest.mark.parametrize("pitch", [90.0, -90.0, 89.9, -89.9])
    def test_orientation_survives_gimbal_lock(self, pitch):
        # Euler tuples need not be unique. Compare the orientations instead.
        q = euler_zxy_to_quat(*map(math.radians, (30.0, pitch, 50.0)))
        q2 = euler_zxy_to_quat(*quat_to_euler_zxy(q))
        alignment = abs(sum(a * b for a, b in zip(q, q2)))
        assert alignment == pytest.approx(1.0, abs=1e-12)

    def test_identity_quat_is_zero_euler(self):
        assert quat_to_euler_zxy((0.0, 0.0, 0.0, 1.0)) == (0.0, 0.0, 0.0)
