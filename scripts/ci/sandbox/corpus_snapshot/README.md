# Corpus snapshot

The files the ten corpus fixtures read, copied from the public projects listed in `MANIFEST.md` (URL and commit of each
clone), so the sandbox can build them on a machine without the corpus clones in `.work/corpus` (a cloud session, CI, a
fresh checkout). Each project's own licence file is kept beside its files; the folder layout is the clones' own, so the
project symbol tables (`sym-lib-table`, searched upward from a sheet) and their `${KIPRJMOD}` paths resolve unchanged.

`sbx/corpus.py` reads a sheet from the clone when it is there and from this snapshot otherwise; with both present the
two resolve their libraries identically. To refresh it, clone the corpus (`sandbox.py corpus`) and copy the same files
again.

`../recorded/` holds the one recorded run the demo builds take their placements from (`rec-1`: the solver's input dumps
only), for the same reason.
