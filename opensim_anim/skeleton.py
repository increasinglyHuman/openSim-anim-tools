"""
skeleton — SL Bento skeleton loader.

Depends on: stdlib (xml.etree, importlib.resources)
Depended on by: bvh_writer (needs bone hierarchy + rest offsets)

Parses avatar_skeleton.xml into a tree of `Bone` nodes. The bundled copy
(`opensim_anim/data/avatar_skeleton.xml`) is v2.0 from the Firestorm viewer
and is loaded by default; callers can override with a path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

Vec3 = Tuple[float, float, float]


def _parse_triple(attr: str | None, default: Vec3 = (0.0, 0.0, 0.0)) -> Vec3:
    if not attr:
        return default
    parts = attr.strip().split()
    if len(parts) != 3:
        return default
    return (float(parts[0]), float(parts[1]), float(parts[2]))


@dataclass(slots=True, eq=False)
class Bone:
    """One node in the SL skeleton.

    `pos` is the rest-pose offset from the parent (meters) — this becomes the
    BVH OFFSET. `aliases` include BVH-style names ("hip", "chest", etc.) used
    by older toolchains; `name` is always the canonical SL name ("mPelvis").
    `support` is "base" (core animation bone) or "extended" (Bento add-on).
    """
    name: str
    aliases: List[str] = field(default_factory=list)
    pos: Vec3 = (0.0, 0.0, 0.0)
    rot: Vec3 = (0.0, 0.0, 0.0)
    scale: Vec3 = (1.0, 1.0, 1.0)
    pivot: Vec3 = (0.0, 0.0, 0.0)
    end: Vec3 = (0.0, 0.0, 0.0)           # bone tip — used for BVH End Site
    group: str = ""
    support: str = "base"
    parent: Optional["Bone"] = None
    children: List["Bone"] = field(default_factory=list)

    def walk(self) -> Iterable["Bone"]:
        """Depth-first traversal including self."""
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass(slots=True)
class Skeleton:
    root: Bone
    by_name: Dict[str, Bone]

    # Loading ----------------------------------------------------------------

    @classmethod
    def load_bundled(cls) -> "Skeleton":
        """Load the avatar_skeleton.xml bundled with the package."""
        data = files("opensim_anim.data").joinpath("avatar_skeleton.xml").read_text()
        return cls._from_xml_text(data)

    @classmethod
    def load(cls, path: str | Path) -> "Skeleton":
        return cls._from_xml_text(Path(path).read_text())

    @classmethod
    def _from_xml_text(cls, text: str) -> "Skeleton":
        root_elt = ET.fromstring(text)
        # The file wraps everything in <linden_skeleton>; the first <bone>
        # child is mPelvis and is the true root of the hierarchy.
        bone_elts = [c for c in root_elt if c.tag == "bone"]
        if not bone_elts:
            raise ValueError("skeleton XML has no <bone> root")
        root_bone = cls._parse_bone(bone_elts[0], parent=None)
        by_name: Dict[str, Bone] = {}
        for b in root_bone.walk():
            by_name[b.name] = b
            for alias in b.aliases:
                # Aliases map to the same bone; later aliases overwrite
                # earlier ones if there's a clash (shouldn't happen in v2.0).
                by_name.setdefault(alias, b)
        return cls(root=root_bone, by_name=by_name)

    @staticmethod
    def _parse_bone(elt: ET.Element, parent: Optional[Bone]) -> Bone:
        name = elt.get("name") or ""
        aliases = (elt.get("aliases") or "").split()
        bone = Bone(
            name=name,
            aliases=aliases,
            pos=_parse_triple(elt.get("pos")),
            rot=_parse_triple(elt.get("rot")),
            scale=_parse_triple(elt.get("scale"), default=(1.0, 1.0, 1.0)),
            pivot=_parse_triple(elt.get("pivot")),
            end=_parse_triple(elt.get("end")),
            group=elt.get("group") or "",
            support=elt.get("support") or "base",
            parent=parent,
        )
        for child in elt:
            if child.tag == "bone":
                bone.children.append(Skeleton._parse_bone(child, parent=bone))
            # <collision_volume> children are intentionally skipped — they
            # affect physics in-world but aren't part of the animation skeleton.
        return bone

    # Queries ----------------------------------------------------------------

    def get(self, name: str) -> Optional[Bone]:
        """Look up a bone by canonical name or alias. Returns None if absent."""
        return self.by_name.get(name)

    def required_bones(self, names: Iterable[str]) -> List[Bone]:
        """Return `names` plus every ancestor back to the root, deduped, in
        hierarchy order (root first). Used to prune the BVH hierarchy to the
        minimum tree that covers every animated joint without breaking the
        parent chain.
        """
        wanted: set[Bone] = set()
        for n in names:
            b = self.get(n)
            if b is None:
                continue
            cur: Optional[Bone] = b
            while cur is not None:
                wanted.add(cur)
                cur = cur.parent
        # Return in hierarchy (pre-order) sequence for stable output.
        return [b for b in self.root.walk() if b in wanted]
