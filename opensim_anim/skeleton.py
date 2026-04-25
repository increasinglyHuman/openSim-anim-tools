"""
skeleton — SL Bento skeleton loader and JSON serializer.

Depends on: stdlib (xml.etree, importlib.resources, json, importlib.metadata)
Depended on by: bvh_writer (BVH hierarchy/offsets), cli (opensim-skeleton command)

Parses avatar_skeleton.xml into a tree of `Bone` nodes. The bundled copy
(`opensim_anim/data/avatar_skeleton.xml`) is v2.0 from the Firestorm viewer
and is loaded by default; callers can override with a path.

Also provides JSON export (per ADR-002) for downstream tools that need a
ground-truth Bento skeleton reference without running Python or parsing XML.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version as _pkg_version
from importlib.resources import files
from pathlib import Path
from typing import ClassVar, Dict, Iterable, List, Optional, Set, Tuple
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

    def to_dict(self, *, parent_name: Optional[str] = None) -> dict:
        """Serialize this bone to a JSON-friendly dict (ADR-002 schema v1.0).

        `parent_name` is supplied by the caller (typically `Skeleton.to_dict`)
        so filtered exports — `--base-only` or `--subtree` — can rewrite the
        parent reference to the nearest visible ancestor (or None for export
        roots), keeping the output's parent chain self-consistent.
        """
        return {
            "name": self.name,
            "aliases": list(self.aliases),
            "parent": parent_name,
            "support": self.support,
            "group": self.group,
            "pos": list(self.pos),
            "rot": list(self.rot),
            "scale": list(self.scale),
            "pivot": list(self.pivot),
            "end": list(self.end),
        }


def _library_version() -> str:
    """Return the installed package's version, or a development sentinel."""
    try:
        return f"opensim-anim-tools {_pkg_version('opensim-anim-tools')}"
    except PackageNotFoundError:
        return "opensim-anim-tools (development)"


@dataclass(slots=True)
class Skeleton:
    root: Bone
    by_name: Dict[str, Bone]
    # Source provenance — populated by load() / load_bundled(). source_file
    # is basename-only (no filesystem path leak in exports).
    source_file: str = "avatar_skeleton.xml"
    # LL skeleton format version, read from the XML's root <linden_skeleton>
    # version="..." attribute. Distinct from the JSON SCHEMA_VERSION below.
    skeleton_format_version: str = "2.0"

    # JSON schema we own — bumped on breaking changes to the export shape.
    SCHEMA_VERSION: ClassVar[str] = "1.0"

    # Loading ----------------------------------------------------------------

    @classmethod
    def load_bundled(cls) -> "Skeleton":
        """Load the avatar_skeleton.xml bundled with the package."""
        data = files("opensim_anim.data").joinpath("avatar_skeleton.xml").read_text()
        skel = cls._from_xml_text(data)
        skel.source_file = "avatar_skeleton.xml"
        return skel

    @classmethod
    def load(cls, path: str | Path) -> "Skeleton":
        p = Path(path)
        skel = cls._from_xml_text(p.read_text())
        skel.source_file = p.name
        return skel

    @classmethod
    def _from_xml_text(cls, text: str) -> "Skeleton":
        root_elt = ET.fromstring(text)
        # The file wraps everything in <linden_skeleton version="X.Y">; the
        # first <bone> child is mPelvis and is the true root of the hierarchy.
        skeleton_format_version = root_elt.get("version") or "unknown"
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
        return cls(
            root=root_bone,
            by_name=by_name,
            skeleton_format_version=skeleton_format_version,
        )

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

    # JSON serialization (ADR-002) -------------------------------------------

    def _iter_filtered(
        self,
        *,
        base_only: bool = False,
        subtree: Optional[List[str]] = None,
    ) -> Iterable[Bone]:
        """Pre-order traversal honoring the export filter flags.

        With `subtree`, each named bone is treated as an export root and only
        its descendants are emitted — ancestors are NOT pulled in (consumers
        can pass multiple roots if they want context).
        """
        if subtree:
            roots = [b for n in subtree if (b := self.get(n)) is not None]
        else:
            roots = [self.root]
        seen: Set[int] = set()  # id() — Bone is unhashable across slots+eq=False
        for r in roots:
            for b in r.walk():
                if id(b) in seen:
                    continue
                if base_only and b.support != "base":
                    continue
                seen.add(id(b))
                yield b

    def _nearest_visible_ancestor(
        self, b: Bone, visible_names: Set[str]
    ) -> Optional[Bone]:
        """Walk up `b`'s parent chain until we find a bone in `visible_names`.

        Used by `to_dict` to bridge gaps when filters exclude intermediate
        bones (e.g. `--base-only` removes Bento spine bones; mTorso's stored
        parent is mSpine2, but in the export mTorso should reference mPelvis).
        """
        cur = b.parent
        while cur is not None:
            if cur.name in visible_names:
                return cur
            cur = cur.parent
        return None

    def to_dict(
        self,
        *,
        base_only: bool = False,
        subtree: Optional[List[str]] = None,
        include_timestamp: bool = False,
    ) -> dict:
        """Serialize the skeleton to a JSON-friendly dict (ADR-002 schema v1.0).

        :param base_only: drop Bento "extended" bones (face, fingers, wings,
            tail, extra spine). Useful for legacy non-Bento targets.
        :param subtree: list of bone names; export each named bone and its
            descendants only. Ancestors are not included.
        :param include_timestamp: add a UTC `exportedAt` field. Off by default
            so regenerated fixtures are bit-for-bit reproducible.
        """
        bones = list(self._iter_filtered(base_only=base_only, subtree=subtree))
        visible_names: Set[str] = {b.name for b in bones}

        source: dict = {
            "file": self.source_file,
            "skeletonFormatVersion": self.skeleton_format_version,
            "libraryVersion": _library_version(),
        }
        if include_timestamp:
            from datetime import datetime, timezone

            source["exportedAt"] = (
                datetime.now(timezone.utc).isoformat(timespec="seconds")
            )

        bone_dicts: List[dict] = []
        for b in bones:
            parent = self._nearest_visible_ancestor(b, visible_names)
            bone_dicts.append(
                b.to_dict(parent_name=parent.name if parent else None)
            )

        return {
            "schemaVersion": self.SCHEMA_VERSION,
            "format": "OpenSim/SL Bento Skeleton",
            "source": source,
            "coordinateSystem": {
                "up": "Z",
                "forward": "X",
                "handedness": "right",
                "units": "meters",
            },
            "bones": bone_dicts,
        }

    def to_json(
        self,
        *,
        indent: Optional[int] = 2,
        base_only: bool = False,
        subtree: Optional[List[str]] = None,
        include_timestamp: bool = False,
    ) -> str:
        """Render `to_dict()` output as a JSON string."""
        return json.dumps(
            self.to_dict(
                base_only=base_only,
                subtree=subtree,
                include_timestamp=include_timestamp,
            ),
            indent=indent,
        )

    @classmethod
    def from_dict(cls, d: dict) -> "Skeleton":
        """Reverse of `to_dict`. Validates schema version, rebuilds the tree.

        Two-pass build: create all `Bone` objects first, then resolve parent
        links — handles arbitrary bone ordering in the input list.
        """
        schema = d.get("schemaVersion")
        if schema != cls.SCHEMA_VERSION:
            raise ValueError(
                f"unsupported skeleton schemaVersion: {schema!r} "
                f"(this library understands {cls.SCHEMA_VERSION!r})"
            )

        bone_data = d.get("bones") or []
        if not bone_data:
            raise ValueError("schema has no bones")

        bones_by_name: Dict[str, Bone] = {}
        for entry in bone_data:
            b = Bone(
                name=entry["name"],
                aliases=list(entry.get("aliases", [])),
                pos=tuple(entry.get("pos", (0.0, 0.0, 0.0))),
                rot=tuple(entry.get("rot", (0.0, 0.0, 0.0))),
                scale=tuple(entry.get("scale", (1.0, 1.0, 1.0))),
                pivot=tuple(entry.get("pivot", (0.0, 0.0, 0.0))),
                end=tuple(entry.get("end", (0.0, 0.0, 0.0))),
                group=entry.get("group", ""),
                support=entry.get("support", "base"),
            )
            bones_by_name[b.name] = b

        root: Optional[Bone] = None
        for entry in bone_data:
            b = bones_by_name[entry["name"]]
            parent_name = entry.get("parent")
            if parent_name is None:
                if root is not None:
                    raise ValueError(
                        f"multiple root bones: {root.name!r} and {b.name!r}"
                    )
                root = b
            else:
                parent = bones_by_name.get(parent_name)
                if parent is None:
                    raise ValueError(
                        f"bone {b.name!r} references unknown parent {parent_name!r}"
                    )
                b.parent = parent
                parent.children.append(b)

        if root is None:
            raise ValueError("no root bone (every bone has a parent reference)")

        by_name = dict(bones_by_name)
        for b in bones_by_name.values():
            for alias in b.aliases:
                by_name.setdefault(alias, b)

        src = d.get("source", {})
        return cls(
            root=root,
            by_name=by_name,
            source_file=src.get("file", "unknown"),
            skeleton_format_version=src.get("skeletonFormatVersion", "unknown"),
        )
