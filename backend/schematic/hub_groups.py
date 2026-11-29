"""Hubs, the parts their pins own, and islands: the structure of a block that is mostly one many-pinned part.

Design: ``docs/specs/hub-blocks.md`` section 1. A pure function of the intent and the pin count of each symbol; it names no
part, library or circuit. Not wired into the roles yet (step 3 of the design does that, behind ``KICAD_AI_HUB_BLOCKS``).

**Hub.** A part with at least ``HUB_PINS`` pins, of which at least ``HUB_LEAVING_PINS`` signal pins, and at least half of
its signal pins, are on nets that leave the block. A signal pin is a pin on a net that is not a rail (a pin on no net, a
no-connect, is neither). A net leaves the block when it is drawn with labels (``routing="label"``) or exposed by one
(``expose_label``, a net cut at the block's edge), and is not a rail.

**Pin-owned group.** Remove the hubs and the power flags, drop the rails and the one-pin label nets, and split the other
parts into connected groups. A group is owned by the hub pins S it touches when
- every part in it has at most two signal pins (rail pins do not count),
- every one of its signal nets is internal to the group, on a pin in S, or a one-pin label,
- it carries at most one label per pin in S,
- it touches no other non-hub part (true by construction: the groups are connected components).

**Island.** A group that touches no hub pin (only rails and labels). A group that touches hub pins but breaks one of the
rules above is ``unowned``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .intent import NetIntent, SchematicIntent

HUB_PINS = 6
HUB_LEAVING_PINS = 4
OWNED_SIGNAL_PINS = 2


@dataclass(frozen=True)
class Hub:
    reference: str
    pins: int                 # pin count of the symbol
    signal_pins: int          # its pins on nets that are not rails
    leaving_pins: int         # of those, the pins on nets that leave the block


@dataclass(frozen=True)
class PinGroup:
    parts: tuple[str, ...]              # sorted references
    hub_pins: tuple[str, ...]           # "U5.8": the hub pins the group touches, sorted
    labels: tuple[str, ...]             # one-pin label nets the group carries, sorted
    kind: str                           # "owned" | "island" | "unowned"
    reason: str = ""                    # for "unowned": the first rule it breaks

    def signature(self, intent: SchematicIntent) -> tuple:
        """What two groups must share to be alike (the same parts by library symbol, the same number of hub pins and
        labels), so that like groups on neighbouring pins can be drawn alike."""
        symbol = {s.reference: (s.library, s.symbol_name) for s in intent.symbols}
        return (tuple(sorted(symbol[r] for r in self.parts)), len(self.hub_pins), len(self.labels))


@dataclass(frozen=True)
class HubGroups:
    hubs: tuple[Hub, ...]
    owned: tuple[PinGroup, ...]
    islands: tuple[PinGroup, ...]
    unowned: tuple[PinGroup, ...]

    @property
    def is_hub_block(self) -> bool:
        return bool(self.hubs)

    def alike(self, intent: SchematicIntent) -> tuple[tuple[PinGroup, ...], ...]:
        """Owned groups that are alike (``PinGroup.signature``), two or more to a set, in a stable order."""
        sets: dict[tuple, list[PinGroup]] = {}
        for group in self.owned:
            sets.setdefault(group.signature(intent), []).append(group)
        return tuple(tuple(found) for _key, found in sorted(sets.items(), key=lambda kv: repr(kv[0])) if len(found) > 1)


def _is_rail(net: NetIntent) -> bool:
    return net.kind in {"power", "ground"}


def leaves_block(net: NetIntent) -> bool:
    """Does the net leave the block: drawn with labels, or exposed by one, and not a rail?"""
    return not _is_rail(net) and (net.routing == "label" or net.expose_label)


def hub_groups(intent: SchematicIntent, pin_counts: Mapping[str, int]) -> HubGroups:
    """The hubs of ``intent`` (one block, or a sheet), the groups of parts their pins own, the islands, and the groups
    that touch a hub but are not owned. ``pin_counts``: pins per symbol (a symbol missing from it counts as 0 pins)."""
    auxiliary = {s.reference for s in intent.symbols if s.authoring_auxiliary or s.reference.startswith("#")}
    parts = [s.reference for s in intent.symbols if s.reference not in auxiliary]
    nets = sorted(intent.all_nets, key=lambda n: n.name)
    pins_on: dict[str, list[tuple[str, str]]] = {}       # net -> (reference, pin) of the parts on it
    for net in nets:
        pins_on[net.name] = [(e.reference, e.pin) for e in net.endpoints if e.reference not in auxiliary]
    by_name = {net.name: net for net in nets}
    signal = [net for net in nets if not _is_rail(net)]
    one_pin_label = {net.name for net in signal if net.routing == "label" and len(pins_on[net.name]) == 1}

    hubs: list[Hub] = []
    for reference in parts:
        on = [(net.name, pin) for net in signal for ref, pin in pins_on[net.name] if ref == reference]
        leaving = [item for item in on if leaves_block(by_name[item[0]])]
        count = int(pin_counts.get(reference, 0))
        if count >= HUB_PINS and len(leaving) >= HUB_LEAVING_PINS and 2 * len(leaving) >= len(on):
            hubs.append(Hub(reference, count, len(on), len(leaving)))
    hub_refs = {hub.reference for hub in hubs}
    if not hubs:
        return HubGroups((), (), (), ())

    rest = [r for r in parts if r not in hub_refs]
    neighbours: dict[str, set[str]] = {r: set() for r in rest}
    for net in signal:
        if net.name in one_pin_label:
            continue
        refs = {r for r, _p in pins_on[net.name] if r in neighbours}
        for ref in refs:
            neighbours[ref] |= refs - {ref}
    signal_nets_of: dict[str, set[str]] = {r: set() for r in rest}
    signal_pin_count: dict[str, int] = {r: 0 for r in rest}
    for net in signal:
        for ref, _pin in pins_on[net.name]:
            if ref in signal_nets_of:
                signal_nets_of[ref].add(net.name)
                signal_pin_count[ref] += 1

    owned: list[PinGroup] = []
    islands: list[PinGroup] = []
    unowned: list[PinGroup] = []
    seen: set[str] = set()
    for start in rest:
        if start in seen:
            continue
        group, stack = set(), [start]
        while stack:
            ref = stack.pop()
            if ref in group:
                continue
            group.add(ref)
            stack.extend(neighbours[ref] - group)
        seen |= group
        hub_pins: set[str] = set()
        labels: set[str] = set()
        reason = ""
        for ref in sorted(group):
            if signal_pin_count[ref] > OWNED_SIGNAL_PINS and not reason:
                reason = f"{ref} has {signal_pin_count[ref]} signal pins"
            for name in sorted(signal_nets_of[ref]):
                if name in one_pin_label:
                    labels.add(name)
                    continue
                on_hub = [f"{r}.{p}" for r, p in pins_on[name] if r in hub_refs]
                hub_pins.update(on_hub)
                outside = sorted(r for r, _p in pins_on[name] if r not in group and r not in hub_refs)
                if outside and not reason:      # cannot happen for a connected group; kept as a guard
                    reason = f"net {name} reaches {outside[0]}"
                if not on_hub and leaves_block(by_name[name]) and not reason:
                    reason = f"net {name} leaves the block from inside the group"
        item = dict(parts=tuple(sorted(group)), hub_pins=tuple(sorted(hub_pins)), labels=tuple(sorted(labels)))
        if not hub_pins:
            islands.append(PinGroup(**item, kind="island"))
            continue
        if not reason and len(labels) > len(hub_pins):
            reason = f"{len(labels)} labels for {len(hub_pins)} hub pins"
        if reason:
            unowned.append(PinGroup(**item, kind="unowned", reason=reason))
        else:
            owned.append(PinGroup(**item, kind="owned"))
    return HubGroups(tuple(hubs), tuple(owned), tuple(islands), tuple(unowned))
