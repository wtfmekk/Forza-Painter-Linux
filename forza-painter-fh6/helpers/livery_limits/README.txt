Livery limit helper for Forza Painter Linux

This is a small Windows x64 command-line helper, launched in FH6's existing
Proton prefix by the native Python GUI. It has no native Windows GUI, no
third-party Go dependencies and no background service.

The stock 11 x uint16 pattern and +0x112 alignment heuristic were identified
from Tilted42o's LLO v0.4.5 source supplied by the user in LLO_V3.zip.
This helper is a new implementation of that data-table approach. It does
not redistribute the original LLO application, source or artwork.

Native checks:
  go test -v ./...
Cross-compile the Windows helper:
  bash build.sh
Set GO=/path/to/go if Go is not on PATH. The script writes
../../bin/livery-limits-helper.exe. CGO is not needed.

Operations: --action scan|apply|restore --limit 10000 --report REPORT.json
Apply/restore additionally require --plan PLAN.json from the previous report.
The Python bridge checks that plan's SHA256 before passing it to the helper.

Scan opens the game read-only. It searches committed writable private memory
for the stock pattern or uniform selected/10000/30000 patterns with the same
alignment heuristic as LLO. A complete scan and homogeneous set of 1–16
matches is required. This is pattern validation, not proof of object ownership.
The process creation time, PID, table addresses and expected values are
recorded. A scan expires after ten minutes. A game restart invalidates it.

Apply/restore recheck process identity and table provenance/values before
writing. Only 22 bytes per table are changed. The new values are read back.
A failing or partial write rolls back every attempted table, including the
partially written one; rollback is itself read back. An unverified recovery
is reported explicitly. No automatic write retries are performed.

Restore sets the stock 1000/3000 pattern; it does not delete or restore artwork.
A successful memory write does not establish that >3000-layer designs can
be generated/imported/saved/reloaded. Those are separate checks.
