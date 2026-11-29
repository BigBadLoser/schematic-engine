"""A disk cache of the solver's answers, so a build whose plan and solver have not changed does not solve again.

The key is a hash of everything the answer depends on: the plan, the symbols (geometry, orientations, positions), the nets,
the gap and pitch, the hint, the seed list, the deterministic budget and the source text of the solver, the plan module
and the placement model. A change to any of them is a miss; ``KICAD_AI_LADDER_CACHE=0`` turns the cache off (and the pose cache below). The entry
holds the placements, the wires the solver drew (``Placements.wires``), the status and the solver's own statistics, as JSON
that reads back to equal objects.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import pickle
import sys
from pathlib import Path
from typing import Any

from . import env

CACHE_ENV = "KICAD_AI_LADDER_CACHE"
CACHE_ONLY_ENV = "KICAD_AI_LADDER_CACHE_ONLY"      # "1": a miss is an error (cache miss), not a solve: asks whether an answer is stored
MISS = "cache miss"
SOURCES = ("backend/schematic/ladder_solve.py", "backend/schematic/ladder_plan.py", "backend/schematic/placement_refinement.py")


# What ``ladder.engine_pose`` (a replay of the recorded refinement) executes: the refinement and the orientation module it
# imports (its only repo imports), the replay driver, and this file (the stored format). More source here is only more misses.
POSE_SOURCES = ("backend/schematic/placement_refinement.py", "backend/schematic/orientation.py",
                "scripts/ci/sandbox/sbx/placement_replay.py", "scripts/ci/sandbox/sbx/placement_cache.py")


def enabled() -> bool:
    return os.environ.get(CACHE_ENV, "1") != "0"


def directory() -> Path:
    return env.WORK_DIR / "cache" / "placements"


def source_digest() -> str:
    digest = hashlib.sha256()
    for name in SOURCES:
        digest.update((env.REPO_ROOT / name).read_bytes())
    return digest.hexdigest()


def key(plan: Any, symbols: Any, nets: Any, *, gap_mm: float, pitch_mm: float, hint: Any, seeds: Any, budget: float, variant: str = "") -> str:
    """The hash of what an answer depends on; raises for inputs that are not real (a stand-in plan has no ``to_json``)."""
    digest = hashlib.sha256()
    parts = (json.dumps(plan.to_json(), sort_keys=True), repr(tuple(symbols)), repr(tuple(nets)), repr((gap_mm, pitch_mm)),
             repr(sorted((ref, repr(place)) for ref, place in (hint or {}).items())), repr(tuple(seeds) if seeds else None),
             repr(float(budget)), source_digest())
    if variant:
        parts = (*parts, variant)
    for part in parts:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:32]


def _route(route: Any) -> dict[str, Any]:
    return {"points": [list(p) for p in route.points], "bends": route.bends, "length": route.length, "pins": list(route.pins)}


def encode(placements: Any, status: str) -> dict[str, Any]:
    wires = {}
    for net, given in sorted((getattr(placements, "wires", None) or {}).items()):
        many = not hasattr(given, "points")
        wires[net] = {"many": many, "routes": [_route(r) for r in (given if many else [given])]}
    return {
        "status": status,
        "solver": getattr(placements, "solver", "cp-sat"),
        "placements": {ref: {"position": list(p.position), "rotation": p.orientation.rotation, "mirror": p.orientation.mirror}
                       for ref, p in sorted(placements.items())},
        "wires": wires,
        "timing": getattr(placements, "timing", None),
        "deterministic_time": getattr(placements, "deterministic_time", None),
        "stats": getattr(placements, "stats", None),
    }


def decode(document: dict[str, Any]) -> Any:
    from backend.schematic.ladder_solve import Placements
    from backend.schematic.orientation import Orientation
    from backend.schematic.placement_refinement import Placement, Route

    wires = {}
    for net, item in document["wires"].items():
        routes = [Route(tuple(tuple(p) for p in r["points"]), r["bends"], r["length"], tuple(r["pins"])) for r in item["routes"]]
        wires[net] = routes if item["many"] else routes[0]
    result = Placements({ref: Placement(tuple(v["position"]), Orientation(v["rotation"], v["mirror"]))
                         for ref, v in document["placements"].items()}, solver=document["solver"], wires=wires)
    result.status = document["status"]
    result.timing = document["timing"]
    result.deterministic_time = document["deterministic_time"]
    result.stats = document["stats"] or {}
    return result


def load(name: str) -> Any | None:
    path = directory() / f"{name}.json"
    try:
        return decode(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError):
        return None


def store(name: str, placements: Any, status: str) -> None:
    folder = directory()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.json"
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(encode(placements, status), sort_keys=True, default=str), encoding="utf-8")
    os.replace(temporary, path)


# --- the engine's pose of a recorded circuit (``ladder.engine_pose``) -------------------------------------------------

def pose_directory() -> Path:
    return env.WORK_DIR / "cache" / "poses"


def _stable(value: Any) -> None:
    """Raises for a value whose ``repr`` is not the same from one process to the next (a set; an object printed by address)."""
    if isinstance(value, (set, frozenset)):
        raise ValueError("a set has no stable repr")
    if isinstance(value, dict):
        for k, v in value.items():
            _stable(k)
            _stable(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _stable(v)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        for f in dataclasses.fields(value):
            _stable(getattr(value, f.name))


def pose_source_digest() -> str:
    digest = hashlib.sha256()
    for name in POSE_SOURCES:
        digest.update(name.encode("utf-8") + b"\x00")
        digest.update((env.REPO_ROOT / name).read_bytes())
    return digest.hexdigest()


def pose_key(circuit: Any) -> str:
    """The hash of what the engine pose depends on: the recorded circuit (every call it holds, arguments and keyword
    arguments, as ``repr``), the source of every module the replay runs, and the Python version (float formatting and
    ``round`` are the interpreter's). Raises for a circuit without a stable ``repr``."""
    _stable(circuit)
    text = repr(circuit)
    if " object at 0x" in text or " at 0x" in text:
        raise ValueError("the circuit has an object printed by address")
    digest = hashlib.sha256()
    for part in (text, pose_source_digest(), "%d.%d" % sys.version_info[:2]):
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()[:32]


def load_pose(name: str) -> list[Any] | None:
    """The stored symbols, equal to the ones replayed (pickled: tuples, floats and dataclasses read back as they were)."""
    try:
        document = pickle.loads((pose_directory() / f"{name}.pkl").read_bytes())
        if document["key"] != name:
            return None
        return list(document["symbols"])
    except Exception:                    # no file, a torn or stale one, a class that changed: a miss
        return None


def store_pose(name: str, symbols: Any) -> None:
    folder = pose_directory()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.pkl"
    temporary = path.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_bytes(pickle.dumps({"key": name, "symbols": list(symbols)}, protocol=4))
    os.replace(temporary, path)
