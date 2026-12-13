"""A read-only report of which "one line" rules would fire on a sheet (step 1 of docs/specs/flat-main-row.md).

``line_report`` is read-only: it reads the block graph the planner already builds (``ladder_layout._plan_blocks``,
through its ``trace`` argument) and says where the four rules of the design would act.  The planner uses the findings
behind switches that are on unless set to ``0`` (``hang_returns``, rule 2, ``KICAD_AI_FLAT_RETURNS``; ``main_line``, rule 1, ``KICAD_AI_FLAT_SPINE``).  The rules:

1. the main line is the heaviest path of the block graph (most chain parts), when that path spans more than one of today's rows;
2. a return block (two-pin parts only, entered from a net of the line, leaving into a non-through pin of a line part) hangs;
3. an edge group (a connector with at most one two-pin part, joined to the line only through fan-out pins or non-through pins)
   stands at an end of the line (``line_end`` says which; ``edge_joins``, ``KICAD_AI_FLAT_LINE``, on unless ``0``);
4. two sibling branches fed by one net, each a group of today's, never rejoining, stand side by side (``sibling_join``,
   ``KICAD_AI_FLAT_SIBLINGS``, off unless ``1``).

Every rule is stated on roles and graph structure: no circuit, part, reference or net is named anywhere.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from .hub_groups import HUB_PINS
from .ladder_layout import _is_multi_pin, _is_one_sided, _plan_blocks, _stack_pairs, _upright
from .placement_refinement import Connection, PlacedSymbol

LINE_WIDTH_MM = 250.0          # the design's proposed limit of one line (A4 landscape's drawable width)
_GAP_MM = 2.54


@dataclass(frozen=True)
class Finding:
    rule: int
    blocks: tuple[str, ...]
    parts: tuple[str, ...]
    note: str = ""
    end: str = ""                  # rule 3: the end of the line the group stands at ("left" or "right")
    line_part: str = ""            # rule 3: the line's part the group is joined to (its row carries the line)
    edge_part: str = ""            # rule 3: the group's own chain part on the joining net


@dataclass(frozen=True)
class Exclusion:
    reason: str            # rail_only, hung, stacked, return, hub, rail_join, width, branches
    blocks: tuple[str, ...]
    note: str = ""


@dataclass
class BlockGraph:
    chains: dict[str, tuple[str, ...]]
    nodes: tuple[str, ...]                       # blocks on a chain row: not hung, not stacked, not lone
    edges: dict[str, set[str]]
    links: set[tuple[str, str]]
    rows: list[list[str]]                        # today's groups (what _plan_blocks makes a row of)
    hangs: dict[str, tuple[str, str, str]]
    stacks: dict[str, tuple[str, str, str]]
    lone: tuple[str, ...]
    fan_out: set[tuple[str, str]]
    part_roles: dict[str, dict[str, str]]
    rank: dict[str, int]
    block_of: dict[str, str]
    rails: Mapping[str, str]
    pins_by_net: dict[str, list[tuple[str, str]]]
    by_ref: dict[str, PlacedSymbol]
    styles: dict[str, str] = field(default_factory=dict)
    chain_rails: frozenset = frozenset()          # supplies one stage passes to the next (drawn as symbols or as one wire)

    def wired(self, a: str, b: str) -> set[str]:
        """Nets that are drawn as wires (not rails, not power symbols) and touch both blocks."""
        out = set()
        for name, pin_list in self.pins_by_net.items():
            if name in self.rails or self.styles.get(name) == "power":
                continue
            blocks = {self.block_of.get(r) for r, _p in pin_list}
            if a in blocks and b in blocks:
                out.add(name)
        return out

    def neighbours(self, block: str) -> set[str]:
        """Undirected neighbours (ordering edges and links) among the nodes."""
        out = {b for b in self.edges.get(block, ()) if b in self.nodes}
        out |= {a for a, afters in self.edges.items() if block in afters and a in self.nodes}
        out |= {b for a, b in self.links if a == block} | {a for a, b in self.links if b == block}
        return out & set(self.nodes)

    def width(self, block: str) -> float:
        total = 0.0
        for ref in self.chains[block]:
            geometry = _upright(self.by_ref[ref])
            box = geometry.box if geometry is not None else None
            total += (box[2] - box[0]) if box else 0.0
        return total + _GAP_MM * len(self.chains[block])


@dataclass
class LineReport:
    graph: BlockGraph
    main_line: tuple[str, ...] = ()
    findings: list[Finding] = field(default_factory=list)
    exclusions: list[Exclusion] = field(default_factory=list)

    def fired(self, rule: int) -> list[Finding]:
        return [item for item in self.findings if item.rule == rule]


def block_graph(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles) -> BlockGraph:
    """The block graph ``ladder_layout`` plans its rows on (same preparation as ``ladder_layout``)."""
    by_ref = {symbol.reference: symbol for symbol in symbols}
    pins_by_net: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for net in sorted(nets, key=lambda n: n.net):
        for ref, pin in sorted(net.pins):
            pins_by_net[net.net].append((ref, pin))
    chains = {block: tuple(chain) for block, chain in roles.chains.items()}
    pair_stacks, pair_spans, pair_feeders = _stack_pairs(by_ref, pins_by_net, roles, chains)
    stack_parts = {ref for item in pair_stacks for ref in (item.upper, item.lower)} | set(pair_spans) | set(pair_feeders)
    chains = {block: tuple(ref for ref in chain if ref not in stack_parts) for block, chain in chains.items()}
    chains = {block: chain for block, chain in chains.items() if chain}
    trace: dict = {}
    _plan_blocks(by_ref, pins_by_net, roles, chains, trace)
    off = set(trace["hangs"]) | set(trace["stacks"]) | set(trace["lone"])
    nodes = tuple(block for block in chains if block not in off)
    return BlockGraph(chains, nodes, trace["edges"], trace["links"], trace["rows"], trace["hangs"], trace["stacks"],
                      tuple(trace["lone"]), trace["fan_out"], trace["part_roles"], trace["rank"], trace["block_of"],
                      roles.rails, dict(pins_by_net), by_ref, {net.net: net.style for net in nets},
                      frozenset(getattr(roles, "chain_rails", ())))


# ---------------------------------------------------------------------------------------------------------------------


def _return_candidates(graph: BlockGraph) -> dict[str, list[tuple[str, str]]]:
    """Blocks of two-pin parts only, with the ``(entry net, leaving net)`` pairs they could close a loop by: the first part
    meets the entry net and the last part the leaving net, both nets are wires and both reach another block.  Whether the
    leaving net closes a loop on the line is decided in ``line_report``, once the line is known."""
    def other_blocks(net: str, block: str) -> bool:
        return any(graph.block_of.get(r) not in (None, block) and graph.block_of[r] in graph.nodes
                   for r, _p in graph.pins_by_net[net])

    found: dict[str, list[tuple[str, str]]] = {}
    for block in graph.nodes:
        chain = graph.chains[block]
        if any(_is_multi_pin(graph.by_ref[ref]) for ref in chain):
            continue
        for leave, leave_pins in sorted(graph.pins_by_net.items()):
            if leave in graph.rails or graph.styles.get(leave) == "power" or chain[-1] not in {r for r, _p in leave_pins}:
                continue
            for entry, entry_pins in sorted(graph.pins_by_net.items()):
                # (the entry may be a supply the line passes from stage to stage, drawn as symbols or as one wire)
                if (entry in graph.rails or (graph.styles.get(entry) == "power" and entry not in graph.chain_rails) or entry == leave
                        or chain[0] not in {r for r, _p in entry_pins} or not other_blocks(entry, block) or not other_blocks(leave, block)):
                    continue
                found.setdefault(block, []).append((entry, leave))
    return found


def _closes_loop(graph: BlockGraph, block: str, pairs: list[tuple[str, str]], line: tuple[str, ...]):
    """``(entry net, leaving net, host part, host pin)`` when a pair of ``pairs`` enters on the line and leaves into a pin of
    a line part that is not a through pin, or that stands upstream of the part the entry net meets: a wire back."""
    index = {ref: i for i, b in enumerate(line) for ref in graph.chains[b]}
    for entry, leave in pairs:
        entries = [index[r] for r, _p in graph.pins_by_net[entry] if r in index and graph.block_of[r] != block]
        if not entries:
            continue
        for r, p in graph.pins_by_net[leave]:
            if r in index and graph.block_of[r] != block and (
                    graph.part_roles.get(r, {}).get(p) == "control" or index[r] < max(entries)):
                return entry, leave, r, p
    return None


def _heaviest_path(graph: BlockGraph, nodes: set[str]) -> tuple[str, ...]:
    """The path with the most chain parts (ties: the wider total body, then the order of the roles), along ordering edges
    forward and links either way.  A step needs a net drawn as a wire between the two blocks, and a block in the middle of
    the path must be entered and left by different nets (a wire that forks is a bus, not a line).  Blocks are few, so
    every simple path is tried."""
    def forward(block: str) -> list[str]:
        out = {b for b in graph.edges.get(block, ()) if b in nodes}
        out |= {b for a, b in graph.links if a == block and b in nodes} | {a for a, b in graph.links if b == block and a in nodes}
        return sorted((b for b in out if graph.wired(block, b)), key=graph.rank.get)

    best: tuple = ()
    best_key: tuple | None = None

    def key(path: tuple[str, ...]) -> tuple:
        return (-sum(len(graph.chains[b]) for b in path), -sum(graph.width(b) for b in path), tuple(graph.rank[b] for b in path))

    def walk(path: tuple[str, ...]) -> None:
        nonlocal best, best_key
        if best_key is None or key(path) < best_key:
            best, best_key = path, key(path)
        for after in forward(path[-1]):
            if after in path:
                continue
            if len(path) > 1:
                into, out = graph.wired(path[-2], path[-1]), graph.wired(path[-1], after)
                if not any(a != b for a in into for b in out):
                    continue
            walk((*path, after))

    for start in sorted(nodes, key=graph.rank.get):
        walk((start,))
    return best


def _nets_between(graph: BlockGraph, a: set[str], b: set[str]) -> list[tuple[str, list[tuple[str, str]], list[tuple[str, str]]]]:
    """Non-rail nets that touch a part of block set ``a`` and a part of ``b``, with the pins on each side."""
    out = []
    for name, pin_list in sorted(graph.pins_by_net.items()):
        if name in graph.rails or graph.styles.get(name) == "power":
            continue
        side_a = [(r, p) for r, p in pin_list if graph.block_of.get(r) in a]
        side_b = [(r, p) for r, p in pin_list if graph.block_of.get(r) in b]
        if side_a and side_b:
            out.append((name, side_a, side_b))
    return out


def return_blocks(graph: BlockGraph) -> dict[str, tuple[str, str, str, str]]:
    """Rule 2: the return blocks of the graph, as ``{block: (entry net, leaving net, host part, host pin)}``.

    A block is found against the line that remains without it (latest block first: a block is tested against the line
    that remains once the later ones that qualify are out of it); a block between the same two nets as a return (a
    parallel return network) is one too."""
    nodes = set(graph.nodes)
    candidates = _return_candidates(graph)
    returns: dict[str, tuple[str, str, str, str]] = {}
    for block, pairs in sorted(candidates.items(), key=lambda item: -graph.rank[item[0]]):
        without = _heaviest_path(graph, nodes - {block} - set(returns))
        hit = _closes_loop(graph, block, pairs, without) if without else None
        if hit:
            returns[block] = hit
    for block, pairs in sorted(candidates.items()):
        for _other, (entry, leave, host, pin) in sorted(returns.items()):
            if block not in returns and (entry, leave) in pairs:
                returns[block] = (entry, leave, host, pin)
    return returns


def line_report(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles) -> LineReport:
    graph = block_graph(symbols, nets, roles)
    report = LineReport(graph)
    nodes = set(graph.nodes)
    row_of = {block: index for index, row in enumerate(graph.rows) for block in row}

    for block in graph.lone:
        report.exclusions.append(Exclusion("rail_only", (block,), "joined to the rest by rails alone"))
    for block, (host, pin, net) in sorted(graph.hangs.items()):
        report.exclusions.append(Exclusion("hung", (block,), f"feeds control pin {host}.{pin} on {net}"))
    for block, (host, pin, net) in sorted(graph.stacks.items()):
        report.exclusions.append(Exclusion("stacked", (block,), f"stands over pin {host}.{pin} on {net}"))
    for block in graph.nodes:
        for ref in graph.chains[block]:
            if max(len(g.pins) for g in graph.by_ref[ref].geometry.values()) >= HUB_PINS:
                report.exclusions.append(Exclusion("hub", (block,), f"{ref} has {HUB_PINS}+ pins"))
                break

    # Rule 2: a return block is found against the line that remains without it, then taken out of the graph.
    returns = return_blocks(graph)
    line_nodes = nodes - set(returns)
    line = _heaviest_path(graph, line_nodes) if line_nodes else ()
    report.main_line = line
    line_blocks = set(line)
    line_parts = {ref for block in line for ref in graph.chains[block]}
    for block, (entry, leave, host, pin) in sorted(returns.items()):
        report.findings.append(Finding(2, (block,), graph.chains[block],
                                       f"enters on {entry}, leaves into {host}.{pin} on {leave}"))
        report.exclusions.append(Exclusion("return", (block,), "hung, never in line"))

    # Rule 1: the heaviest path would gather blocks that today stand in different rows.
    if len(line) > 1 and len({row_of[b] for b in line}) > 1:
        report.findings.append(Finding(1, line, tuple(ref for b in line for ref in graph.chains[b]),
                                       "rows today: " + " | ".join(",".join(r) for r in graph.rows if set(r) & line_blocks)))

    # Rule 3: an edge group joined to the line only by fan-out or non-through pins goes to an end of the line.
    first_block = line[0] if line else None
    for row in graph.rows:
        if set(row) & line_blocks or not set(row) <= nodes or set(row) & set(returns):
            continue
        parts = [ref for b in row for ref in graph.chains[b]]
        sided = [ref for ref in parts if _is_one_sided(graph.by_ref[ref])]
        others = [ref for ref in parts if ref not in sided]
        if not sided or len(others) > 1 or any(_is_multi_pin(graph.by_ref[ref]) for ref in others):
            continue
        joins = _nets_between(graph, set(row), line_blocks)
        if not joins:
            continue
        weak = True
        for name, mine, theirs in joins:
            through = [(r, p) for r, p in theirs if (r, p) not in graph.fan_out
                       and graph.part_roles.get(r, {}).get(p) != "control"]
            mine_free = all((r, p) in graph.fan_out for r, p in mine)
            # (a group that feeds a line block which is not the line's first is a side input, not the line's continuation)
            side_input = any(graph.block_of[r] != first_block and any(graph.block_of[r] in graph.edges.get(b, ()) for b in row)
                             for r, _p in theirs)
            if through and not mine_free and not side_input:
                weak = False
        if weak:
            side = line_end(graph, line, row)
            place = {ref: (i, k) for i, b in enumerate(line) for k, ref in enumerate(graph.chains[b])}
            touched = sorted({r for _n, _m, theirs in joins for r, _p in theirs if r in place}, key=place.get)
            own = [ref for ref in parts if any(r == ref for _n, mine, _t in joins for r, _p in mine)] or parts
            report.findings.append(Finding(3, tuple(row), tuple(parts),
                                           f"joined by {', '.join(n for n, _m, _t in joins)}; goes at the {side} end",
                                           side, (touched[-1] if side == "right" else touched[0]) if touched else "", own[0]))

    # Rule 4: one net feeds two sibling branches that never rejoin, each one group of today's.
    done: set[str] = set()
    for source in sorted(nodes, key=graph.rank.get):
        successors = {b for b in graph.edges.get(source, ()) if b in nodes}
        successors |= {b for a, b in graph.links if a == source and b in nodes} | {a for a, b in graph.links if b == source and a in nodes}
        successors -= set(returns)
        if len(successors) < 2:
            continue
        before: set[str] = set()
        todo = [source]
        while todo:
            current = todo.pop()
            for a, afters in graph.edges.items():
                if current in afters and a not in before and a in nodes:
                    before.add(a)
                    todo.append(a)
        rest = nodes - {source} - before - set(returns)
        components: list[set[str]] = []
        for start in sorted(successors, key=graph.rank.get):
            if any(start in c for c in components):
                continue
            comp, todo = {start}, [start]
            while todo:
                for other in graph.neighbours(todo.pop()):
                    if other in rest and other not in comp:
                        comp.add(other)
                        todo.append(other)
            components.append(comp)
        if len(components) < 2:
            continue
        shared = [name for name, pin_list in sorted(graph.pins_by_net.items())
                  if name not in graph.rails and any(graph.block_of.get(r) == source for r, _p in pin_list)
                  and all(any(graph.block_of.get(r) in comp for r, _p in pin_list) for comp in components)
                  and {graph.block_of.get(r) for r, _p in pin_list} <= {source}.union(*components)]
        if not shared:
            continue
        label = tuple(sorted(source for source in (source,)))
        if len(components) == 2 and all(len({row_of[b] for b in comp}) == 1 for comp in components):
            if len({row_of[next(iter(comp))] for comp in components} | {row_of[source]}) > 1:
                branches = tuple(b for comp in components for b in sorted(comp, key=graph.rank.get))
                if set(branches) & done:
                    continue
                done |= set(branches)
                report.findings.append(Finding(4, (source, *branches), tuple(ref for b in branches for ref in graph.chains[b]),
                                               f"net {shared[0]} feeds {len(components)} branches: "
                                               + " | ".join(",".join(sorted(c, key=graph.rank.get)) for c in components)))
        else:
            report.exclusions.append(Exclusion("branches", (source, *(b for comp in components for b in sorted(comp))),
                                               f"{len(components)} branches or a branch of several rows stay stacked"))
        del label

    # Not-join reasons that are about the arrangement as a whole.
    groups = [set(row) for row in graph.rows if set(row) <= nodes or set(row) & nodes]
    parent = list(range(len(graph.rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(graph.rows):
        for j in range(i + 1, len(graph.rows)):
            if _nets_between(graph, set(a), set(graph.rows[j])):
                parent[find(i)] = find(j)
    comps: dict[int, list[str]] = defaultdict(list)
    for index, row in enumerate(graph.rows):
        comps[find(index)].extend(row)
    if len(comps) > 1:
        report.exclusions.append(Exclusion("rail_join", tuple(b for c in comps.values() for b in c),
                                           " / ".join(",".join(c) for c in comps.values()) + " share no non-rail net"))
    del groups
    estimate = sum(graph.width(b) for b in line) + 2 * _GAP_MM * max(len(line) - 1, 0)
    if estimate > LINE_WIDTH_MM:
        report.exclusions.append(Exclusion("width", line, f"estimated {estimate:.0f} mm exceeds {LINE_WIDTH_MM:.0f} mm"))
    return report


def line_end(graph: BlockGraph, line: tuple[str, ...], row: Sequence[str]) -> str:
    """Rule 3: the end of the line an edge group stands at, by the line's terminals and its signal direction.

    A line reads left to right from its input.  When the line starts at a one-sided part (it enters the sheet through a
    connector at its left end) and does not end at one, its other terminal is the edge group: the right end.  When it ends
    at a one-sided part and does not start at one, the left end.  Otherwise by the ordering edges between the group and
    the line: a group that feeds the line and is fed by none of it is an input (left), anything else an output (right).
    (Not by which line block the group touches: a connector pair joined by a passthrough net touches the line's first
    block, and its second connector is still the line's output.)"""
    if not line:
        return "right"
    starts = _is_one_sided(graph.by_ref[graph.chains[line[0]][0]])
    ends = _is_one_sided(graph.by_ref[graph.chains[line[-1]][-1]])
    if starts != ends:
        return "right" if starts else "left"
    feeds = any(b in graph.edges.get(a, ()) for a in row for b in line)
    fed = any(a in graph.edges.get(b, ()) for a in row for b in line)
    return "left" if feeds and not fed else "right"


def format_report(name: str, report: LineReport) -> str:
    graph = report.graph
    lines = [f"== {name}"]
    lines.append("  blocks: " + ", ".join(f"{b}[{' '.join(graph.chains[b])}]" for b in graph.chains))
    lines.append("  rows today: " + " | ".join(",".join(r) for r in graph.rows))
    lines.append("  edges: " + ", ".join(f"{a}>{b}" for a, afters in sorted(graph.edges.items()) for b in sorted(afters)
                                         if a in graph.nodes and b in graph.nodes)
                 + ("; links: " + ", ".join(f"{a}-{b}" for a, b in sorted(graph.links)) if graph.links else ""))
    lines.append("  main line: " + (" > ".join(report.main_line) or "-"))
    fired = sorted({f.rule for f in report.findings})
    lines.append("  rules firing: " + (", ".join(str(r) for r in fired) or "none"))
    for finding in report.findings:
        lines.append(f"    rule {finding.rule}: blocks {','.join(finding.blocks)} parts {','.join(finding.parts)}  ({finding.note})")
    for item in report.exclusions:
        lines.append(f"    not joined [{item.reason}]: {','.join(item.blocks)}  ({item.note})")
    return "\n".join(lines)


def roles_from_json(data: Mapping) -> "Roles":
    """The ``Roles`` of a fixture's ``roles`` entry (the inverse of ``ladder_fixture.roles_to_json``)."""
    from .ladder_roles import Attachment, Feedback, Lane, Roles, Rung
    return Roles(
        dict(data.get("rails", {})), tuple(data.get("trunks", ())),
        {k: tuple(v) for k, v in data.get("chains", {}).items()},
        {k: Attachment(**v) for k, v in data.get("attachments", {}).items()},
        {k: Rung(**v) for k, v in data.get("rungs", {}).items()},
        {k: Feedback(**v) for k, v in data.get("feedback", {}).items()},
        tuple(tuple(p) for p in data.get("pairs", ())), tuple(data.get("other", ())),
        {k: Lane(**{**v, "series": tuple(v["series"]), "nets": tuple(v["nets"])}) for k, v in data.get("lanes", {}).items()},
        tuple(data.get("chain_rails", ())),
    )


# ---------------------------------------------------------------------------------------------------------------------
# what the planner does with the findings (docs/specs/flat-main-row.md steps 2 and 3, each behind its own switch)

FLAT_RETURNS_ENV = "KICAD_AI_FLAT_RETURNS"     # not "0": rule 2, a return block hangs upright from the line (step 2)
FLAT_SPINE_ENV = "KICAD_AI_FLAT_SPINE"         # not "0": rule 1, the main line is the heaviest path (step 3)
FLAT_LINE_ENV = "KICAD_AI_FLAT_LINE"           # not "0": rule 3, an edge group stands at the line's end (step 4)


def hang_returns(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles):
    """The roles with every return block (rule 2) hung from the line instead of standing on a chain row.

    The block's parts hang below the wire of the net it is entered by, as an upright stack: the part that meets the
    entry net hangs from the line part that net leaves (the last such part along the line), each next part hangs from
    the part before it by the net they share, its far pin down.  What the roles hang on a net of the block from a line
    part (a pull-down under the control pin the block returns to) hangs from the block's part on that net instead, so it
    stands under the stack.  The returning net then has no chain pin but the control pin's: the planner leaves its height
    free and the wire runs back to that pin.  Returns ``roles`` itself when no block qualifies or the walk does not
    close (a part that reaches neither the entry net nor a part hung before it)."""
    from .ladder_roles import Attachment

    graph = block_graph(symbols, nets, roles)
    returns = return_blocks(graph)
    if not returns:
        return roles
    line = _heaviest_path(graph, set(graph.nodes) - set(returns))
    position = {ref: i for i, b in enumerate(line) for ref in graph.chains[b]}
    nets_of: dict[str, list[str]] = defaultdict(list)
    for name, pin_list in sorted(graph.pins_by_net.items()):
        for ref, _pin in pin_list:
            nets_of[ref].append(name)
    chains = dict(roles.chains)
    attachments = dict(roles.attachments)
    changed = False
    for block, (entry, _leave, _host, _pin) in sorted(returns.items()):
        parts = graph.chains[block]
        if tuple(roles.chains.get(block, ())) != parts:
            continue                          # part of the block is drawn by another rule (a stacked pair): leave it
        # (the line part the entry net leaves; failing that, the last chain part on it of a block that stays on a row)
        order = {ref: (position.get(ref, -1), graph.rank[b], graph.chains[b].index(ref)) for b in graph.nodes
                 if b not in returns for ref in graph.chains[b]}
        hosts = [ref for ref, _p in graph.pins_by_net[entry] if ref in order]
        if not hosts:
            continue
        reached = {entry: max(hosts, key=lambda ref: (order[ref], ref))}     # net -> the part a wire on it hangs from
        hung: dict[str, Attachment] = {}
        for ref in parts:
            if len(nets_of[ref]) != 2:
                break
            near = next((name for name in nets_of[ref] if name in reached), None)
            if near is None:
                break
            far = next(name for name in nets_of[ref] if name != near)
            hung[ref] = Attachment(reached[near], near, far, "ground")
            if far not in graph.rails:
                reached.setdefault(far, ref)
        if len(hung) != len(parts):
            continue
        inner = {name: host for name, host in reached.items() if name != entry}
        for ref, item in sorted(roles.attachments.items()):
            if item.net in inner and ref not in hung and item.host in position:
                attachments[ref] = Attachment(inner[item.net], item.net, item.rail, item.side)
        attachments.update(hung)
        del chains[block]
        changed = True
    if not changed:
        return roles
    from dataclasses import replace
    return replace(roles, chains=chains, attachments=dict(sorted(attachments.items())))


def main_line(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles) -> tuple[str, ...]:
    """Rule 1: the blocks of the heaviest path, left to right, when it gathers blocks that today stand in different
    rows; ``()`` when it does not (today's greedy rows already hold it, or there is no path of two blocks)."""
    report = line_report(symbols, nets, roles)
    found = report.fired(1)
    return found[0].blocks if found else ()


FLAT_SIBLINGS_ENV = "KICAD_AI_FLAT_SIBLINGS"   # "1": rule 4, two short sibling branches stand side by side (step 5)


@dataclass(frozen=True)
class SiblingJoin:
    """Rule 4 as the planner applies it: the groups to draw and the join of the far branch to the line."""
    rows: tuple[tuple[str, ...], ...]   # the groups (block names, left to right), the two changed in place
    line_row: int                       # the group that holds the fork and the near branch
    far_row: int                        # the group of the far branch, beside it on the right
    line_part: str                      # the fork block's part on the shared net (its row carries the line)
    far_part: str                       # the far branch's part on the shared net (its row is level with it)


def sibling_join(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles,
                 rows: Sequence[Sequence[str]]) -> SiblingJoin | None:
    """Rule 4 on the groups ``rows`` the planner made (``_plan_blocks``, after rules 1 and 2): one net feeds two sibling
    branches that never rejoin, each one group's tail; the branch with fewer chain parts follows the fork on its row,
    the other becomes a group of its own standing right of it, the shared net reaching it as a wire along the line.

    Structure required (else ``None`` and the groups stay stacked as today): ``line_report`` finds rule 4 on a fork
    block; one branch is the tail of the fork's group (the blocks after the fork) and the other is a whole group after it;
    the line (both groups' chain widths plus two gaps between them) is no wider than ``LINE_WIDTH_MM``.  The near branch is the one
    with fewer chain parts (ties: the one that follows the fork today).  Nothing is named: only blocks, groups and nets."""
    report = line_report(symbols, nets, roles)
    found = report.fired(4)
    if len(found) != 1:
        return None
    graph = report.graph
    fork = found[0].blocks[0]
    branches = found[0].blocks[1:]
    rows = [tuple(row) for row in rows]
    at = next((i for i, row in enumerate(rows) if fork in row), None)
    if at is None:
        return None
    tail = rows[at][rows[at].index(fork) + 1:]
    other = [i for i, row in enumerate(rows) if i > at and row and set(row) <= set(branches) and not set(row) & set(tail)]
    if not tail or len(other) != 1 or set(tail) | set(rows[other[0]]) != set(branches) or set(tail) & set(rows[other[0]]):
        return None
    if not all(graph.neighbours(b) & ({fork} | set(group)) for group in (tail, rows[other[0]]) for b in group):
        return None
    far_at = other[0]

    def parts(group) -> int:
        return sum(len(graph.chains[b]) for b in group)

    near, far = (rows[far_at], tail) if parts(rows[far_at]) < parts(tail) else (tail, rows[far_at])
    head = rows[at][:rows[at].index(fork) + 1]
    width = sum(graph.width(b) for b in (*head, *near, *far)) + 2 * _GAP_MM      # two gaps between the two groups
    if width > LINE_WIDTH_MM:
        return None
    shared = [name for name, pin_list in sorted(graph.pins_by_net.items())
              if name not in graph.rails and graph.styles.get(name) != "power"
              and any(graph.block_of.get(r) == fork for r, _p in pin_list)
              and any(graph.block_of.get(r) in far for r, _p in pin_list)
              and any(graph.block_of.get(r) in near for r, _p in pin_list)]
    if not shared:
        return None
    pins = graph.pins_by_net[shared[0]]
    mine = [ref for ref in graph.chains[fork] if any(r == ref for r, _p in pins)]
    theirs = [ref for b in far for ref in graph.chains[b] if any(r == ref for r, _p in pins)]
    if not mine or not theirs:
        return None
    new_rows = list(rows)
    new_rows[at] = (*head, *near)
    new_rows[far_at] = tuple(far)
    return SiblingJoin(tuple(new_rows), at, far_at, mine[-1], theirs[0])


def edge_joins(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles) -> list[Finding]:
    """Rule 3: the edge groups to stand at an end of the line, each with its end, the line part it joins (whose chain
    row carries the line) and its own part on the joining net.  A finding with no line part (a group joined only to a
    part that is on no chain) is left out."""
    return [found for found in line_report(symbols, nets, roles).fired(3) if found.line_part and found.edge_part]


# ---------------------------------------------------------------------------------------------------------------------
# owner question 5: a net that runs back against a line is drawn without a wire (docs/specs/flat-main-row.md)

RAIL_SYMBOLS_ENV = "KICAD_AI_RAIL_SYMBOLS"     # such a net is drawn with a label at each pin; "0" turns it off


def rail_symbols_on() -> bool:
    import os
    return os.environ.get(RAIL_SYMBOLS_ENV, "").strip() != "0"


def plan_lines(plan) -> list[tuple[str, ...]]:
    """Each line of ``plan`` as its chain parts, left to right: a ``Line``'s groups in order (each group's chain parts in
    the order of ``Plan.sequence``), then every placed group that is in no line, on its own."""
    groups = [tuple(group) for group in plan.sequence]
    used: set[tuple[str, ...]] = set()
    found: list[tuple[str, ...]] = []
    for line in plan.lines:
        order: list[str] = []
        for parts in line.parts:
            for group in groups:
                if group not in used and set(group) <= set(parts):
                    order.extend(group)
                    used.add(group)
        if order:
            found.append(tuple(order))
    found += [group for group in groups if group not in used]
    return found


def back_runs(plan, symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles) -> tuple[str, ...]:
    """The nets of ``plan`` whose wire would run back against a line: drawn with a label at each pin instead.

    A net qualifies when (1) it is drawn as a wire and is no rail; (2) every part it touches is a part of one line
    (``plan_lines``) or a part hung on this very net; (3) it touches exactly two of the line's parts, one of them a
    one-sided part (a connector) standing at an end of the line; and (4) the other part's pin on it faces away from that
    end (a pin facing right when the connector is the line's first part, left when it is the last).  Such a wire leaves
    its pin away from the connector and has to turn back over that part, and every part between, to reach the line's
    end: it runs against the line's left-to-right order.  A net between the two ends whose pins face each other (a
    passthrough from an input jack to an output jack) does not qualify; neither does a chain net (consecutive parts,
    facing pins) nor a net that leaves the line."""
    by_ref = {symbol.reference: symbol for symbol in symbols}
    hung = {(hang.reference, hang.wire) for hang in plan.hangs}
    rails = set(getattr(roles, "rails", {}) or {})
    found: set[str] = set()
    for line in plan_lines(plan):
        if len(line) < 2:
            continue
        index = {ref: i for i, ref in enumerate(line)}
        ends = {ref: (1.0 if i == 0 else -1.0) for i, ref in ((0, line[0]), (len(line) - 1, line[-1]))
                if ref in by_ref and _is_one_sided(by_ref[ref])}
        for net in nets:
            if net.style != "wire" or net.net in rails or net.net in found:
                continue
            if any(ref not in index and (ref, net.net) not in hung for ref, _pin in net.pins):
                continue
            on_line = sorted({ref for ref, _pin in net.pins if ref in index}, key=index.get)
            if len(on_line) != 2:
                continue
            for end, toward in ends.items():
                if end not in on_line:
                    continue
                other = next(ref for ref in on_line if ref != end)
                orientation = plan.orientations.get(other)
                geometry = by_ref[other].geometry.get(orientation) if orientation is not None else None
                if geometry is None:
                    continue
                if any(pin in geometry.pins and geometry.pins[pin].normal[0] * toward > .5
                       for ref, pin in net.pins if ref == other):
                    found.add(net.net)
    return tuple(sorted(found))


def without_wire(nets: Sequence[Connection], names) -> list[Connection]:
    """``nets`` with every net in ``names`` drawn with a label at each pin (``style="label"``): no wire, a stub per pin.
    The other nets are returned as they are."""
    from dataclasses import replace
    chosen = set(names)
    return [replace(net, style="label", facing=None) if net.net in chosen else net for net in nets]


# ---------------------------------------------------------------------------------------------------------------------
# a part hung on a label net stands at its host's pin, joined by a short wire (docs/specs/flat-main-row.md, question 5)
#
# A net drawn with a label at each pin has no wire, so nothing pulls a part hung on it toward the pin it serves. With the
# switch on, the host pin and the parts hung on the net stay one wired group (one short wire, carrying one label); only the
# far pins get a label each. Both pieces carry the net's name, so the sheet's netlist is the same.

LABEL_HOSTS_ENV = "KICAD_AI_LABEL_HOSTS"     # a part hung on a label net is wired to its host pin; "0" turns it off
LABEL_PART_SUFFIX = " (labels)"              # the solver's name for a label net's far pins (never drawn under this name)


def label_hosts_on() -> bool:
    import os
    return os.environ.get(LABEL_HOSTS_ENV, "").strip() != "0"


def label_hosts(plan, symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], names) -> dict[str, tuple]:
    """For each net of ``names`` (drawn with labels), the pins that stay one short wire: the host pin first, then the pins
    on the net of the parts hung on it.

    The host is the plan's own: every ``Hang`` on the net (``Hang.wire``) names the pin it serves (``Hang.host``). A net
    qualifies when (1) all its hung parts serve one and the same pin; (2) that pin is on the net and its part is not hung
    on the net itself and is not a one-sided part (a connector: the line's end, where the far labels are); (3) at least one
    of the net's pins is left for a label (else the net is simply a wire). Stated on the plan's hangs and the parts' pin
    sides only; a net with no hung part is not in the result."""
    by_ref = {symbol.reference: symbol for symbol in symbols}
    by_net = {net.net: net for net in nets}
    found: dict[str, tuple] = {}
    for name in sorted(set(names)):
        net = by_net.get(name)
        hangs = [hang for hang in plan.hangs if hang.wire == name]
        if net is None or not hangs:
            continue
        hosts = {hang.host for hang in hangs}
        if len(hosts) != 1:
            continue
        reference, _, pin = next(iter(hosts)).rpartition(".")
        hung = {hang.reference for hang in hangs}
        if (reference, pin) not in net.pins or reference in hung:
            continue
        if reference not in by_ref or _is_one_sided(by_ref[reference]):
            continue
        group = ((reference, pin), *(p for p in net.pins if p[0] in hung))      # the host pin first
        if len(group) < 2 or len(group) >= len(net.pins):
            continue
        found[name] = group
    return found


def split_label_hosts(nets: Sequence[Connection], groups: Mapping[str, tuple]) -> list[Connection]:
    """``nets`` with each net of ``groups`` (``label_hosts``) cut in two: its group as a wire under the net's own name,
    and its other pins as a label net (``LABEL_PART_SUFFIX`` added to the name, since the solver keys nets by name)."""
    from dataclasses import replace
    out: list[Connection] = []
    for net in nets:
        group = groups.get(net.net)
        if not group:
            out.append(net)
            continue
        out.append(replace(net, pins=tuple(group), style="wire", facing=None))
        rest = tuple(p for p in net.pins if p not in set(group))
        out.append(replace(net, net=net.net + LABEL_PART_SUFFIX, pins=rest, style="label", facing=None))
    return out


# ---------------------------------------------------------------------------------------------------------------------
# backbones per rail (docs/specs/supply-backbone.md, "Backbones per rail, as built", 2026-12-13)
#
# The supply backbone as one global switch made piaa_power better and bms_supply and pmod_hv worse. This keeps a backbone
# only on a rail the line runs along and that carries several hung parts. It lives here, not in ``ladder_plan.py``, because
# that file's source is part of the solver cache key: editing it re-solves every sheet, and a sheet the filter leaves
# with no backbone must give the very plan (and cache key) of the switch off.

BACKBONE_RAILS_ENV = "KICAD_AI_BACKBONE_RAILS"   # "1": backbones on, only for the rails ``rail_backbones`` keeps
BACKBONE_RAIL_HANGS = 2                          # two-pin parts hung on the rail's wire, off the line, at least


def backbone_rails_on() -> bool:
    import os
    return os.environ.get(BACKBONE_RAILS_ENV, "").strip() != "0"


def rail_backbones(plan, symbols: Sequence[PlacedSymbol], backbones: Mapping) -> dict:
    """The backbones of ``backbones`` (net -> ``Backbone``) worth one shared wire; the rest keep a symbol on every pin.

    A backbone stays when either
    (1) the line runs along it: two parts standing next to each other on one line of the plan (``plan_lines``: a
        line's chain parts, left to right) both have a pin on it, so the row is that wire between them; and at least
        ``BACKBONE_RAIL_HANGS`` two-pin parts that are on no line hang on its wire (``Hang.wire``); or
    (2) it has two pins only, on two parts next to each other in the plan: neighbours on a line, or a line part and a
        two-pin part hung on the rail from it (an output with its one capacitor).  That is one short wire; with a
        symbol on each pin instead, the hung part may stand anywhere.
    A rail that only ends the line with several parts on it, a rail of a group on its own, a rail joining two
    neighbours with one part under it and a rail with a one-pin tap are left out.  Stated on the plan's lines
    and hangs and the parts' pin counts only."""
    if not backbones:
        return {}
    pin_count = {symbol.reference: len(symbol.geometry[symbol.orientation].pins) for symbol in symbols}
    lines = plan_lines(plan)
    on_line = {ref for line in lines for ref in line}
    kept = {}
    for net, backbone in sorted(backbones.items()):
        refs = {ref for ref, _pin in backbone.pins}
        along = any(a in refs and b in refs for line in lines for a, b in zip(line, line[1:]))
        hangs = [hang for hang in plan.hangs
                 if hang.wire == net and hang.reference not in on_line and pin_count.get(hang.reference) == 2]
        if along and len({hang.reference for hang in hangs}) >= BACKBONE_RAIL_HANGS:
            kept[net] = backbone
        elif len(backbone.pins) == 2 and len(refs) == 2 and (along or (
                len(hangs) == 1 and hangs[0].host.rsplit(".", 1)[0] in refs & on_line)):
            kept[net] = backbone
    return kept


def plan_rail_backbones(symbols: Sequence[PlacedSymbol], nets: Sequence[Connection], roles, *,
                        text_widths: Mapping[str, float] | None = None, gap_mm: float = 2.54,
                        slot_pitch_mm: float = 7.62, partial: bool = False):
    """``ladder_plan.plan_and_layout(..., backbones=True)`` with only the backbones ``rail_backbones`` keeps, at both of
    its steps (the first plan, and the plan again once the blocks that only feed or load a kept backbone hang from it).
    With none kept it returns ``plan_and_layout(..., backbones=False)``'s plan and placements, the very same objects."""
    from dataclasses import replace
    from .ladder_layout import ladder_layout
    from .ladder_plan import LayoutRecord, hang_from_backbones, plan_from_record, supply_backbones

    widths = text_widths or {}
    record = LayoutRecord(partial=partial)
    placements = ladder_layout(symbols, nets, roles, text_widths=widths, gap_mm=gap_mm, slot_pitch_mm=slot_pitch_mm,
                               record=record)
    plan = plan_from_record(record, symbols, nets)
    found = rail_backbones(plan, symbols, supply_backbones(plan, symbols, nets, roles))
    if not found:
        return plan, placements
    hung = hang_from_backbones(roles, symbols, nets, found)
    if hung is not roles:
        try:
            record = LayoutRecord(partial=partial)
            again = ladder_layout(symbols, nets, hung, text_widths=widths, gap_mm=gap_mm, slot_pitch_mm=slot_pitch_mm,
                                  record=record)
            replan = plan_from_record(record, symbols, nets)
            refound = rail_backbones(replan, symbols, supply_backbones(replan, symbols, nets, hung))
        except ValueError:
            refound = {}
        if set(found) <= set(refound):
            plan, placements, found = replan, again, refound
    return replace(plan, backbones=found), placements
