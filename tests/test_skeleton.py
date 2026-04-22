"""Bento skeleton loading and hierarchy queries."""

from opensim_anim.skeleton import Skeleton


def test_bundled_skeleton_loads():
    skel = Skeleton.load_bundled()
    assert skel.root.name == "mPelvis"


def test_root_has_expected_direct_children():
    # mPelvis has three direct subtrees: mSpine1 (torso chain), mHipRight,
    # mHipLeft, plus tail/wings/hind-limb/groin extensions.
    skel = Skeleton.load_bundled()
    names = {c.name for c in skel.root.children}
    assert "mSpine1" in names
    assert "mHipLeft" in names
    assert "mHipRight" in names


def test_alias_resolves_to_canonical_bone():
    skel = Skeleton.load_bundled()
    # "hip" is the legacy BVH alias for mPelvis.
    by_alias = skel.get("hip")
    by_name = skel.get("mPelvis")
    assert by_alias is by_name


def test_required_bones_includes_ancestors():
    # Asking for mHandIndex1Left must pull in the full chain back to mPelvis.
    skel = Skeleton.load_bundled()
    bones = skel.required_bones(["mHandIndex1Left"])
    names = [b.name for b in bones]
    # Root first, target last, every ancestor present.
    assert names[0] == "mPelvis"
    assert names[-1] == "mHandIndex1Left"
    for required in ("mTorso", "mChest", "mCollarLeft", "mShoulderLeft",
                     "mElbowLeft", "mWristLeft"):
        assert required in names, f"missing ancestor {required}"


def test_finger_bones_are_extended_support():
    skel = Skeleton.load_bundled()
    bone = skel.get("mHandIndex1Left")
    assert bone is not None
    assert bone.support == "extended"
