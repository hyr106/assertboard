# AssertBoard — Assertion-Based Board Acceptance Agent

[![CI](https://github.com/hyr106/assertboard/actions/workflows/ci.yml/badge.svg)](https://github.com/hyr106/assertboard/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/hyr106/assertboard)](https://github.com/hyr106/assertboard/releases)
[![License](https://img.shields.io/github/license/hyr106/assertboard)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)

[中文 README](README.md)

**Don't trust the generation process. Trust the engineering files.**

AssertBoard is an independent acceptance gate for the step *after* an AI draws a schematic/PCB and *before* fabrication. It turns design intent into decidable electrical assertions (140 kinds), collects real evidence from JLCEDA Pro project files (`.eprj3`/`.esch2`/`.epcb2`/exports) and the `lceda-pro` CLI runtime, and reports **PASS / FAIL / UNVERIFIABLE** with page, designator, pin, net and coordinate locations. It does not draw boards — it audits the boards drawn by any agent and can be chained downstream of a generation agent.

![AssertBoard HTML report preview](docs/assets/report-preview.png)

## Why

DRC/ERC only catch rule violations, not mismatches against intent: a missing I2C pull-up, an omitted power connection, an address conflict, or a footprint that disagrees with the BOM. AssertBoard encodes those requirements as explicit assertions, evaluates them against the actual project data, and keeps human review for anything it cannot prove.

## Core capabilities

- **140 assertion kinds** across schematic topology, bus/interface protection, power/analog safety, high-speed multi-layer SI/PI, PCB DFM / high-voltage / SMT yield, and production/BOM/runtime evidence.
- **Real evidence, never self-reported**: netlist, BOM, CPL, Gerber, PCB geometry, plus runtime probes for ERC/DRC/overlap/stackup/library data.
- **Intent → assertions**: `assertboard generate` with an engineering evidence digest, anti-blindspot prompt, coverage audit and a zero-ERROR dry-run repair loop.
- **Multi-model cross-check**: blind reviewers judge each assertion independently against the evidence; disagreements escalate to human review, and **model votes never override the engine verdict**.
- **Read-only MCP server** (8 tools) and an **Agent Skill** package for host agents.
- **18 runnable cases**, including both official contest tutorial boards (`prompt-badge-4layer` 4-layer, `official-6layer-esp32p4` 6-layer), 6-layer and 8-layer high-speed boards, a 2-layer LED breathing board with defect-injection ground truth, a small RC low-pass board, a DFM/production case, a real M3 mounting-hole case, SMT fiducial-marker, crystal-keepout, QFN-fanout, HV-creepage, differential-pair-skew and 8×32 LED-matrix fixtures, and the netlist-only `schematic-blocks-min` coverage fixture.
- **v0.7.24 anti-vacuous evidence guard for staged candidates**: `check_crosscheck_expansion.py` now requires every PASS candidate evidence to contain at least one numeric measurement (`all_evidence_substantive`); `net_forbidden_members` evidence includes checked-member and net-pin counts, with regenerated `verification.json` (1092 tests total).
- **v0.7.23 MCP incremental gate via `since_report`**: `run_acceptance` accepts an optional previous report JSON (`since_report`) and `fail_on` policy, returning `baseline_comparison` (increment summary, gate pass/fail, new/persisting failures, new UNVERIFIABLE, fixed items) plus `gate_exit_code_would_be`; malformed/missing baselines and unknown policies return readable MCP errors (1091 tests total).
- **v0.7.22 MCP `run_acceptance` returns release verdict and decidability**: payload now includes `release` (`PASS` / `CONDITIONAL` / `NO_GO` with blocking IDs and severity counts), `decidability` (decidable rate and UNVERIFIABLE reason breakdown) and passes through `runtime_provenance` when present (1088 tests total).
- **v0.7.21 broader document-number guard**: `tools/sync_doc_numbers.py` now also checks and syncs README's acceptance-table regression count, `check_submission.py` static/full counts in `docs/goal-alignment.md`, and the `format validate` test count in `docs/project-brief.md`; baseline adds `format_tests`, `submission_static` and `submission_full` (1087 tests total), fixing stale `1084` / `33/33` / `28/28` figures.
- **v0.7.20 bidirectional PASS/FAIL test guard**: `tools/check_kind_test_coverage.py` now requires every kind except `manual_confirm` to be evaluated with both PASS and FAIL somewhere in the offline regression suite, not merely invoked once. Added negative tests for `battery_charger_safety_network`, `i2c_pullup_bus_integrity` and `pcb_pad_to_pad_clearance`, a balanced PASS test for `pcb_layer_copper_usage_balance`, and a regression test asserting archived format-validation evidence is byte-identical with or without the CLI (1085 tests).
- **v0.7.19 CI determinism fix**: when a case ships `runtime/format-validation.json` matching the current PCB sha256, `pcb_format_crosscheck` now prefers that archived official result in both local and CLI-less CI environments (live `lceda-pro` only runs when no verified archive exists), keeping evidence and `verification.json` identical across environments and turning v0.7.18 CI green.
- **v0.7.18 archived format-validation fallback and expansion batch 12**: `pcb_format_crosscheck` may fall back to `runtime/format-validation.json` only when `lceda-pro` is unavailable and the archived PCB sha256 still matches, explicitly labelled as archived evidence; missing/stale archives remain `UNVERIFIABLE` (`tools/build_format_validation_archive.py`, four new tests). `X-DFM-16` covers the last open `pcb_format_crosscheck` gap: staging now holds **75 candidates / 14 cases / 65 `no_local_case` kinds** (65 → 0 remaining), all decidable offline with zero drift.
- **v0.7.17 differential-pair and LED-matrix fixtures, expansion batch 11**: adds `diff-pair-min` (17th case, `DIFF_SDA_SCL` skew ≈3.566 mm ≤4.0 mm; `X-DIFF-1`) and `led-matrix-min` (18th case, deterministic 256-LED 8×32 matrix with 276-component netlist/BOM and fresh `lceda-pro 4.1.128` runtime evidence 256/256; `X-LED-1`); refreshes `breath-led` runtime evidence and stages `X-BREATH-5/6`, `X-DFM-15`. Staging reached **74 candidates / 14 cases / 64 kinds** (65 → 1 remaining).
- **v0.7.16 expansion batch 10 (DRC groups / slot cutout / HV creepage) and 16th case**: adds runtime DRC candidates on `breath-led` (`pcb_drc_gate`, `pcb_drc_groups`), slot-cutout candidate `X-DFM-14` on `dfm-prod-min` (§9 cutout x=22–25 mm/y=15–17 mm, ≥1.0 mm copper clearance), and deterministic fixture case `hv-creepage-min` (0603 two-pad placeholder `U2` carrying `HV_DC`; builder `tools/build_hv_creepage_case.py`) with candidate `X-HV-1` (`pcb_creepage_hv_clearance`, measured 7.3118 mm). Staging now holds **69 candidates / 12 cases / 59 `no_local_case` kinds** (65 → 6 remaining), all PASS offline with zero drift.
- **v0.7.15 expansion batch 9 (QFN fanout via pitch) and 15th case**: adds deterministic fixture case `qfn-fanout-min` (8-pad QFN placeholder `U2` + two fanout vias at 1.3 mm pitch, 0.3048 mm hole, 0.6096 mm diameter; builder `tools/build_qfn_fanout_case.py`) and candidate `X-QFN-1` (`pcb_bga_escape_via_pitch`). Staging now holds **65 candidates / 11 cases / 55 `no_local_case` kinds** (65 → 10 remaining), all PASS offline with zero drift.
- **v0.7.14 expansion batch 8 (component height zone)**: `dfm-prod-min/intent.md` gains §8 structural height baseline (TOP main area x=8–30 mm, y=0–20 mm ≤2.0 mm; height table 0.55/1.75/7.00 mm). Candidate `X-DFM-13` (`pcb_component_height_zone`) staged; staging now holds **64 candidates / 10 cases / 54 `no_local_case` kinds** (65 → 11 remaining), all PASS offline with zero drift.
- **v0.7.13 expansion batch 7 (crystal keepout) and 14th case**: adds deterministic fixture case `crystal-guard-min` (two-pad crystal placeholder `Y1` in an empty top-left area, 2.0 mm pad pitch, 0.5 mm guard margin; builder `tools/build_crystal_guard_case.py`) and candidate `X-CRY-1` (`pcb_antenna_and_crystal_guard`). Staging now holds **63 candidates / 10 cases / 53 `no_local_case` kinds** (65 → 12 remaining), all PASS offline with zero drift.
- **v0.7.12 expansion batch 6 (SMT fiducial markers) and 13th case**: adds deterministic fixture case `smt-fiducial-min` (three 1.0 mm circular fiducials `FID1/FID2/FID3`, 3.5 mm from board edge, ≥12 mm apart, non-collinear; builder `tools/build_smt_fiducial_case.py`) and candidate `X-FID-1` (`pcb_fiducial_markers_present`). Staging now holds **62 candidates / 9 cases / 52 `no_local_case` kinds** (65 → 13 remaining), all PASS offline with zero drift.
- **v0.7.11 expansion batch 5 (runtime + via-in-pad)**: adds 8 intent-traceable candidates (`upstream-rc-filter` 7 covering runtime component count, ERC clean, stackup thickness, BOM quantity match, manufacture files, key parts; `six-layer-hs` 1 covering via-in-pad). Staging now holds **61 candidates / 8 cases / 51 `no_local_case` kinds** (65 → 14 remaining), all PASS offline with zero drift; expansion preflight now resolves case-local relative project paths correctly.
- **v0.7.10 expansion batch 4 (PCB DFM geometry)**: adds 12 intent-traceable candidates (`dfm-prod-min` 10, `six-layer-hs` 1, `mounting-holes-m3` 1) covering silkscreen-over-pad, rotation alignment, courtyard clearance, tombstone symmetry, acid traps, solder-mask bridge, pad-to-pad clearance, copper balance, IPC-2221 trace current capacity, decoupling pad distance, high-speed open-stub length, and mounting-hole keepout; staging now holds **53 candidates / 7 cases / 44 `no_local_case` kinds** (65 → 21 remaining), all PASS offline with zero drift. Intent docs gain explicit §7 DFM baseline, high-speed stub clause, and keepout-radius clauses.
- **v0.7.9 schematic coverage fixture and expansion batch 3**: adds the 12th runnable case `schematic-blocks-min` (57-component netlist-only fixture with six intent modules) covering 18 schematic `no_local_case` kinds; `docs/crosscheck-expansion/` now stages **41 intent-traceable candidate assertions across 5 cases and 32 of the 65 `no_local_case` kinds** (65 → 33 remaining), all PASS offline with zero drift in existing verdicts. Candidates stay unmerged until the Feb 1–5 API window; `tools/check_crosscheck_expansion.py --check` guards this offline (CI wired, no real API calls).
- **v0.7.6 reviewer API preflight**: `assertboard probe-reviewers --reviewer vendor/model ...` sends one minimal request per reviewer with no retries, reports ok/error, latency, token usage and `quota_exhausted` (HTTP 402 / `insufficient_quota` / balance errors), supports `--timeout`, `--max-tokens`, `--json PATH` and `--quiet`; exit codes 0 = all ready, 1 = any failed, 2 = bad arguments. Single-reviewer probes are allowed while `crosscheck` still requires at least two reviewers. 9 offline tests (no real API calls).
- **v0.7.5 resumable crosscheck**: `crosscheck --resume <prior-study.json>` reuses prior successful (`ok=true`) reviews only when case, blind mode, prompt fingerprint and digest fingerprint match, re-running only missing/failed slots; reused reviews are tagged `reused=true`, `real_model_calls` counts only new calls, and study/record/report expose `resume` metadata (3 new tests). See `docs/optimization-plan-2027-02-10.md` for the schedule through the Feb 10, 2027 deadline.
- **v0.7.4 crosscheck budget protection and intent-coverage drilldown**: HTTP 402/quota failures are never retried and trip a thread-safe reviewer circuit breaker (`quota_circuit_breaker`, remaining slots skipped with `skipped_reason="quota_exhausted"`); `crosscheck --max-calls N` enforces a hard batch-wide real-call budget across retries/rechecks (`call_budget`, fixture mode `fixture_ignored`); `intent-coverage` now lists `uncovered_subitems` with line numbers and deterministic `suggested_kinds` per uncovered section in JSON/Markdown (4 new crosscheck tests).
- **v0.7.3 exact geometry, blind-review coverage, 100+ defect benchmark and intent coverage**: rotated-rectangle pad distance, track/arc exact clearance and 64-segment arc sampling (7 new tests; digest `4.12`/`4.13` report 407 pairs with min `0.0361 mm` and min track spacing `0.1047 mm`); blind prompt `/2` adds verdict-filtered `intent_excerpt` and default `--conflict-recheck` with `conflict_initial`; rerun of the 15 disputed items archives **13/15 consensus, 2 escalated (`C3-1`, `DFM-12`), 0 engine flips** with the deepseek HTTP 402 quota outage recorded honestly and a 4-vendor supplement (`docs/crosscheck-runs/v7-5vendor-digest4/`); blind-review coverage ledger **75 covered / 0 partial / 0 missing / 65 no_local_case** guarded in CI (`docs/crosscheck-coverage/`); unified defect benchmark covers **7 cases, 102/102 non-control defects detected, 122/122 expected assertions hit, 0 expected UNVERIFIABLE, 0 control false alarms** (`docs/defect-injection-unified/`); runtime provenance appears in reports/handoff; `intent-coverage` and `generate --coverage-json/--coverage-md` measure intent-section, source-traceability and table-item coverage.
- **v0.7.2 digest semantics and reviewer retries**: the blind-review digest now documents copper-layer IDs (1=top, 2=bottom, 12=multi-layer through-hole), pad bounding-box/drill-0 semantics, track centerline/width basis, silkscreen centerline basis and empty-body tombstone vs parse-failure distinction (`dfm-prod-min` digest 16,925 chars, sha256 prefix `5d5bb709bf5d9df3`); `crosscheck --retries N --retry-delay S` retries failed/invalid single-reviewer calls while accumulating `attempts`, `previous_errors`, usage and `real_model_calls` (7 new tests, fixture mode reports `fixture_ignored`); a cross-case digest integrity guard checks size bounds, verdict/ID/path leakage and explicit failure on external/runtime-only cases (2 new tests); re-running the 15 disputed items with 5 vendors gives 75 single-attempt real calls, 0 failed/incomplete, 11 consensus / 4 disputes escalated (digest2 merged: 10 / 5), engine verdicts unchanged (`docs/crosscheck-runs/v6-5vendor-digest3/`).
- **v0.7.1 digest completeness and live-repair closure**: the blind-review digest now adds board-outline vertices, pad geometry and drill holes, track/arc lengths, via contact layers, silkscreen geometry, copper-primitive net inventory, component rotation, BOM DNP, PCB parse statistics and per-entry Gerber sizes (`dfm-prod-min` digest ~7.6k → 16,705 chars; four new tests, no verdict/ID leakage); re-running the 15 disputed items with the enriched digest plus a 420s retry for `C1-1`/`C2-4` yields 10/15 5-vendor consensus PASS and 5 escalated disputes with no engine flips (`docs/crosscheck-runs/v6-5vendor-digest2/`); live Source API repair now refreshes copy runtime evidence before regression (and resolves `<case>/project/*.eprj3`), verified on real `lceda-pro 4.1.128` (`passed / exit 0`, 5 PASS/3 FAIL → 7 PASS/1 FAIL, residual `RC-8`; `docs/end-to-end-handoff-live-recheck/`).
- **v0.7.0 workflow hardening**: the 11th case `mounting-holes-m3` adds real M3 holes with positive/negative tests; `led_current_limit_resistor` rejects single-end floating chains; `handoff` / `watch` now auto-compare the previous revision of the same assertion set, emit `diff.json` / `diff.md` and embed an `incremental` object in `gate.json` (`--since`, `--fail-on`); `kinds --json/--describe` exposes default severity, UNV reason codes with remediation hints, and `suggest` template-pack membership; live `lceda-pro` handoff→gate→diff archive and 5-vendor blind review of all 20 new assertion kinds are archived under `docs/end-to-end-handoff-live/` and `docs/crosscheck-runs/v6-5vendor/`.
- **v0.6.0 workflow additions**: risk grading and fab-release decision (NO_GO / CONDITIONAL / PASS); structured UNVERIFIABLE reason codes with remediation advice and decidability rate; `assertboard diff` / `gate` incremental comparison with SARIF 2.1.0 and JUnit XML outputs; `assertboard suggest` domain template packs (read-only candidates); 10th runnable case `dfm-prod-min` covering 19 new DFM/production kinds with G00–G19 defect injection (19/19 detected); end-to-end upstream acceptance → repair proposal → regression archive under `docs/end-to-end-upstream/`.

## Quick start

```bash
# Python 3.10+, zero third-party dependencies
export PYTHONPATH=src
python -m assertboard doctor
python -m assertboard run cases/breath-led --md report.md --html report.html
python -m assertboard kinds --describe topology_path
```

Generate assertions and cross-check them (requires API keys):

```bash
python -m assertboard generate cases/breath-led --intent-file cases/breath-led/intent.md \
    --with-engineering-evidence --provider deepseek --model deepseek-chat \
    --out out/assertions.generated.json --record out/gen.record.json --verify

python -m assertboard crosscheck cases/breath-led --blind \
    --reviewer deepseek/deepseek-chat --reviewer gemini/gemini-4-neon \
    --json out/crosscheck.json --md out/crosscheck.md --record out/crosscheck.record.json
```

## Current baseline

See the auto-generated table at the top of [README.md](README.md#现行基线自动生成) (refreshed by `python tools/sync_doc_numbers.py` and checked in CI). Current snapshot: 140 assertion kinds, 16 runnable cases, 1080 tests; case 1 `breath-led` = 53 assertions (37 PASS / 9 FAIL / 7 UNVERIFIABLE).

## Docs

- [中文 README — full documentation](README.md)
- [Contest compliance](docs/contest-compliance.md) · [Submission intro](docs/submission-intro.md)
- [Cross-check run records (5 vendors, real calls)](docs/crosscheck-runs/README.md)
- [Model generation records](docs/model-runs/README.md)
- [Changelog](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).

> Contest entry for 嘉立创 EDA「AI 驱动硬件开发工具生态热身赛」, AI Agent track (2026-12-04 – ).