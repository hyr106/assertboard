# Changelog

All notable changes to AssertBoard are recorded here. This project is under active development during the 嘉立创 EDA AI Hardware Development Tool Ecosystem Warm-up Contest (2026-12-03 – 2027-02-12).

## [0.4.0] — 2026-12-16

First public GitHub release. Highlights:

### Added

- **Assertion engine**: 120 assertion kinds spanning schematic topology, bus/interface protection, power/analog/reset safety, high-speed multi-layer SI/PI, PCB DFM/HV safety/SMT yield, and production/BOM/runtime evidence.
- **Real evidence sources**: zero-dependency readers for exported netlist / BOM / CPL / Gerber, `.epcb2` PCB geometry, plus `lceda-pro` CLI runtime evidence (ERC/DRC/overlap/stackup/library/production) with hash-guarded archives.
- **CLI**: `run`, `generate`, `inject`, `quality`, `crosscheck`, `repair`, `handoff`, `watch`, `runtime`, `format-check`, `kinds --json/--describe`, `doctor`.
- **Multi-model assertion generation**: intent → assertions with engineering evidence digest, anti-blindspot prompt, static coverage audit and zero-definition-ERROR dry-run repair loop. Four-vendor evaluation across three board types (2-layer / 6-layer / 8-layer) plus a new 2-layer RC low-pass board (`upstream-rc-filter`).
- **Multi-model cross-check**: blind review, disagreement escalates to human review, engine verdicts never flipped. 2026-12-16 full 5-vendor coverage of all 74 current assertions in cases 1 & 5 (370 live calls, 0 failed/incomplete).
- **Read-only MCP server** (`mcp/assertboard_mcp.py`, 8 tools) and an Agent Skill package (`skill/assertboard/`).
- **9 runnable cases** including both official contest tutorial boards (`prompt-badge-4layer`, `official-6layer-esp32p4`) and six-layer / eight-layer high-speed boards.
- **Docs & tooling**: baseline numbers auto-sync (`tools/sync_doc_numbers.py`), `tools/check_submission.py` 31-item checklist, CI workflow, `tools/check_kind_test_coverage.py` (120/120 evaluator coverage guard).

### Changed

- `lcsc_reselection` / `runtime_lcsc_reselection`: declared fields must match on **both** project and library sides; otherwise `UNVERIFIABLE`. Case 5 `PB-21` and case 1 `B1-27` moved from `PASS` to `UNVERIFIABLE`.
- Cross-check reason–verdict conflict detector: fixes for four classes of Chinese phrasing false positives, with regression tests.

### Fixed

- `bom_footprint_match` / related assertions no longer vacuously PASS when `compared = 0`; unknown designators become `UNVERIFIABLE`.
- Netlist parse failures degrade to `UNVERIFIABLE` instead of crashing.
- `generate` now supports case layouts where the EDA project lives under `<case>/project/`.

### Known issues

- Case 1 assertion `B1-20` has a description/parameter mismatch (description asks for U2 DC↔TH through RB, parameters only check `U2.7` and `R4.1` on `N2_DC`). Engine says `PASS`, 5/5 blind reviewers said `FAIL`. Kept unchanged pending design-owner decision; see `docs/crosscheck-runs/README.md` §四之七 and §八 item 14.

## [0.3.0] — earlier dev milestone

- Expanded from 59 to 120 assertion kinds with full coverage tests.
- Added official six-layer AI board case `official-6layer-esp32p4`, runtime-only evidence support and `pcb_name` / `sch_name` selectors.
- Added `assertboard kinds --json / --describe`, MCP `describe`, and KIND_SPECS consistency guard.