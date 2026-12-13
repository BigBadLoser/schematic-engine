"""The solver's own wires, carried to the build and drawn as planned (``docs/specs/router-follows-plan.md``, option (a)).

The path is on by default; ``KICAD_AI_ROUTE_FROM_PLAN=0`` turns it off, and then nothing here runs and the router draws every wire.

The data: the placement file gains ``"wires"`` (``ladder_fixture.wires_to_json``'s format, each route also naming the pins it
reaches as tokens, ``"ends"``) and ``"wire_tips"`` (per net, each pin's tip in the solver's frame). The wires stay in the
solver's frame; the build finds the translation to the sheet from the pin tips.

The drawing (``plan_drawing``, run by the server tool ``sch_draw_planned_wires``): every planned tip is matched with its real
tip, which must all agree on one translation to 1e-3 mm; each net's polylines are translated, split where a pin or another
branch of the net meets a segment's interior, and checked with the predicates the router's own validation uses (no segment
inside a body unless it leaves its own pin outward, no foreign pin on a segment, no touch with a conductor of another net,
no measured text; estimated text only warns). A net that fails goes back to the router with the reason; the accepted nets
are written by the caller in one transaction, unsnapped, because the solver's coordinates are not all on the 1.27 mm grid.

No rule here names a circuit or a part.
"""
from __future__ import annotations

import os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence

ROUTE_FROM_PLAN_ENV = "KICAD_AI_ROUTE_FROM_PLAN"
TIP_TOLERANCE_MM = 1e-3
EPS = 1e-6

Point = tuple[float, float]
Segment = tuple[Point, Point]
Box = tuple[float, float, float, float]


def enabled() -> bool:
    """Is the build to draw the solver's wires? On by default since 2026-12-02; ``KICAD_AI_ROUTE_FROM_PLAN=0`` hands
    every wire to the router as before."""
    return os.environ.get(ROUTE_FROM_PLAN_ENV, "").strip() != "0"


# --- the data, from the solver to the placement file ---------------------------------------------------------------

def _routes_of(given: Any) -> list[Any]:
    """A net's routes: the solver gives a list of them, a cache entry of one route the route itself."""
    if given is None:
        return []
    return [given] if hasattr(given, "points") else list(given)


def placement_wires(symbols: Iterable[Any], nets: Iterable[Any], wires: Mapping[str, Any] | None) -> dict[str, Any]:
    """The ``"wires"`` and ``"wire_tips"`` keys of a placement file, from the solver's ``Placements.wires``.

    ``symbols`` are the symbols at the solver's positions (``PlacedSymbol``: position, orientation, geometry) and ``nets``
    the solver's nets (``Connection``). A net is written only when every one of its pins is on a symbol given here."""
    if not wires:
        return {}
    by_reference = {s.reference: s for s in symbols}
    out_wires: dict[str, list[dict[str, Any]]] = {}
    out_tips: dict[str, dict[str, list[float]]] = {}
    for net in nets:
        routes = _routes_of(wires.get(net.net))
        if not routes:
            continue
        tokens = [f"{reference}.{pin}" for reference, pin in net.pins]
        tips: dict[str, list[float]] = {}
        for (reference, pin), token in zip(net.pins, tokens):
            symbol = by_reference.get(reference)
            geometry = symbol.geometry.get(symbol.orientation) if symbol is not None else None
            if geometry is None or pin not in geometry.pins:
                tips = {}
                break
            point = geometry.pins[pin].point
            tips[token] = [float(symbol.position[0]) + float(point[0]), float(symbol.position[1]) + float(point[1])]
        if len(tips) != len(tokens):
            continue
        out_wires[net.net] = [
            {"points": [[float(x), float(y)] for x, y in route.points], "bends": int(route.bends),
             "length": float(route.length), "pins": list(route.pins),
             "ends": [tokens[i] for i in route.pins if 0 <= i < len(tokens)]}
            for route in routes
        ]
        out_tips[net.net] = tips
    return {"wires": out_wires, "wire_tips": out_tips} if out_wires else {}


def backbone_symbol_pins(backbones: Mapping[str, Any] | None) -> dict[str, str]:
    """A placement file's ``"backbones"`` key, from the plan's ``Plan.backbones`` (``ladder_plan.Backbone``): per supply net
    drawn as one wire, the pin token (``"U9.4"``) where its one power symbol goes. Empty when there are none."""
    return {net: ".".join(item.symbol_pin) for net, item in sorted((backbones or {}).items())}


def nets_for_drawing(document: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """A placement file's planned wires, per net: ``{"tips": {token: (x, y)}, "routes": [[(x, y), ...], ...]}``; a supply
    backbone (``"backbones"``: net to the pin of its one symbol) also has ``"symbol_pin"``, and a label net's short wire to
    its host pin (``"label_hosts"``) has ``"label_host"``: its pin tokens, the host pin first."""
    wires = document.get("wires") or {}
    tips = document.get("wire_tips") or {}
    symbol_pins = document.get("backbones") or {}
    # a label net whose host pin and hung parts stay one short wire (``ladder_lines.label_hosts``): its planned wire joins
    # those pins only, and the build labels the rest (``DirectWorkflow._draw_planned_wires``)
    label_hosts = document.get("label_hosts") or {}
    found: dict[str, dict[str, Any]] = {}
    for net, routes in wires.items():
        if net not in tips:
            continue
        found[net] = {
            "tips": {token: (float(p[0]), float(p[1])) for token, p in tips[net].items()},
            "routes": [[(float(x), float(y)) for x, y in route["points"]] for route in routes],
            **({"symbol_pin": str(symbol_pins[net])} if net in symbol_pins else {}),
            **({"label_host": [str(token) for token in label_hosts[net]]} if net in label_hosts else {}),
        }
    return found


# --- geometry predicates (the router's, as plain functions) ----------------------------------------------------------

def on_segment(point: Point, segment: Segment, eps: float = EPS) -> bool:
    (ax, ay), (bx, by) = segment
    px, py = point
    if abs(ay - by) < eps:
        return abs(py - ay) < eps and min(ax, bx) - eps <= px <= max(ax, bx) + eps
    if abs(ax - bx) < eps:
        return abs(px - ax) < eps and min(ay, by) - eps <= py <= max(ay, by) + eps
    return False


def in_interior(point: Point, segment: Segment, eps: float = EPS) -> bool:
    return on_segment(point, segment, eps) and all(abs(point[0] - e[0]) + abs(point[1] - e[1]) > eps for e in segment)


def hits_box(segment: Segment, box: Box) -> bool:
    """A segment that enters the open interior of a box (``_segment_hits_bounds`` with no padding)."""
    (x1, y1), (x2, y2) = segment
    left, top, right, bottom = box
    if abs(y1 - y2) < 1e-9:
        low, high = sorted((x1, x2))
        return top < y1 < bottom and high > left and low < right
    if abs(x1 - x2) < 1e-9:
        low, high = sorted((y1, y2))
        return left < x1 < right and high > top and low < bottom
    return True


def touches_box(segment: Segment, box: Box) -> bool:
    """Closed segment against a closed box (``segment_intersects_reservation``: a contact counts)."""
    (ax, ay), (bx, by) = segment
    left, top, right, bottom = box
    if abs(ax - bx) < 1e-6:
        return left <= ax <= right and max(min(ay, by), top) <= min(max(ay, by), bottom)
    return top <= ay <= bottom and max(min(ax, bx), left) <= min(max(ax, bx), right)


NEAR_MM = 0.05     # conductors this close are one line in the drawing (the solver's integer scale leaves 1e-3 mm offsets)


def conflicts(a: Segment, b: Segment, eps: float = NEAR_MM) -> bool:
    """Would these two orthogonal segments read as joined: a touch, a T, an end on the other, or a collinear overlap,
    each within ``eps`` (``route_simplification.connects_or_overlaps``, with a drawing's tolerance rather than a float's)?
    Two wires that cross in the interior of both do not."""
    (x1, y1), (x2, y2) = a
    (x3, y3), (x4, y4) = b
    a_vertical, b_vertical = abs(x1 - x2) < EPS, abs(x3 - x4) < EPS
    if a_vertical == b_vertical:
        if a_vertical:
            return abs(x1 - x3) <= eps and max(min(y1, y2), min(y3, y4)) <= min(max(y1, y2), max(y3, y4)) + eps
        return abs(y1 - y3) <= eps and max(min(x1, x2), min(x3, x4)) <= min(max(x1, x2), max(x3, x4)) + eps
    (hx1, hy), (hx2, _) = b if a_vertical else a
    (vx, vy1), (_, vy2) = a if a_vertical else b
    if not (min(hx1, hx2) - eps <= vx <= max(hx1, hx2) + eps and min(vy1, vy2) - eps <= hy <= max(vy1, vy2) + eps):
        return False
    return min(abs(vx - hx1), abs(vx - hx2)) <= eps or min(abs(hy - vy1), abs(hy - vy2)) <= eps


def near_point(point: Point, segment: Segment) -> float:
    """The largest axis distance from a point to the nearest point of an orthogonal segment (Chebyshev)."""
    (ax, ay), (bx, by) = segment
    nx = min(max(point[0], min(ax, bx)), max(ax, bx))
    ny = min(max(point[1], min(ay, by)), max(ay, by))
    return max(abs(point[0] - nx), abs(point[1] - ny))


def leaves_outward(tip: Point, other: Point, normal: Point) -> bool:
    return (other[0] - tip[0]) * normal[0] + (other[1] - tip[1]) * normal[1] > EPS


# --- the sheet the planned wires are judged on -------------------------------------------------------------------------

@dataclass(frozen=True)
class TextBox:
    owner: str
    kind: str              # "pin_name", "pin_number", "reference", ...
    box: Box
    certainty: str         # "measured" or "estimated"
    identity: str


@dataclass
class SheetView:
    """What a planned wire must keep clear of: symbol bodies and power graphics, every pin tip with the way it points,
    the conductors already drawn, and the text (``routing_text_obstacles``)."""
    bodies: dict[str, Box] = field(default_factory=dict)
    pins: dict[str, Point] = field(default_factory=dict)          # token -> tip
    normals: dict[str, Point] = field(default_factory=dict)       # token -> unit vector out of the symbol
    owners: dict[str, str] = field(default_factory=dict)          # token -> the symbol (placeable) it belongs to
    wires: list[Segment] = field(default_factory=list)
    text: list[TextBox] = field(default_factory=list)


def sheet_view(scene: Any, text_scene: Any = None, ignore: Iterable[str] = ()) -> SheetView:
    """The ``SheetView`` of a measured scene (``kicad_geometry.measured_scene_from_kicad``); the symbols in ``ignore``
    (power flags that ride on a wire afterwards) are not on it. ``text_scene`` is the scene the router treats as text
    obstacles (``field_placement.routing_text_obstacles``); the scene itself when not given."""
    from .presentation_geometry import GeometryKind as K

    ignored = set(ignore)
    view = SheetView()
    strokes: dict[str, Box] = {}
    for item in scene.items:
        if item.owner in ignored:
            continue
        b = item.bounds
        if item.kind in (K.BODY, K.POWER_GRAPHIC):
            box = (float(b.left), float(b.top), float(b.right), float(b.bottom))
            held = view.bodies.get(item.owner)
            view.bodies[item.owner] = box if held is None else (
                min(held[0], box[0]), min(held[1], box[1]), max(held[2], box[2]), max(held[3], box[3]))
        elif item.kind == K.PIN_ENDPOINT and item.id.endswith(":terminal"):
            token = item.id[: -len(":terminal")]
            view.pins[token] = (float(b.left), float(b.top))
            view.owners[token] = str(item.owner)
        elif item.kind == K.PIN_STROKE and item.id.endswith(":stroke"):
            strokes[item.id[: -len(":stroke")]] = (float(b.left), float(b.top), float(b.right), float(b.bottom))
        elif item.kind == K.WIRE and item.segment is not None:
            (ax, ay), (bx, by) = item.segment
            view.wires.append(((float(ax), float(ay)), (float(bx), float(by))))
    for token, tip in view.pins.items():
        stroke = strokes.get(token)
        if stroke is None:
            continue
        left, top, right, bottom = stroke
        inner = (right if abs(tip[0] - left) < EPS else left, bottom if abs(tip[1] - top) < EPS else top)
        dx, dy = tip[0] - inner[0], tip[1] - inner[1]
        if abs(dx) > abs(dy) and abs(dx) > EPS:
            view.normals[token] = (1.0 if dx > 0 else -1.0, 0.0)
        elif abs(dy) > EPS:
            view.normals[token] = (0.0, 1.0 if dy > 0 else -1.0)
    text_kinds = {K.REFERENCE, K.VALUE, K.POWER_TEXT, K.PIN_NAME, K.PIN_NUMBER, K.NET_LABEL}
    for item in (text_scene or scene).items:
        if item.kind not in text_kinds or item.owner in ignored:
            continue
        b = item.bounds
        view.text.append(TextBox(str(item.owner), item.kind.value, (float(b.left), float(b.top), float(b.right), float(b.bottom)),
                                 str(getattr(item, "measurement", "measured") or "measured"), str(item.id)))
    return view


# --- matching, shaping and validating ----------------------------------------------------------------------------------

def derive_translation(planned: Mapping[str, Mapping[str, Point]], real: Mapping[str, Point],
                       tolerance: float = TIP_TOLERANCE_MM) -> tuple[Point | None, dict[str, str]]:
    """The one translation from the solver's frame to the sheet, and the nets whose pins do not all agree with it.

    Every planned tip is matched with the real tip of its pin; the translation most of them share is the frame's (the
    layout's shift plus the anchor convention, which the build cannot know beforehand). A net with a pin missing from the
    sheet, or a pin off that translation by more than ``tolerance`` (a part moved after the solve), is returned with the
    reason, and falls back to the router."""
    votes: Counter[tuple[float, float]] = Counter()
    offsets: dict[str, dict[str, Point]] = {}
    for net, tips in planned.items():
        offsets[net] = {}
        for token, (px, py) in tips.items():
            if token in real:
                d = (real[token][0] - px, real[token][1] - py)
                offsets[net][token] = d
                votes[(round(d[0], 3), round(d[1], 3))] += 1
    if not votes:
        return None, {net: "no_pin_on_sheet" for net in planned}
    key, _count = max(votes.items(), key=lambda kv: (kv[1], kv[0]))
    close = [d for found in offsets.values() for d in found.values()
             if abs(d[0] - key[0]) <= tolerance and abs(d[1] - key[1]) <= tolerance]
    translation = (sum(d[0] for d in close) / len(close), sum(d[1] for d in close) / len(close))
    rejected: dict[str, str] = {}
    for net, tips in planned.items():
        for token in sorted(tips):
            if token not in offsets[net]:
                rejected[net] = f"pin_not_on_sheet:{token}"
                break
            d = offsets[net][token]
            if abs(d[0] - translation[0]) > tolerance or abs(d[1] - translation[1]) > tolerance:
                rejected[net] = (f"tip_mismatch:{token} off by "
                                 f"{d[0] - translation[0]:+.3f},{d[1] - translation[1]:+.3f} mm")
                break
    return translation, rejected


def _split(segments: list[Segment], points: Iterable[Point]) -> list[Segment]:
    cuts = list(points)
    out: list[Segment] = []
    for a, b in segments:
        inside = sorted({p for p in cuts if in_interior(p, (a, b))},
                        key=lambda p: abs(p[0] - a[0]) + abs(p[1] - a[1]))
        chain = [a, *inside, b]
        out.extend((p, q) for p, q in zip(chain, chain[1:]))
    return out


def net_segments(routes: Sequence[Sequence[Point]], translation: Point, tips: Mapping[str, Point]) -> tuple[list[Segment], str | None]:
    """A net's planned polylines on the sheet: translated, a point within 1e-3 mm of one of its real pin tips put exactly
    on it, cut where a pin tip or another of its segments' ends meets a segment's interior (so every connection is at a
    wire end, as KiCad joins them), and merged of duplicates. With the reason when they do not make a wire: a diagonal, a
    pin no segment reaches, or pieces that do not join."""
    dx, dy = translation
    snapped = list(tips.values())

    def place(x: float, y: float) -> Point:
        point = (x + dx, y + dy)
        for tip in snapped:
            if abs(point[0] - tip[0]) <= TIP_TOLERANCE_MM and abs(point[1] - tip[1]) <= TIP_TOLERANCE_MM:
                return tip
        return (round(point[0], 4), round(point[1], 4))

    segments: list[Segment] = []
    for route in routes:
        points = [place(x, y) for x, y in route]
        for a, b in zip(points, points[1:]):
            if abs(a[0] - b[0]) + abs(a[1] - b[1]) < EPS:
                continue
            if abs(a[0] - b[0]) > EPS and abs(a[1] - b[1]) > EPS:
                return [], f"diagonal:{a}->{b}"
            segments.append((a, b))
    if not segments:
        return [], "no_segments"
    ends = [e for s in segments for e in s]
    segments = _split(segments, [*snapped, *ends])
    unique: list[Segment] = []
    seen: set[tuple[Point, Point]] = set()
    for a, b in segments:
        key = (min(a, b), max(a, b))
        if key not in seen:
            seen.add(key)
            unique.append(key)
    for token, tip in sorted(tips.items()):
        if not any(on_segment(tip, s) for s in unique):
            return [], f"pin_off_wire:{token}"
    # one conductor: segments join at shared ends (after the cuts every join is one), and every pin is on it
    parent = list(range(len(unique)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    by_end: dict[Point, list[int]] = {}
    for i, (a, b) in enumerate(unique):
        by_end.setdefault(a, []).append(i)
        by_end.setdefault(b, []).append(i)
    for members in by_end.values():
        for i in members[1:]:
            parent[find(i)] = find(members[0])
    if len({find(i) for i in range(len(unique))}) != 1:
        return [], "disconnected"
    return unique, None


def validate_net(net: str, segments: Sequence[Segment], own: Iterable[str], view: SheetView,
                 others: Sequence[Segment] = ()) -> tuple[str | None, list[dict[str, Any]]]:
    """Would these segments of ``net`` be legal on the sheet? (the reason they are not, and the text warnings)

    The router's predicates: no segment enters a body's interior, unless it starts at one of the net's pins on that
    symbol and leaves the way the pin points; no pin of another net (or another pin of the same symbol) lies on a segment;
    no segment touches, ends on or overlaps a conductor already on the sheet or another planned net's (``others``);
    crossing one in the interior of both is allowed, as KiCad connects nothing there. Measured text is an obstacle;
    estimated text (a field the field placer moves afterwards, a pin name's estimate) only warns."""
    own_tokens = set(own)
    own_tips = {token: view.pins[token] for token in own_tokens if token in view.pins}
    owner_tips: dict[str, list[tuple[Point, Point]]] = {}
    for token, tip in own_tips.items():
        owner_tips.setdefault(view.owners.get(token, ""), []).append((tip, view.normals.get(token, (0.0, 0.0))))
    warnings: list[dict[str, Any]] = []
    for a, b in segments:
        for owner, box in view.bodies.items():
            if not hits_box((a, b), box):
                continue
            escape = any(
                (tip == a and leaves_outward(tip, b, normal)) or (tip == b and leaves_outward(tip, a, normal))
                for tip, normal in owner_tips.get(owner, ())
            )
            if not escape:
                return f"body:{owner} on {a}->{b}", warnings
        for token, point in view.pins.items():
            if token not in own_tokens and on_segment(point, (a, b), NEAR_MM):
                return f"foreign_pin:{token}", warnings
        for wire in (*view.wires, *others):
            if conflicts((a, b), wire):
                return f"conductor:{wire[0]}->{wire[1]}", warnings
        for text in view.text:
            at_own_pin = text.kind in ("pin_name", "pin_number") and any(
                tip in (a, b) for tip, _n in owner_tips.get(text.owner, ()))
            if at_own_pin or not touches_box((a, b), text.box):
                continue
            if text.certainty == "estimated":
                warnings.append({"net": net, "text": text.identity, "kind": text.kind, "segment": [list(a), list(b)]})
                continue
            return f"text:{text.identity}", warnings
    return None, warnings


@dataclass
class Drawing:
    translation: Point | None
    accepted: dict[str, list[Segment]]
    rejected: dict[str, str]
    warnings: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "translation": None if self.translation is None else [round(v, 6) for v in self.translation],
            "drawn": [{"net": net, "segments": [[list(a), list(b)] for a, b in segments]}
                      for net, segments in sorted(self.accepted.items())],
            "rejected": [{"net": net, "reason": reason} for net, reason in sorted(self.rejected.items())],
            "text_warnings": self.warnings,
        }


KEEP_CLEAR_MM = 7.62    # a power pin whose terminal found no exit keeps this much room around its tip on the next try


def plan_drawing(nets: Mapping[str, Mapping[str, Any]], view: SheetView,
                 keep_clear: Sequence[tuple[Point, str]] = ()) -> Drawing:
    """Which planned nets can be drawn as planned, where, and why the others cannot (see the module docstring).

    ``nets`` is ``{net: {"tips": {token: (x, y)}, "routes": [[(x, y), ...]]}}`` in the solver's frame. Nets are taken in
    name order; each is judged against the sheet and the nets accepted before it. ``keep_clear`` are pin tips (with a
    label) whose terminal found no exit beside the planned wires on an earlier try: a net with a segment within
    ``KEEP_CLEAR_MM`` of one goes to the router, which draws after the terminals."""
    planned = {net: {t: (float(p[0]), float(p[1])) for t, p in item["tips"].items()} for net, item in nets.items()}
    translation, rejected = derive_translation(planned, view.pins)
    accepted: dict[str, list[Segment]] = {}
    warnings: list[dict[str, Any]] = []
    if translation is None:
        return Drawing(None, accepted, rejected, warnings)
    for net in sorted(nets):
        if net in rejected:
            continue
        tips = {token: view.pins[token] for token in planned[net]}
        shapes = [nets[net]["routes"]]
        if nets[net].get("backbone"):
            comb = straight_trunk(planned[net])       # a backbone may be drawn straight along its pins' row
            if comb is not None:
                shapes.append(comb)
        best: tuple[float, list[Segment], list[dict[str, Any]]] | None = None
        problem: str | None = None
        for index, routes in enumerate(shapes):
            segments, found_problem = net_segments(routes, translation, tips)
            if found_problem is None:
                blocked = next((label for point, label in keep_clear
                                if any(near_point(point, s) < KEEP_CLEAR_MM for s in segments)), None)
                if blocked is not None:
                    found_problem = f"terminal_room:{blocked}"
            found: list[dict[str, Any]] = []
            if found_problem is None:
                others = [s for done in accepted.values() for s in done]
                found_problem, found = validate_net(net, segments, planned[net], view, others)
                if found_problem is None:
                    price = shape_price(segments, [*view.wires, *others])
                    if best is None or price < best[0] - 1e-6:      # the solver's shape stays unless the other is cheaper
                        best = (price, segments, found)
            if index == 0:
                problem = found_problem
        if best is None:
            rejected[net] = problem or "no_shape"
            continue
        warnings.extend(best[2])
        accepted[net] = best[1]
    return Drawing(translation, accepted, rejected, warnings)


CROSSING_MM = 50.0      # what a crossing costs in wire length (the owner's price, HANDOFF)
CORNER_MM = 2.0         # a corner breaks a tie between two shapes of the same length and crossings


def straight_trunk(tips: Mapping[str, Point]) -> list[list[Point]] | None:
    """A net drawn as one straight wire along the row most of its pins' tips are on, the other pins dropped to it.

    The solver draws a trunk at the height of the parts hung on a net, with a leg up from each pin that stands on another
    row (a backbone's two pins on one row, its hung capacitor a row below: a U around the capacitor). A person draws the
    pins' row straight and drops the capacitor from it. None when no row holds two tips, or there is a tie for the row.
    The caller judges the shape (``shape_price``, ``validate_net``) and keeps the solver's unless this one is cheaper."""
    if len(tips) < 3:
        return None
    rows: dict[float, int] = {}
    for _x, y in tips.values():
        rows[round(y, 3)] = rows.get(round(y, 3), 0) + 1
    top = max(rows.values())
    chosen = [y for y, count in rows.items() if count == top]
    if top < 2 or len(chosen) != 1:
        return None
    row = chosen[0]
    xs = [x for x, _y in tips.values()]
    routes: list[list[Point]] = [[(min(xs), row), (max(xs), row)]]
    routes += [[(x, row), (x, y)] for x, y in sorted(tips.values()) if abs(y - row) > 5e-4]
    return routes


def shape_price(segments: Sequence[Segment], conductors: Iterable[Segment]) -> float:
    """Wire length, plus ``CROSSING_MM`` for each place a segment crosses a conductor in the interior of both, plus
    ``CORNER_MM`` for each point where exactly two segments meet at a right angle."""
    length = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in segments)
    crossings = 0
    for a, b in segments:
        for c, d in conductors:
            if (abs(a[0] - b[0]) < EPS) == (abs(c[0] - d[0]) < EPS):
                continue
            (hx1, hy), (hx2, _), (vx, vy1), (_, vy2) = (a, b, c, d) if abs(a[1] - b[1]) < EPS else (c, d, a, b)
            if min(hx1, hx2) + NEAR_MM < vx < max(hx1, hx2) - NEAR_MM and min(vy1, vy2) + NEAR_MM < hy < max(vy1, vy2) - NEAR_MM:
                crossings += 1
    ends: dict[Point, list[bool]] = {}
    for a, b in segments:
        for end in (a, b):
            ends.setdefault(end, []).append(abs(a[0] - b[0]) < EPS)
    corners = sum(1 for kinds in ends.values() if len(kinds) == 2 and kinds[0] != kinds[1])
    return length + CROSSING_MM * crossings + CORNER_MM * corners


def draw(nets: Mapping[str, Mapping[str, Any]], view: SheetView,
         write: Callable[[list[tuple[str, Segment]]], Any], keep_clear: Sequence[tuple[Point, str]] = ()) -> Drawing:
    """``plan_drawing``, then every accepted segment handed to ``write`` in one call (one transaction on the sheet)."""
    drawing = plan_drawing(nets, view, keep_clear)
    batch = [(net, segment) for net, segments in sorted(drawing.accepted.items()) for segment in segments]
    if batch:
        write(batch)
    return drawing
