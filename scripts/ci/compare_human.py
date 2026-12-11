"""Measure the engine's sheets beside the human-drawn originals, restricted to the same parts.

    python scripts/ci/compare_human.py [--only SHEET,...] [--demos-dir DIR] [--out docs/specs/human-comparison.md]
                                       [--pictures DIR] [--picture-count 4]

For every sheet of the gate (``check_all.SHEETS``) the newest build under ``$SBX_WORK_DIR/runs/*-check-<sheet>`` that has a
drawing is read, and so is the human sheet it was made from (``sbx.corpus.CIRCUITS`` and ``sbx.demos.DEMOS`` say which file;
the demos need KiCad's demo folder: ``--demos-dir`` or ``$KICAD_DEMOS_DIR``). The engine's sheet is usually one part of a larger
human sheet, so both are cut down to the *same reference designators* (those of the engine's drawing that the human sheet
also has): the human side keeps those symbols, the wire that joins them and the power symbols that sit on that wire.

Measured on each (units mm):

* bounding box of the symbol bodies (width, height, area), parts per 100 mm2, aspect ratio (width / height); the extent of
  bodies and wires together;
* wire length, corners, corners per wire group and per 100 mm of wire, crossings (the checker of ``sbx.kpi``);
* nearest-neighbour distance between body centres (median over parts, minimum);
* pitch of two-pin parts that stand side by side on one horizontal wire (median, minimum);
* power symbols, distinct power nets and symbols per power net;
* the fraction of wire groups joining two or more parts that are one straight segment;
* parts on the sheet's main row (see ``main_row``).

Definitions that need a choice are in the docstrings of ``restrict_wires`` (how the human wire is cut), ``hang_pitches`` and
``main_row``. Nothing here names a circuit, a part or a net. The engine is not changed; this only reads files.
Run with the sandbox's Python or any Python 3.13 (``--pictures`` needs PIL, ``kicad-cli`` and Node with Playwright).
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import re
import statistics
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SANDBOX = REPO / "scripts" / "ci" / "sandbox"
SNAPSHOT = SANDBOX / "corpus_snapshot"
EXPECTED = REPO / "tests" / "fixtures" / "check_all" / "expected.json"
for entry in (str(SANDBOX), str(REPO / "scripts" / "ci"), str(REPO)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from sbx import corpus, demos, env, kpi  # noqa: E402
from backend.schematic.page_fit import drawing_extent  # noqa: E402
from backend.schematic.kicad_geometry import _children, _one, measured_scene_from_kicad, parse_kicad_sexpr  # noqa: E402

Point = tuple[float, float]
Segment = tuple[Point, Point]
Rect = tuple[float, float, float, float]
EPS = 1e-4
POWER_REACH_MM = 30.0       # a power symbol is kept when its wire is this close (along the wire) to the kept parts' wire
MATCH_MIN = 0.6             # the human sheet must have this fraction of the engine's references, or the sheet is unmatched


def pt(x: float, y: float) -> Point:
    return (round(float(x), 4), round(float(y), 4))


def base_ref(owner: str) -> str:
    """``U5:2`` (unit 2 of U5) is part ``U5``."""
    return owner.split(":", 1)[0]


# ---------------------------------------------------------------------------------------------------------------------
# a drawing read from a file


@dataclass
class Drawing:
    bodies: dict[str, Rect] = field(default_factory=dict)                       # part instance -> body box
    pins: dict[str, tuple[Point, str]] = field(default_factory=dict)            # "REF.PIN" -> (tip, instance), parts only
    power_pins: dict[str, tuple[Point, str, str]] = field(default_factory=dict)  # token -> (tip, symbol, net name)
    wires: list[Segment] = field(default_factory=list)
    junctions: list[Point] = field(default_factory=list)
    labels: list[Point] = field(default_factory=list)                           # where a net label is attached (a wire may end there)

    def refs(self) -> set[str]:
        return {base_ref(owner) for owner in self.bodies}


def load_drawing(path: Path) -> Drawing:
    scene, _ = measured_scene_from_kicad(path)
    drawing = Drawing()
    powers: set[str] = set()
    for item in scene.items:
        kind = getattr(item.kind, "value", str(item.kind))
        b = item.bounds
        if kind == "power_graphic":
            powers.add(item.owner)
        elif item.owner.startswith("#"):
            powers.add(item.owner)
    for item in scene.items:
        kind = getattr(item.kind, "value", str(item.kind))
        b = item.bounds
        if kind == "wire" and item.segment is not None:
            (x1, y1), (x2, y2) = item.segment
            drawing.wires.append((pt(x1, y1), pt(x2, y2)))
        elif kind == "junction":
            drawing.junctions.append(pt((b.left + b.right) / 2, (b.top + b.bottom) / 2))
        elif kind == "pin_endpoint" and item.id.endswith(":terminal"):
            token = item.id[: -len(":terminal")]
            if item.owner in powers:
                drawing.power_pins[token] = (pt(b.left, b.top), item.owner, item.net or "")
            else:
                drawing.pins[token] = (pt(b.left, b.top), item.owner)
        elif kind == "body" and item.owner not in powers:
            drawing.bodies[item.owner] = (b.left, b.top, b.right, b.bottom)
    doc = parse_kicad_sexpr(path.read_text(encoding="utf-8"))
    for tag in ("label", "global_label", "hierarchical_label"):
        for label in _children(doc, tag):
            at = _one(label, "at")
            if at is not None:
                drawing.labels.append(pt(at[1], at[2]))
    return drawing


# ---------------------------------------------------------------------------------------------------------------------
# the wire between the kept parts


class Graph:
    """The wires as a graph of points: wires are cut at every pin tip, junction, wire end and contact, and joined there."""

    def __init__(self, wires: list[Segment], junctions: list[Point], extra_points: set[Point]) -> None:
        merged = kpi.merge_segments(wires)
        cuts: list[set[Point]] = [{pt(*s[0]), pt(*s[1])} for s in merged]
        for index, segment in enumerate(merged):
            for point in extra_points:
                if kpi._on_segment(point, segment):
                    cuts[index].add(point)
        horizontals = [i for i, s in enumerate(merged) if kpi._is_horizontal(s)]
        verticals = [i for i, s in enumerate(merged) if not kpi._is_horizontal(s)]
        for i in horizontals:
            for j in verticals:
                found = kpi._contact(merged[i], merged[j])
                if found is None:
                    continue
                point, how = found
                if how == "cross" and not any(math.dist(point, j_) <= kpi.JUNCTION_RADIUS for j_ in junctions):
                    continue
                cuts[i].add(pt(*point))
                cuts[j].add(pt(*point))
        self.adjacent: dict[Point, dict[Point, float]] = {}
        for index, points in enumerate(cuts):
            ordered = sorted(points)
            for a, b in zip(ordered, ordered[1:]):
                length = abs(a[0] - b[0]) + abs(a[1] - b[1])
                self.adjacent.setdefault(a, {})[b] = length
                self.adjacent.setdefault(b, {})[a] = length

    def distances(self, sources: set[Point]) -> dict[Point, float]:
        best = {p: 0.0 for p in sources}
        queue = [(0.0, p) for p in sources]
        heapq.heapify(queue)
        while queue:
            distance, point = heapq.heappop(queue)
            if distance > best.get(point, math.inf):
                continue
            for other, length in self.adjacent.get(point, {}).items():
                if distance + length < best.get(other, math.inf):
                    best[other] = distance + length
                    heapq.heappush(queue, (distance + length, other))
        return best

    def pruned(self, terminals: set[Point]) -> dict[Point, set[Point]]:
        """The graph without dead ends: a wire that leads only to a free end or to a point that is not a terminal is cut
        back to the last point that is needed (a terminal, or a junction of two kept branches)."""
        graph = {p: set(near) for p, near in self.adjacent.items()}
        queue = [p for p, near in graph.items() if len(near) <= 1 and p not in terminals]
        while queue:
            point = queue.pop()
            if point not in graph or point in terminals or len(graph[point]) > 1:
                continue
            for other in graph.pop(point):
                graph[other].discard(point)
                if len(graph[other]) <= 1 and other not in terminals:
                    queue.append(other)
        return {p: near for p, near in graph.items() if near}


def segments_of(graph: dict[Point, set[Point]]) -> list[Segment]:
    seen = {(a, b) if a <= b else (b, a) for a, near in graph.items() for b in near}
    return kpi.merge_segments(sorted(seen)) if seen else []


def restrict_wires(drawing: Drawing, refs: set[str]) -> tuple[list[Segment], dict[str, tuple[Point, str, str]]]:
    """The wire and power symbols that belong to the parts ``refs``.

    A part's pin tips are terminals; every wire of the sheet is cut into a graph and cut back from its dead ends, so what is
    left is the wire that joins the kept pins to each other (a wire that runs on to a part that is not kept is trimmed at the
    last kept pin or branch). A power symbol is kept when its pin tip is on that wire, or within ``POWER_REACH_MM`` of it along
    the wire (the human often puts one at the end of a rail); the wire to it is kept too. A wire that ends on a net label is
    kept the same way (the label is a terminal if within ``POWER_REACH_MM``)."""
    kept_pins = {t: v for t, v in drawing.pins.items() if base_ref(v[1]) in refs}
    tips = {v[0] for v in kept_pins.values()}
    power_tips = {v[0] for v in drawing.power_pins.values()}
    label_tips = set(drawing.labels)
    graph = Graph(drawing.wires, drawing.junctions, tips | power_tips | label_tips)
    first = graph.pruned(tips)
    reach = graph.distances(set(first) | tips)
    kept_power = {
        t: v for t, v in drawing.power_pins.items()
        if reach.get(v[0], math.inf) <= POWER_REACH_MM or v[0] in tips
    }
    kept_labels = {p for p in label_tips if reach.get(p, math.inf) <= POWER_REACH_MM}
    final = graph.pruned(tips | {v[0] for v in kept_power.values()} | kept_labels)
    return segments_of(final), kept_power


# ---------------------------------------------------------------------------------------------------------------------
# the measures


def nearest_neighbour(centres: dict[str, Point]) -> tuple[float | None, float | None]:
    """(median over parts of the distance to the nearest other part, the smallest such distance), body centre to body centre."""
    if len(centres) < 2:
        return None, None
    nearest = []
    for name, (x, y) in centres.items():
        nearest.append(min(math.hypot(x - ox, y - oy) for other, (ox, oy) in centres.items() if other != name))
    return statistics.median(nearest), min(nearest)


def hang_pitches(two_pin: dict[str, tuple[Point, Point]], segments: list[Segment]) -> list[float]:
    """Distances between neighbouring two-pin parts that hang off one horizontal wire.

    A part hangs when its two pins are one above the other (same x) and one pin tip is on the wire, or on a vertical wire that
    runs from the tip away from the part to the horizontal wire (a drop). Two parts are neighbours when they hang on the same
    horizontal wire on the same side (the part above it, or below it). The pitch is the difference of their x."""
    horizontals = [s for s in segments if kpi._is_horizontal(s)]
    verticals = [s for s in segments if not kpi._is_horizontal(s)]
    groups: dict[tuple[int, int], list[float]] = {}
    for _name, (a, b) in two_pin.items():
        if abs(a[0] - b[0]) > EPS or abs(a[1] - b[1]) < EPS:
            continue
        for tip, other in ((a, b), (b, a)):
            anchors = [tip]
            for vertical in verticals:
                if kpi._on_segment(tip, vertical):
                    anchors += [e for e in vertical if (e[1] - tip[1]) * (other[1] - tip[1]) < -EPS]
            for anchor in anchors:
                for index, segment in enumerate(horizontals):
                    if kpi._on_segment(anchor, segment):
                        groups.setdefault((index, 1 if other[1] > anchor[1] else -1), []).append(tip[0])
    pitches: list[float] = []
    for xs in groups.values():
        xs = sorted(set(xs))
        pitches.extend(round(y - x, 4) for x, y in zip(xs, xs[1:]))
    return pitches


def main_row(two_pin: dict[str, tuple[Point, Point]], pins: dict[str, tuple[Point, str]], segments: list[Segment]) -> dict:
    """A rough 'on one rail' measure. The main row is the y that carries the most horizontal wire (lengths summed over the
    horizontal wires at that y, to 0.1 mm). Two numbers: ``axis``, two-pin parts whose two pins are both on that y (the part
    stands in the row), and ``touch``, parts with at least one pin tip on a horizontal wire at that y (it stands in the row
    or hangs off it)."""
    length: dict[float, float] = {}
    for segment in segments:
        if kpi._is_horizontal(segment):
            y = round(segment[0][1], 1)
            length[y] = length.get(y, 0.0) + kpi._length(segment)
    if not length:
        return {"y": None, "axis": 0, "touch": 0}
    y = max(length, key=lambda k: (length[k], -k))
    row = [s for s in segments if kpi._is_horizontal(s) and round(s[0][1], 1) == y]
    axis = sum(1 for a, b in two_pin.values() if abs(round(a[1], 1) - y) < 0.06 and abs(round(b[1], 1) - y) < 0.06)
    touching = {
        base_ref(owner) for tip, owner in pins.values() if any(kpi._on_segment(tip, s) for s in row)
    }
    return {"y": y, "axis": axis, "touch": len(touching)}


def measure(drawing: Drawing, refs: set[str]) -> dict:
    """Every metric of one drawing restricted to ``refs``."""
    bodies = {o: r for o, r in drawing.bodies.items() if base_ref(o) in refs}
    pins = {t: v for t, v in drawing.pins.items() if base_ref(v[1]) in refs}
    segments, power = restrict_wires(drawing, refs)
    out: dict = {"parts": len({base_ref(o) for o in bodies}), "instances": len(bodies)}
    if not bodies:
        return out
    left, top = min(r[0] for r in bodies.values()), min(r[1] for r in bodies.values())
    right, bottom = max(r[2] for r in bodies.values()), max(r[3] for r in bodies.values())
    width, height = right - left, bottom - top
    out.update(box=(round(left, 2), round(top, 2), round(right, 2), round(bottom, 2)), width=width, height=height,
               area=width * height, density=out["parts"] / (width * height) * 100 if width * height > 0 else None,
               aspect=width / height if height > EPS else None)

    geometry = kpi.Geometry(wires=segments, junctions=list(drawing.junctions),
                            pins={**{t: (v[0], v[1]) for t, v in pins.items()}, **{t: (v[0], v[1]) for t, v in power.items()}},
                            bodies=[(o, r) for o, r in bodies.items()])
    by_tip: dict[Point, list[str]] = {}
    for token, (tip, _owner) in geometry.pins.items():
        by_tip.setdefault(tip, []).append(token)
    graph = Graph(segments, drawing.junctions, set(by_tip)) if segments else None
    groups: list[tuple[set[Point], list[Segment]]] = []
    if graph is not None:
        unseen = set(graph.adjacent)
        while unseen:
            start = unseen.pop()
            stack, component = [start], {start}
            while stack:
                for other in graph.adjacent[stack.pop()]:
                    if other not in component:
                        component.add(other)
                        stack.append(other)
            unseen -= component
            groups.append((component, segments_of({p: set(graph.adjacent[p]) for p in component})))
    nets = {f"w{i}": [t for p in points for t in by_tip.get(p, ())] for i, (points, _) in enumerate(groups)}
    checked = kpi.compute(geometry, nets)
    drawn = len(groups)
    out.update(
        wire=checked["wire_length_mm"], corners=checked["corners"], crossings=checked["crossings"], wire_groups=drawn,
        corners_per_group=checked["corners"] / drawn if drawn else None,
        corners_per_100mm=checked["corners"] / checked["wire_length_mm"] * 100 if checked["wire_length_mm"] else None,
        extent_width=checked["extent_width_mm"], extent_height=checked["extent_height_mm"],
    )
    # the straight fraction: wire groups that join two or more parts (not a part to a power symbol), one segment each
    joins = [(points, segs) for points, segs in groups
             if len({base_ref(geometry.pins[t][1]) for p in points for t in by_tip.get(p, ()) if t in pins}) >= 2]
    out["joins"] = len(joins)
    out["straight"] = sum(1 for _, segs in joins if len(segs) == 1)
    out["straight_fraction"] = out["straight"] / len(joins) if joins else None

    centres = {o: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2) for o, r in bodies.items()}
    out["nn_median"], out["nn_min"] = nearest_neighbour(centres)
    pin_tips: dict[str, list[Point]] = {}
    for tip, owner in pins.values():
        pin_tips.setdefault(owner, []).append(tip)
    two_pin = {o: (tips[0], tips[1]) for o, tips in pin_tips.items() if len(tips) == 2 and o in bodies}
    pitches = hang_pitches(two_pin, segments)
    out["pitch_n"] = len(pitches)
    out["pitch_median"] = statistics.median(pitches) if pitches else None
    out["pitch_min"] = min(pitches) if pitches else None
    symbols_by_net: dict[str, set[str]] = {}
    for _tip, symbol, net in power.values():
        symbols_by_net.setdefault(net or "?", set()).add(symbol)
    out["power_symbols"] = sum(len(s) for s in symbols_by_net.values())
    out["power_nets"] = len(symbols_by_net)
    out["power_per_net"] = out["power_symbols"] / len(symbols_by_net) if symbols_by_net else None
    row = main_row(two_pin, pins, segments)
    out["row_y"], out["row_axis"], out["row_touch"] = row["y"], row["axis"], row["touch"]
    out["segments"] = segments
    return out


# ---------------------------------------------------------------------------------------------------------------------
# which files


def engine_build(sheet: str) -> Path | None:
    """The newest build of ``sheet`` that has a drawing, under ``$SBX_WORK_DIR/runs``."""
    found = None
    for run in sorted(env.RUNS_DIR.glob(f"*-check-{sheet}")):
        hits = sorted(run.glob("artifacts/*/mcu_smoke.kicad_sch"))
        if hits:
            found = hits[-1]
    return found


def human_sheet(sheet: str, demos_dir: Path | None) -> tuple[Path | None, str]:
    if sheet in demos.DEMOS:
        if demos_dir is None:
            return None, "KiCad's demo folder not found (give --demos-dir or $KICAD_DEMOS_DIR)"
        path = demos_dir / demos.DEMOS[sheet].sheet
    else:
        path = SNAPSHOT / corpus.CIRCUITS[sheet.removeprefix("corpus_")].sheet
    return (path, "") if path.is_file() else (None, f"{path} not found")


def run_stamp(build: Path) -> str:
    return build.parents[2].name.split("-check-")[0]


def compare_sheet(sheet: str, demos_dir: Path | None) -> dict:
    result: dict = {"sheet": sheet}
    build = engine_build(sheet)
    if build is None:
        result["unmatched"] = "no engine drawing in the newest gate build (the sheet did not build)"
        return result
    result["build"], result["stamp"] = build, run_stamp(build)
    path, why = human_sheet(sheet, demos_dir)
    if path is None:
        result["unmatched"] = why
        return result
    result["human_path"] = path
    engine, human = load_drawing(build), load_drawing(path)
    wanted = engine.refs()
    shared = wanted & human.refs()
    result["engine_parts"], result["shared_parts"] = len(wanted), len(shared)
    result["missing"] = sorted(wanted - shared)
    if len(shared) < 2 or len(shared) < MATCH_MIN * len(wanted):
        result["unmatched"] = f"only {len(shared)} of {len(wanted)} references are on the human sheet"
        return result
    result["engine"], result["human"] = measure(engine, shared), measure(human, shared)
    full = kpi.compute(kpi.geometry_from_scene(measured_scene_from_kicad(build)[0]), {})
    recorded = (json.loads(EXPECTED.read_text(encoding="utf-8")) if EXPECTED.is_file() else {}).get(sheet) or {}
    result["gate_record"] = (
        "same as the gate record" if all(recorded.get(a) == full[b] for a, b in (("wire_mm", "wire_length_mm"), ("corners", "corners"), ("crossings", "crossings")))
        else f"DIFFERS from the gate record ({recorded.get('wire_mm')} mm, {recorded.get('corners')} corners)")
    result["refs"] = shared
    return result


# ---------------------------------------------------------------------------------------------------------------------
# the report


def fmt(value, digits: int = 1) -> str:
    return "-" if value is None else (f"{value:.{digits}f}" if isinstance(value, float) else str(value))


def ratio(result: dict, key: str) -> float | None:
    h, e = result["human"].get(key), result["engine"].get(key)
    return e / h if h and e is not None else None


def tables(results: list[dict]) -> str:
    good = [r for r in results if "engine" in r]
    out: list[str] = []

    def table(title: str, columns: list[tuple[str, str, int]], note: str = "") -> None:
        out.append(f"### {title}\n")
        if note:
            out.append(note + "\n")
        out.append("| sheet | " + " | ".join(c[0] for c in columns) + " |")
        out.append("|---|" + "---|" * len(columns))
        for r in good:
            cells = []
            for _label, key, digits in columns:
                if key == "parts":
                    cells.append(f"{r['shared_parts']}/{r['engine_parts']}")
                    continue
                h, e = r["human"].get(key), r["engine"].get(key)
                cells.append(f"{fmt(h, digits)} / {fmt(e, digits)}")
            out.append(f"| {r['sheet']} | " + " | ".join(cells) + " |")
        out.append("")

    table("Size (human / engine)", [("parts matched", "parts", 0), ("body width", "width", 1), ("body height", "height", 1),
                                     ("body area", "area", 0), ("parts per 100 mm2", "density", 2), ("aspect w/h", "aspect", 2),
                                     ("extent w (bodies+wire)", "extent_width", 1), ("extent h", "extent_height", 1)])
    table("Wire (human / engine)", [("wire mm", "wire", 1), ("corners", "corners", 0), ("wire groups", "wire_groups", 0),
                                     ("corners per group", "corners_per_group", 2), ("corners per 100 mm", "corners_per_100mm", 1),
                                     ("crossings", "crossings", 0)])
    table("Spacing (human / engine)", [("nearest centre, median", "nn_median", 1), ("nearest centre, min", "nn_min", 1),
                                        ("hang pitch, median", "pitch_median", 2), ("hang pitch, min", "pitch_min", 2),
                                        ("pitch pairs", "pitch_n", 0)])
    table("Shape (human / engine)", [("power symbols", "power_symbols", 0), ("power nets", "power_nets", 0),
                                      ("symbols per power net", "power_per_net", 2), ("part-joining wire groups", "joins", 0),
                                      ("straight", "straight", 0), ("straight fraction", "straight_fraction", 2),
                                      ("2-pin parts on main row axis", "row_axis", 0), ("parts touching main row", "row_touch", 0)])
    return "\n".join(out)


RATIO_KEYS = [("body width", "width"), ("body height", "height"), ("body area", "area"), ("parts per 100 mm2", "density"),
              ("aspect", "aspect"), ("wire mm", "wire"), ("corners", "corners"), ("corners per 100 mm", "corners_per_100mm"),
              ("corners per group", "corners_per_group"), ("crossings", "crossings"),
              ("nearest centre, median", "nn_median"), ("nearest centre, min", "nn_min"), ("hang pitch, median", "pitch_median"),
              ("power symbols", "power_symbols"), ("straight fraction", "straight_fraction"), ("parts touching main row", "row_touch")]


def medians(results: list[dict]) -> list[tuple[str, float | None, float | None, float | None, int]]:
    """For each metric: median over sheets of human, engine, and of the per-sheet ratio engine / human; the sheet count."""
    good = [r for r in results if "engine" in r]
    rows = []
    for label, key in RATIO_KEYS:
        pairs = [(r["human"].get(key), r["engine"].get(key)) for r in good]
        pairs = [(h, e) for h, e in pairs if h is not None and e is not None]
        ratios = [e / h for h, e in pairs if h]
        rows.append((label, statistics.median(h for h, _ in pairs) if pairs else None,
                     statistics.median(e for _, e in pairs) if pairs else None,
                     statistics.median(ratios) if ratios else None, len(ratios)))
    return rows


def median_table(results: list[dict]) -> str:
    lines = ["| metric | human median | engine median | median of engine/human | sheets |", "|---|---|---|---|---|"]
    for label, h, e, r, n in medians(results):
        lines.append(f"| {label} | {fmt(h, 2)} | {fmt(e, 2)} | {fmt(r, 2)} | {n} |")
    return "\n".join(lines)


def sheet_lines(results: list[dict]) -> str:
    lines = ["| sheet | engine build | against gate record | human source | references matched | not on the human sheet |", "|---|---|---|---|---|---|"]
    for r in results:
        if "engine" in r:
            lines.append(f"| {r['sheet']} | {r['stamp']} | {r['gate_record']} | {r['human_path'].name} | {r['shared_parts']}/{r['engine_parts']} | "
                         f"{' '.join(r['missing']) or '-'} |")
        else:
            lines.append(f"| {r['sheet']} | {r.get('stamp', '-')} | - | - | - | UNMATCHED: {r['unmatched']} |")
    return "\n".join(lines)


def gap_order(results: list[dict]) -> list[dict]:
    """Sheets with the largest gap first: the engine's body area as a fraction of the human's, smallest first."""
    good = [r for r in results if "engine" in r and ratio(r, "area") is not None]
    return sorted(good, key=lambda r: ratio(r, "area"))


# ---------------------------------------------------------------------------------------------------------------------
# pictures


def render_svg(sch: Path, work: Path) -> Path:
    cli = env.find_kicad_cli() or Path("kicad-cli")
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(cli), "sch", "export", "svg", "-n", "-o", str(work), str(sch)], check=True, capture_output=True)
    return next(iter(sorted(work.glob("*.svg"))))


def crop_svg(svg: Path, box: Rect, out: Path) -> None:
    """The same svg with its view box set to ``box`` (mm) and its size to the box's size, so one mm is the same on every image."""
    text = svg.read_text(encoding="utf-8")
    left, top, right, bottom = box
    text = re.sub(r'width="[^"]*mm" height="[^"]*mm" viewBox="[^"]*"',
                  f'width="{right - left:.3f}mm" height="{bottom - top:.3f}mm" viewBox="{left:.3f} {top:.3f} {right - left:.3f} {bottom - top:.3f}"',
                  text, count=1)
    out.write_text(text, encoding="utf-8")


def to_png(svg: Path, png: Path) -> None:
    node_path = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
    subprocess.run(["node", str(REPO / "scripts" / "ci" / "render_sheet.js"), str(svg), str(png)], check=True,
                   env={**os.environ, "NODE_PATH": node_path})


def picture(result: dict, folder: Path) -> Path:
    from PIL import Image, ImageDraw

    sheet = result["sheet"]
    work = folder / "work" / sheet
    human_svg = render_svg(result["human_path"], work / "human")
    engine_svg = render_svg(result["build"], work / "engine")
    left, top, right, bottom = result["human"]["box"]
    wires = result["human"]["segments"]
    xs = [left, right] + [p[0] for s in wires for p in s]
    ys = [top, bottom] + [p[1] for s in wires for p in s]
    margin = 8.0
    crop_svg(human_svg, (min(xs) - margin, min(ys) - margin, max(xs) + margin, max(ys) + margin), work / "human_crop.svg")
    to_png(work / "human_crop.svg", work / "human.png")
    extent = drawing_extent(result["build"].read_text(encoding="utf-8"))
    crop_svg(engine_svg, (extent.left - margin, extent.top - margin, extent.right + margin, extent.bottom + margin), work / "engine_crop.svg")
    to_png(work / "engine_crop.svg", work / "engine.png")
    top_img, bottom_img = Image.open(work / "human.png").convert("RGB"), Image.open(work / "engine.png").convert("RGB")
    width = max(top_img.width, bottom_img.width)
    band = 34
    canvas = Image.new("RGB", (width, top_img.height + bottom_img.height + 2 * band + 6), "white")
    draw = ImageDraw.Draw(canvas)
    h, e = result["human"], result["engine"]
    draw.text((8, 8), f"{sheet}  HUMAN (cropped to the {result['shared_parts']} matched parts): body box {h['width']:.0f} x {h['height']:.0f} mm, "
                      f"wire {h['wire']:.0f} mm, corners {h['corners']}", fill="black")
    canvas.paste(top_img, (0, band))
    y = band + top_img.height + 3
    draw.line([(0, y), (width, y)], fill="red", width=2)
    draw.text((8, y + 8), f"ENGINE (same scale): body box {e['width']:.0f} x {e['height']:.0f} mm, wire {e['wire']:.0f} mm, corners {e['corners']}",
              fill="black")
    canvas.paste(bottom_img, (0, y + band))
    target = folder / f"{sheet}_human_vs_engine.png"
    canvas.save(target)
    return target


# ---------------------------------------------------------------------------------------------------------------------


def find_demos_dir(given: str | None) -> Path | None:
    for candidate in (given, os.environ.get("KICAD_DEMOS_DIR")):
        if candidate and Path(candidate).is_dir():
            return Path(candidate)
    return demos.demos_folder()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", help="comma-separated sheets (default: every sheet of the gate)")
    parser.add_argument("--demos-dir", help="KiCad's demos folder (the human sheets of the four demos)")
    parser.add_argument("--out", help="write the markdown report here")
    parser.add_argument("--pictures", help="folder for same-scale pictures of the sheets with the largest gap")
    parser.add_argument("--picture-count", type=int, default=4)
    parser.add_argument("--picture-sheets", help="also draw these sheets (comma-separated)")
    args = parser.parse_args(argv)
    from check_all import SHEETS

    sheets = [s for s in (args.only.split(",") if args.only else SHEETS) if s]
    demos_dir = find_demos_dir(args.demos_dir)
    results = [compare_sheet(sheet, demos_dir) for sheet in sheets]
    body = "\n".join([
        "## Sheets", "", sheet_lines(results), "", "## Per sheet", "", tables(results),
        "## Medians over the sheets", "", median_table(results), "",
    ])
    pictures: list[Path] = []
    if args.pictures:
        folder = Path(args.pictures)
        folder.mkdir(parents=True, exist_ok=True)
        chosen = gap_order(results)[: args.picture_count]
        chosen += [r for r in results if "engine" in r and r["sheet"] in (args.picture_sheets or "").split(",") and r not in chosen]
        for r in chosen:
            pictures.append(picture(r, folder))
            print(f"picture: {pictures[-1]}", file=sys.stderr)
    print(body)
    if args.out:
        Path(args.out).write_text(body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
