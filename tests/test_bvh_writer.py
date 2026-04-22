"""BVH output: structure, channel counts, frame sampling."""

from opensim_anim import AnimFile, Joint, RotKey, to_bvh


def _hand_pose_anim(duration: float = 1.0) -> AnimFile:
    return AnimFile(
        duration=duration,
        base_priority=4,
        emote_name="",
        joints=[
            Joint(
                name="mHandIndex1Left",
                priority=4,
                rotation_keys=[
                    RotKey(time=0.0, rotation=(0.0, 0.0, 0.0, 1.0)),
                    RotKey(time=duration, rotation=(0.0998, 0.0, 0.0, 0.995)),
                ],
            ),
        ],
    )


class TestStructure:
    def test_has_hierarchy_and_motion_blocks(self):
        bvh = to_bvh(_hand_pose_anim())
        assert bvh.startswith("HIERARCHY\n")
        assert "\nMOTION\n" in bvh

    def test_root_is_mpelvis_with_6_channels(self):
        bvh = to_bvh(_hand_pose_anim())
        assert "ROOT mPelvis" in bvh
        # Root must carry position + rotation channels.
        assert "CHANNELS 6 Xposition Yposition Zposition " \
               "Zrotation Xrotation Yrotation" in bvh

    def test_joint_bones_have_3_channels(self):
        bvh = to_bvh(_hand_pose_anim())
        assert "CHANNELS 3 Zrotation Xrotation Yrotation" in bvh

    def test_pruned_hierarchy_omits_legs_for_hand_anim(self):
        # A hand-only animation should not include leg bones when pruned.
        bvh = to_bvh(_hand_pose_anim(), prune=True)
        assert "JOINT mHipLeft" not in bvh
        assert "JOINT mKneeRight" not in bvh

    def test_full_hierarchy_includes_legs(self):
        bvh = to_bvh(_hand_pose_anim(), prune=False)
        assert "JOINT mHipLeft" in bvh
        assert "JOINT mKneeRight" in bvh

    def test_end_sites_present_on_leaves(self):
        bvh = to_bvh(_hand_pose_anim())
        assert "End Site" in bvh


class TestMotion:
    def test_frame_count_matches_duration_and_fps(self):
        bvh = to_bvh(_hand_pose_anim(duration=2.0), fps=30)
        # 2s at 30fps -> 61 frames (inclusive of both endpoints).
        assert "Frames: 61" in bvh

    def test_frame_time_matches_fps(self):
        bvh = to_bvh(_hand_pose_anim(), fps=30)
        assert "Frame Time: 0.033333" in bvh

    def test_last_frame_shows_animated_rotation(self):
        # A 0.0998-rad rotation around X on mHandIndex1Left should appear as
        # ~11.46 degrees in the last 3 channels of the final motion row.
        bvh = to_bvh(_hand_pose_anim(duration=1.0), fps=30)
        motion_lines = bvh.split("MOTION\n", 1)[1].splitlines()
        last_row = motion_lines[-1].split()
        ez, ex, ey = last_row[-3:]
        assert float(ez) == 0.0
        assert 11.0 < float(ex) < 12.0
        assert float(ey) == 0.0

    def test_channels_per_row_match_hierarchy(self):
        # For the pruned hand-pose hierarchy, count bones and verify the
        # motion rows have the expected number of channels.
        bvh = to_bvh(_hand_pose_anim())
        hierarchy, motion = bvh.split("MOTION\n", 1)
        joint_count = hierarchy.count("JOINT ") + hierarchy.count("ROOT ")
        # 6 root channels + 3 per non-root joint
        expected = 6 + 3 * (joint_count - 1)
        row = motion.splitlines()[2]  # skip "Frames:" and "Frame Time:"
        assert len(row.split()) == expected
