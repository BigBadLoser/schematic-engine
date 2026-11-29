You are picking up the KiCad schematic engine (a Linux cloud container; GitHub
BigBadLoser/schematic-engine, branch main). Start by reading docs/HANDOFF.md, then sections 4b and 4c of
docs/specs/ladder-placer.md. The handoff lists the owner's working rules; follow them exactly: crossings are priced,
never banned; no rule may name a circuit or part; every change comes with the 14-fixture table, a picture for sheet
changes and a plain statement of what got worse; the four demos must not get worse.

Use the sandbox Python for everything: scripts/ci/sandbox/.work/venv/bin/python (install the toolchain first: see "Running things" in the handoff) with PYTHONPATH=. from the
repository root. Run the unit suite first to confirm the tree is green.

Work as an orchestrator: give implementation items to agents working in git worktrees under .worktrees/, review their
tables and pictures, merge to main yourself and push (you have standing permission for this repository). Resume an
existing agent with a new item rather than starting a fresh one where you can.

Begin with the "Next session starts here" block at the top of the handoff's open items: verify and merge branch
fix-uno-bitaxe (bitaxe_power and uno_r4_power), then the agreed router fix for gamma_preamp and pico_hbridge. Use
`python scripts/ci/check_all.py` (about an hour cold, minutes when cached) as the gate for every merge, and run one
agent's builds at a time. Show me the before/after table and pictures before merging.
