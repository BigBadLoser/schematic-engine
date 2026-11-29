"""Label columns for hub blocks (``docs/specs/hub-blocks.md`` section 3, step 2), the pure parts.

Behind ``KICAD_AI_HUB_BLOCKS=1`` (off by default; off, nothing here is called). The server tool
``sch_add_label_columns`` (``mcp_extended_server.py``) draws the labels of a sheet in one call: every stub of one pin side
straight and of one length, the text running away from the pin, with a fallback chain that never fails the build. This
module holds what that tool and ``direct_workflow`` decide without a sheet:

- ``label_shape``: a global or hierarchical label's direction from the pin electrical types on the whole uncut net;
- ``heading_rotation`` / ``label_justify``: how a label at the end of a stub is written so its text runs outward;
- ``label_pin``: the one pin that carries the label of a cut net with several pins inside the block;
- ``exempt_cut_inputs``: the block's ERC without "input not driven" on cut nets, and what was exempted.

None of it names a part, a library or a circuit.
"""
from __future__ import annotations

import os
import re
from copy import deepcopy
from typing import Any, Iterable, Mapping, Sequence

from .intent import NetIntent, SchematicIntent

HUB_BLOCKS_ENV = "KICAD_AI_HUB_BLOCKS"
STUB_MM = 2.54          # one straight stub per column (the owner's decision 5)

DRIVER_TYPES = frozenset({"output", "power_out", "tri_state"})
BIDIRECTIONAL_TYPES = frozenset({"bidirectional"})
PASSIVE_TYPES = frozenset({"passive"})


def enabled() -> bool:
    """Is the hub-block drawing on (``KICAD_AI_HUB_BLOCKS=1``)?"""
    return os.environ.get(HUB_BLOCKS_ENV, "").strip() == "1"


def _normal(kind: str) -> str:
    return str(kind or "").strip().lower().replace("-", "_").replace(" ", "_")


def label_shape(inside_types: Iterable[str], outside_types: Iterable[str], *, inside_drives: bool | None = None) -> str:
    """The shape of a global or hierarchical label for a net, from the electrical types of its pins inside the block and
    beyond its edge.

    - ``output``: the block holds the net's only driver pins (output, power output, tri-state; a bidirectional pin counts
      as a driver on its own side);
    - ``input``: the block holds no driver and the driver is outside (or no one drives and the block holds inputs);
    - ``bidirectional``: both sides hold driver or bidirectional pins;
    - ``passive``: all pins are passive (or no type is known).

    ``inside_drives`` (from ``NetIntent.drivers``) overrides what the inside types say."""
    inside = [_normal(t) for t in inside_types if t]
    outside = [_normal(t) for t in outside_types if t]
    drives = DRIVER_TYPES | BIDIRECTIONAL_TYPES
    in_drives = any(t in drives for t in inside) if inside_drives is None else inside_drives
    out_drives = any(t in drives for t in outside)
    if in_drives and out_drives:
        return "bidirectional"
    if in_drives:
        return "output"
    if out_drives:
        return "input"
    if any(t not in PASSIVE_TYPES for t in (*inside, *outside)) and any(t.endswith("input") or t == "input" for t in inside):
        return "input"
    return "passive"


HEADINGS = {(1, 0): 0, (0, -1): 90, (-1, 0): 180, (0, 1): 270}


def heading_rotation(heading: tuple[float, float]) -> int:
    """The rotation of a label whose text runs in ``heading`` (0 right, 90 up, 180 left, 270 down)."""
    hx, hy = heading
    key = ((hx > 0.5) - (hx < -0.5), (hy > 0.5) - (hy < -0.5))
    if key not in HEADINGS:
        raise ValueError(f"a label heading must be along an axis, not {heading}")
    return HEADINGS[key]


def label_justify(rotation: int, kind: str) -> str:
    """The ``justify`` KiCad writes for a label at ``rotation`` whose text runs away from its anchor (as human sheets have
    it: a local label ``left bottom`` at 0 and 90, ``right bottom`` at 180 and 270; a global or hierarchical one ``left`` or
    ``right``)."""
    side = "left" if rotation % 360 in (0, 90) else "right"
    return f"{side} bottom" if kind == "label" else side


def label_kind(scope: str) -> str:
    return {"local": "label", "global": "global_label", "hierarchical": "hierarchical_label"}.get(scope, "label")


def label_pin(endpoints: Sequence[str], pin_counts: Mapping[str, int]) -> str:
    """The pin that carries the one label of a cut net with several pins inside: the pin of the part with the most pins
    (the hub, the connector); the first such pin in the given order on a tie."""
    if not endpoints:
        raise ValueError("a label needs a pin")
    best = max(range(len(endpoints)), key=lambda i: (pin_counts.get(endpoints[i].split(".", 1)[0], 0), -i))
    return endpoints[best]


def one_label_nets(intent: SchematicIntent, auxiliary: set[str]) -> set[str]:
    """The label nets drawn with the switch on as a wire inside and one label: cut nets with several pins inside."""
    return {
        net.name for net in intent.all_nets
        if net.kind not in {"power", "ground"} and net.routing == "label" and net.expose_label
        and len([e for e in net.endpoints if e.reference not in auxiliary]) > 1
    }


# --- the block's ERC -----------------------------------------------------------------------------------------------

_PIN_ITEM = re.compile(r"Symbol (\S+) Pin (\S+)")
NOT_DRIVEN = "pin_not_driven"


def _item_pins(violation: Mapping[str, Any]) -> list[tuple[str, str]]:
    pins = []
    for item in violation.get("items") or ():
        if not isinstance(item, Mapping):
            continue
        text = str(item.get("description") or "")
        found = _PIN_ITEM.search(text)
        if found:
            pins.append((found.group(1), found.group(2)))
        elif item.get("ref") and item.get("pin"):
            pins.append((str(item["ref"]), str(item["pin"])))
    return pins


def cut_nets(intent: SchematicIntent) -> dict[tuple[str, str], str]:
    """(reference, pin) -> net, for every pin on a net cut at the block's edge (``NetIntent.expose_label``)."""
    return {(e.reference, e.pin): net.name for net in intent.all_nets if net.expose_label and net.kind not in {"power", "ground"}
            for e in net.endpoints}


def exempt_cut_inputs(payload: dict[str, Any] | None, intent: SchematicIntent) -> tuple[dict[str, Any] | None, list[dict]]:
    """The ERC payload of a block built alone without the "input not driven" errors on its cut nets, and those errors.

    A block built alone can never show the driver of an input that comes from another block (owner's decision 4: the ERC of
    the assembled sheet is the gate). Only ``pin_not_driven`` violations whose every pin is on a cut net are taken out;
    everything else stays, and the severity summary is recounted. The exempted violations are listed in the payload under
    ``hub_blocks_exempted`` so the report shows them."""
    if not isinstance(payload, dict):
        return payload, []
    cut = cut_nets(intent)
    if not cut:
        return payload, []
    metadata = payload.get("metadata")
    violations = metadata.get("violations") if isinstance(metadata, dict) else None
    if not isinstance(violations, list):
        return payload, []

    def exempt(violation: Any) -> bool:
        if not isinstance(violation, Mapping) or str(violation.get("type", "")) != NOT_DRIVEN:
            return False
        pins = _item_pins(violation)
        return bool(pins) and all(pin in cut for pin in pins)

    exempted = [
        {"type": NOT_DRIVEN, "pins": [f"{r}.{p}" for r, p in _item_pins(v)], "nets": sorted({cut[pin] for pin in _item_pins(v)}),
         "description": str(v.get("description", ""))}
        for v in violations if exempt(v)
    ]
    if not exempted:
        return payload, []
    kept = [v for v in violations if not exempt(v)]
    result = deepcopy(payload)
    result["metadata"]["violations"] = kept
    result["metadata"]["violation_count"] = len(kept)
    summary: dict[str, int] = {}
    for v in kept:
        severity = str(v.get("severity", "error")).lower() if isinstance(v, Mapping) else "error"
        summary[severity] = summary.get(severity, 0) + 1
    result["metadata"]["summary"] = summary
    # the findings mirror the violations one for one, by description: as many as were exempted go
    to_remove: dict[str, int] = {}
    for item in exempted:
        to_remove[item["description"]] = to_remove.get(item["description"], 0) + 1
    findings = result.get("findings")
    if isinstance(findings, list):
        kept_findings = []
        for finding in findings:
            description = str(finding.get("description") or "") if isinstance(finding, dict) else ""
            if to_remove.get(description, 0) > 0 and str(finding.get("severity", "")).lower() == "error":
                to_remove[description] -= 1
                continue
            kept_findings.append(finding)
        result["findings"] = kept_findings
    if not summary.get("error"):
        for key in ("verdict", "status"):
            if isinstance(result.get(key), str) and result[key].upper() == "FAIL":
                result[key] = "PASS" if not summary else "WARN"
    result["hub_blocks_exempted"] = exempted
    return result, exempted
