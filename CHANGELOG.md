# Changelog

All notable changes to AssertBoard are recorded here. This project is under active development during the 嘉立创 EDA AI Hardware Development Tool Ecosystem Warm-up Contest (2026-12-03 – 2027-02-12).

## [0.6.0] — 2026-12-17

### Added

- **Risk grading and fab-release decision** (`severity.py`): 33 blocker kinds, 15 minor kinds, remaining kinds default major; reports now carry `release` (`NO_GO` / `CONDITIONAL` / `PASS`, label, reason, blocking/conditional IDs and severity counts) and per-result `severity`. CLI `run` and HTML report show the decision, blocking items, severity chips and decidability.
- **Structured UNVERIFIABLE reason codes** (`reasons.py`): 7 stable codes (`EVIDENCE_MISSING`, `GEOMETRY_INCOMPLETE`, `TOPOLOGY_UNDECIDABLE`, `MANUAL_JUDGMENT`, `RULE_NOT_APPLICABLE`, `MODEL_DISAGREEMENT`, `OTHER`), remediation hints extracted from notes, and `decidability` summary (`(PASS+FAIL)/total`, counts by reason).
- **Version diff and CI gate** (`diff.py`, CLI `diff` / `gate`): buckets `fixed` / `new_fail` / `persisting` / `new_unverifiable` / `unverifiable_resolved` / `unchanged` / `added` / `removed`; policies `new-fail`, `new-fail-or-unverifiable`, `any-fail`; exit codes 0 pass / 1 blocked / 2 read error; Markdown, SARIF 2.1.0 and JUnit XML output. Documented in `docs/ci-gate.md`; GitHub Actions adds an offline gate smoke test.
- **Domain assertion template packs** (`templates.py`, CLI `suggest`): `mcu_min`, `i2c`, `usb_c`, `power`, `charger`, `can_rs485`; auto-detects modules from netlist part numbers and net names, validates candidate params against `check_param_types`, and is strictly read-only (`auto_write=False`).
- **10th runnable case `dfm-prod-min`**: 54 assertions = 51 PASS / 0 FAIL / 3 UNVERIFIABLE, `DFM-01..DFM-19` cover 19 new assertion kinds; `led_current_limit_resistor` joins `ldo-3v3-min` as `D1-11` (case 4 baseline now 54 = 50 PASS / 0 FAIL / 4 UNVERIFIABLE).
- **Defect injection for new assertions** (`inject.py`): `DFM_CASE` with control `G00` + `G01–G19` (19/19 detected, 0 false alarms in control); case 4 adds `F27` (LED without current-limit resistor) hitting `D1-11` (27/27 injected defects detected).
- **End-to-end upstream archive** (`docs/end-to-end-upstream/`): acceptance → repair proposals → repaired copy → regression → incremental and full gates, based on `cases/upstream-rc-filter` (before 5 PASS / 3 FAIL `NO_GO`; after 7 PASS / 1 FAIL; RC-2/RC-3 fixed, RC-8 persists; incremental gate passes, full gate blocks). Explicitly notes mechanical repair only edits the exported netlist copy, not the `.eprj3` project.

### Changed

- `evidence/pcb.py`: `_polygon_pad_extent` derives bounding width/height for polygon pads (e.g. Type-C pads with no `width`/`height`), removing zero-size pad geometry and turning `pcb_via_pad_clearance` from UNVERIFIABLE to PASS on `breath-led`.
- `cases/breath-led`: B1-20 description/source clarified to match its actual scope (U2 DC → R4.1 on `N2_DC`; RB bridging is judged by B1-21); baseline unchanged at 53 = 37 PASS / 9 FAIL / 7 UNVERIFIABLE; amendment section 22 records the rationale.
- `tests/test_pcb.py`: renet test now renames the whole VBUS track set, reflecting realistic Type-C pad geometry after polygon pad parsing.
- Baseline regenerated: 140 assertion kinds, 1012 unit tests, 10 runnable cases; README / Skill docs / snapshot numbers synchronized.

### Fixed

- Polygon pads parsed as 0×0 no longer cause false UNVERIFIABLE geometry results or invalid pad-clearance checks.
- Legacy tests and comments updated for case 4's 54-assertion baseline and 27 injected defects.

## [0.5.0] — 2026-12-16

### Added

- **Assertion engine: 120 → 140 kinds** (20 new coverage assertions):
  - Netlist/attribute: `component_attribute_present`, `pins_common_net`, `component_value_parseable`, `led_current_limit_resistor`, `netlist_designators_valid`.
  - PCB geometry/DFM: `pcb_track_pad_clearance`, `pcb_via_pad_clearance`, `pcb_hole_to_hole_clearance`, `pcb_pad_annular_ring`, `pcb_track_width_window`, `pcb_net_group_length_match`, `pcb_net_via_count_limit`, `pcb_mounting_holes_present`, `pcb_board_outline_valid`, `pcb_copper_net_sync`.
  - Production/silkscreen: `cpl_excludes_dnp`, `cpl_designator_unique`, `gerber_members_nonempty`, `bom_supplier_part_present`, `pcb_silkscreen_over_via`.
- Parameter semantic validation (`coverage_intent_error`), `KIND_SPECS`/`PARAM_TYPES` entries, netlist-dependency registration, Skill catalog `assertion-catalog-140.md`, and per-kind positive/negative tests.
- `PcbPad.hole_type` exposes SLOT hole metadata; `pcb_pad_annular_ring` reports slotted pads as UNVERIFIABLE instead of applying the round-hole formula.

### Changed

- Baseline regenerated: 140 assertion kinds, 980 unit tests, 9 runnable cases; README/skill docs and submission snapshot numbers synchronized.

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