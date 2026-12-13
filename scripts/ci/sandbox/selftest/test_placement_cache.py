"""The solver's disk cache: a hit is the fresh answer, and any input of the answer changes the key."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SANDBOX = Path(__file__).resolve().parents[1]
REPO = SANDBOX.parents[2]
for path in (SANDBOX, REPO):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from sbx import ladder, placement_cache  # noqa: E402
from backend.schematic import ladder_fixture, ladder_solve  # noqa: E402
from backend.schematic.orientation import Orientation  # noqa: E402

FIXTURE = ladder_fixture.load_fixture(REPO / "tests" / "fixtures" / "ladder" / "lm317.json")


def key(**changes):
    given = dict(plan=FIXTURE.plan, symbols=FIXTURE.symbols, nets=FIXTURE.nets, gap_mm=2.54, pitch_mm=7.62, hint=None,
                 seeds=(7, 11), budget=20.0)
    given.update(changes)
    return placement_cache.key(given.pop("plan"), given.pop("symbols"), given.pop("nets"), **given)


class KeyTests(unittest.TestCase):
    def test_the_same_inputs_have_the_same_key(self):
        self.assertEqual(key(), key())

    def test_each_input_of_the_answer_changes_the_key(self):
        base = key()
        first = FIXTURE.symbols[0]
        turned = next(o for o in first.geometry if o != first.orientation)
        changes = {
            "plan": replace(FIXTURE.plan, rows=FIXTURE.plan.rows[:-1]) if len(FIXTURE.plan.rows) > 1 else replace(FIXTURE.plan, sequence=()),
            "symbols": [replace(first, orientation=turned), *FIXTURE.symbols[1:]],
            "nets": [*FIXTURE.nets[1:]],
            "gap_mm": 5.08,
            "pitch_mm": 5.08,
            "seeds": (7,),
            "budget": 40.0,
            "hint": {first.reference: SimpleNamespace(position=(0.0, 0.0), orientation=Orientation(0))},
        }
        for name, value in changes.items():
            with self.subTest(name):
                self.assertNotEqual(key(**{name: value}), base)

    def test_the_source_of_the_solver_or_the_plan_changes_the_key(self):
        base = key()
        with tempfile.TemporaryDirectory() as folder:
            copies = []
            for name in placement_cache.SOURCES:
                copy = Path(folder) / Path(name).name
                copy.write_bytes((REPO / name).read_bytes())
                copies.append(copy)
            with mock.patch.object(placement_cache.env, "REPO_ROOT", Path(folder)), \
                    mock.patch.object(placement_cache, "SOURCES", tuple(c.name for c in copies)):
                same = key()
                copies[0].write_bytes(copies[0].read_bytes() + b"\n# changed\n")
                self.assertNotEqual(key(), same)
        self.assertNotEqual(base, "")


class RoundTripTests(unittest.TestCase):
    def test_a_stored_answer_reads_back_to_the_same_placements_wires_and_status(self):
        with mock.patch.object(ladder_solve, "_SOLVER_DETERMINISTIC_TIME", 2.0):
            fresh = ladder_solve.legalise(FIXTURE.plan, FIXTURE.symbols, FIXTURE.nets, seeds=(7,))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(placement_cache, "directory", lambda: Path(folder)):
            placement_cache.store("abc", fresh, fresh.status)
            back = placement_cache.load("abc")
            self.assertEqual(dict(back), dict(fresh))
            self.assertEqual(back.wires, fresh.wires)
            self.assertEqual(back.status, fresh.status)
            same = lambda r: json.dumps(placement_cache.encode(r, r.status), sort_keys=True, default=str)
            self.assertEqual(same(back), same(fresh))
            self.assertIsNone(placement_cache.load("missing"))


class PlacementsPathTests(unittest.TestCase):
    def solve(self, folder, **environment):
        roles = SimpleNamespace(other=())
        base = {ladder.SOLVER_ENV: "cpsat", ladder.SEEDS_ENV: "7", "KICAD_AI_LADDER_CACHE": "1",
                "KICAD_AI_BACKBONE_RAILS": "0"}      # the planner is a stub here: the per-rail filter is not the subject
        base.update(environment)
        with mock.patch.dict(os.environ, base), mock.patch.object(placement_cache, "directory", lambda: Path(folder)), \
                mock.patch("backend.schematic.ladder_plan.plan_and_layout", return_value=(FIXTURE.plan, {})), \
                mock.patch.object(ladder, "text_widths", lambda _intent: {}), \
                mock.patch.object(ladder_solve, "_SOLVER_DETERMINISTIC_TIME", 2.0):
            return ladder._placements(FIXTURE.symbols, FIXTURE.nets, None, roles, "lm317")

    def test_a_hit_returns_the_fresh_placements_and_says_so_and_the_switch_and_the_inputs_matter(self):
        with tempfile.TemporaryDirectory() as folder:
            fresh, note, wires = self.solve(folder)
            self.assertNotIn("[cached]", note)
            hit, note, hit_wires = self.solve(folder)
            self.assertIn("[cached]", note)
            self.assertEqual(json.dumps(placement_cache.encode(hit, "x")["placements"], sort_keys=True),
                             json.dumps(placement_cache.encode(fresh, "x")["placements"], sort_keys=True))
            self.assertEqual(hit_wires, wires)
            self.assertNotIn("[cached]", self.solve(folder, **{ladder.SEEDS_ENV: "11"})[1])       # another seed list: a miss
            self.assertNotIn("[cached]", self.solve(folder, KICAD_AI_LADDER_CACHE="0")[1])         # switched off: solved
            self.assertEqual(len(list(Path(folder).glob("*.json"))), 2)


if __name__ == "__main__":
    unittest.main()


def circuit(**changes):
    refine = {"solver": "refine", "args": [list(FIXTURE.symbols), list(FIXTURE.nets)], "kwargs": {"reach": {}, "half_widths": None}}
    refine.update(changes)
    return {"refine": refine}


class PoseKeyTests(unittest.TestCase):
    """The engine's pose (a replay of the recorded refinement) is cached on the circuit and the source the replay runs."""

    def test_the_same_circuit_has_the_same_key_and_each_input_changes_it(self):
        base = placement_cache.pose_key(circuit())
        self.assertEqual(base, placement_cache.pose_key(circuit()))
        first = FIXTURE.symbols[0]
        turned = next(o for o in first.geometry if o != first.orientation)
        changes = (
            {"args": [[replace(first, orientation=turned), *FIXTURE.symbols[1:]], list(FIXTURE.nets)]},
            {"args": [list(FIXTURE.symbols), list(FIXTURE.nets)[1:]]},
            {"kwargs": {"reach": {}, "half_widths": {"a": 1.0}}},
            {"kwargs": {"reach": {}, "half_widths": None, "extra": 1}},
        )
        for change in changes:
            self.assertNotEqual(placement_cache.pose_key(circuit(**change)), base)
        other = circuit()
        other["seed"] = {"solver": "seed", "args": [], "kwargs": {}}
        self.assertNotEqual(placement_cache.pose_key(other), base)

    def test_the_source_of_every_module_the_replay_runs_changes_the_key(self):
        needed = {"placement_refinement.py", "orientation.py", "placement_replay.py"}
        self.assertTrue(needed <= {Path(n).name for n in placement_cache.POSE_SOURCES})
        with tempfile.TemporaryDirectory() as folder:
            copies = []
            for name in placement_cache.POSE_SOURCES:
                copy = Path(folder) / Path(name).name
                copy.write_bytes((REPO / name).read_bytes())
                copies.append(copy)
            with mock.patch.object(placement_cache.env, "REPO_ROOT", Path(folder)), \
                    mock.patch.object(placement_cache, "POSE_SOURCES", tuple(c.name for c in copies)):
                same = placement_cache.pose_key(circuit())
                for copy in copies:
                    original = copy.read_bytes()
                    copy.write_bytes(original + b"\n# changed\n")
                    self.assertNotEqual(placement_cache.pose_key(circuit()), same, copy.name)
                    copy.write_bytes(original)
                self.assertEqual(placement_cache.pose_key(circuit()), same)

    def test_the_replay_imports_nothing_of_the_repo_beyond_the_sources_keyed(self):
        import ast
        modules = set()
        for name in ("backend/schematic/placement_refinement.py", "backend/schematic/orientation.py"):
            for node in ast.walk(ast.parse((REPO / name).read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith(("backend", "scripts"))):
                    modules.add(("." * node.level) + (node.module or ""))
                elif isinstance(node, ast.Import):
                    modules.update(a.name for a in node.names if a.name.startswith(("backend", "scripts")))
        self.assertEqual(modules, {".orientation"})

    def test_a_circuit_without_a_stable_repr_has_no_key(self):
        with self.assertRaises(ValueError):
            placement_cache.pose_key(circuit(kwargs={"reach": {"a"}}))
        with self.assertRaises(ValueError):
            placement_cache.pose_key(circuit(kwargs={"reach": object()}))


class PoseRoundTripTests(unittest.TestCase):
    def test_stored_symbols_read_back_equal(self):
        symbols = list(FIXTURE.symbols)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(placement_cache, "pose_directory", lambda: Path(folder)):
            placement_cache.store_pose("abc", symbols)
            back = placement_cache.load_pose("abc")
            self.assertEqual(back, symbols)
            self.assertEqual(repr(back), repr(symbols))
            self.assertIsNone(placement_cache.load_pose("missing"))
            (Path(folder) / "torn.pkl").write_bytes(b"not a pickle")
            self.assertIsNone(placement_cache.load_pose("torn"))
            (Path(folder) / "other.pkl").write_bytes((Path(folder) / "abc.pkl").read_bytes())
            self.assertIsNone(placement_cache.load_pose("other"))          # an entry under another key is not this circuit's

    def test_engine_pose_replays_once_then_reads_back_and_the_switch_turns_it_off(self):
        symbols = list(FIXTURE.symbols)
        calls = []

        def replay(given, stages):
            calls.append(stages)
            return SimpleNamespace(symbols=list(symbols))

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(placement_cache, "pose_directory", lambda: Path(folder)), \
                mock.patch.object(ladder.placement_replay, "replay", replay), mock.patch.dict(os.environ, {"KICAD_AI_LADDER_CACHE": "1"}):
            fresh = ladder.engine_pose(circuit())
            hit = ladder.engine_pose(circuit())
            self.assertEqual(len(calls), 1)
            self.assertEqual(hit, fresh)
            self.assertEqual(repr(hit), repr(fresh))
            with mock.patch.dict(os.environ, {"KICAD_AI_LADDER_CACHE": "0"}):
                ladder.engine_pose(circuit())
            self.assertEqual(len(calls), 2)
            ladder.engine_pose(circuit(kwargs={"reach": {}, "half_widths": {"a": 2.0}}))      # another circuit: replayed
            self.assertEqual(len(calls), 3)
            ladder.engine_pose(circuit(kwargs={"reach": {"a"}}))                                 # no stable repr: replayed, not stored
            self.assertEqual(len(calls), 4)
            self.assertEqual(len(list(Path(folder).glob("*.pkl"))), 2)
