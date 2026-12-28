# AssertBoard — Assertion-Based Board Acceptance Agent

[![CI](https://github.com/hyr106/assertboard/actions/workflows/ci.yml/badge.svg)](https://github.com/hyr106/assertboard/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/hyr106/assertboard)](https://github.com/hyr106/assertboard/releases)
[![License](https://img.shields.io/github/license/hyr106/assertboard)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue)](https://www.python.org/)

[中文 README](README.md)

**Don't trust the generation process. Trust the engineering files.**

AssertBoard is an independent acceptance gate for the step *after* an AI draws a schematic/PCB and *before* fabrication. It turns design intent into decidable electrical assertions (144 kinds), collects real evidence from JLCEDA Pro project files (`.eprj3`/`.esch2`/`.epcb2`/exports) and the `lceda-pro` CLI runtime, and reports **PASS / FAIL / UNVERIFIABLE** with page, designator, pin, net and coordinate locations. It does not draw boards — it audits the boards drawn by any agent and can be chained downstream of a generation agent.

![AssertBoard HTML report preview](docs/assets/report-preview.png)

## Why

DRC/ERC only catch rule violations, not mismatches against intent: a missing I2C pull-up, an omitted power connection, an address conflict, or a footprint that disagrees with the BOM. AssertBoard encodes those requirements as explicit assertions, evaluates them against the actual project data, and keeps human review for anything it cannot prove.

## Core capabilities

- **144 assertion kinds** across schematic topology, bus/interface protection, power/analog safety, high-speed multi-layer SI/PI, PCB DFM / high-voltage / SMT yield, production/BOM/runtime evidence, and **offline component snapshots** (supply/stock/EOL, datasheet extraction, derating, thermal margin, SPICE operating point).
- **Real evidence, never self-reported**: netlist, BOM, CPL, Gerber, PCB geometry, plus runtime probes for ERC/DRC/overlap/stackup/library data.
- **Intent → assertions**: `assertboard generate` with an engineering evidence digest, anti-blindspot prompt, coverage audit and a zero-ERROR dry-run repair loop.
- **Multi-model cross-check**: blind reviewers judge each assertion independently against the evidence; disagreements escalate to human review, and **model votes never override the engine verdict**.
- **Read-only MCP server** (11 tools, including `diff_reports`, `gate_report` and `suggest_assertions`), an **Agent Skill** package, a **GitHub Action**, a **reusable `workflow_call` gate workflow** and a **pre-commit hook** for host agents and CI.
- **19 runnable cases**, including the offline-snapshot case `power-snapshot-min`, both official contest tutorial boards (`prompt-badge-4layer` 4-layer, `official-6layer-esp32p4` 6-layer), 6-layer and 8-layer high-speed boards, a 2-layer LED breathing board with defect-injection ground truth, a small RC low-pass board, a DFM/production case, a real M3 mounting-hole case, SMT fiducial-marker, crystal-keepout, QFN-fanout, HV-creepage, differential-pair-skew and 8×32 LED-matrix fixtures, and the netlist-only `schematic-blocks-min` coverage fixture.
- **GitHub Action**: the composite `AssertBoard Gate` action (`action.yml` → `tools/github_action.py`) runs acceptance, gate, Job Summary and step outputs in one call. Incremental baseline mode (`baseline-report`) blocks only new failures, while existing FAILs stay visible; SARIF 2.1.0 and JUnit XML outputs plug into Code Scanning and test reports; an optional sticky PR comment (`pr-comment: auto`) is created or updated in place without spamming the PR. See [docs/ci-gate.md](docs/ci-gate.md).
- **Offline component snapshots** ([docs/device-snapshots.md](docs/device-snapshots.md)): `supply-snapshot.json` + `lcsc_supply_status` turn "is the part in stock / EOL / within BOM budget" from `UNVERIFIABLE` into a decidable verdict (missing snapshot stays `UNVERIFIABLE`); `datasheet-snapshot.json` + `assertboard supply` (offline HTML by default, explicit `--fetch` for network) generates `supply-snapshot.json` from LCSC product pages; `assertboard datasheet <pdf>` feeds `component_derating` and `thermal_margin` (with canonical unit conversion, AMR-section scoping, `--package` family-matrix/package-specific selection, and `--snapshot` / `--merge` direct snapshot generation that excludes conflicted fields and protects reviewed values); `spice_operating_point` checks exported ngspice/JSON operating points.
- **Current release line**: `v0.9.284` (2026-12-28) ships 144 assertion kinds, 19 runnable cases and 1780 tests, with **144/144 kinds covered** by real blind reviews (0 `partial` / `missing` / `no_local_case`). In v0.9.284, silkscreen geometry now models true stroke widths (`width`/`strokeWidth`), closed vs open polylines and `ARC`/`CIRCLE` outlines so `silkscreen_over_pad`/`silkscreen_over_via` evaluate ink edges (half-width) rather than centerlines; `pcb_mounting_hole_clearance` also checks non-exempt `POURED` copper using analytic L/A/C point-to-copper distances (voids respected, missing fill -> UNVERIFIABLE). Blind digest facts gained footprint UUID mapping, pour copper envelopes and hole-center-to-copper distances, real silk widths, pad-to-pad and per-net-pair clearance summaries, and component/system-library `Supplier Footprint` tables. Re-running all 14 candidates that lacked a 4/4 PASS in the prior 4-vendor recheck across the same 4 vendors (56/56 slots ok; zeoapi omitted due to exhausted quota) moved model PASS from 36 to 38 and UNVERIFIABLE from 16 to 11 (-31.25%), while FAIL went from 4 to 7 (verified by independent geometry checks to be model misreadings of bounding boxes, deflection vs interior angles and the non-GND exemption, or pre-existing quantifier ambiguity; model verdicts are preserved verbatim). Unanimous 4/4 PASS candidates rose from 0 to 3 (`X-BREATH-6`, `X-LDO-8`, `X-DFM-9`). Authoritative numbers live in `docs/baselines/current.json` and the auto-generated block in [README.md](README.md).
- **Version-by-version history**: see [CHANGELOG.md](CHANGELOG.md) (Chinese) and the run records under `docs/`.

## Quick start

```bash
# Python 3.9+, zero third-party dependencies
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

See the auto-generated table at the top of [README.md](README.md#现行基线自动生成) (refreshed by `python tools/sync_doc_numbers.py` and checked in CI) for the current snapshot — assertion kinds, full test count, runnable cases and per-case PASS/FAIL/UNVERIFIABLE counts. Case 1 `breath-led` = 53 assertions (37 PASS / 9 FAIL / 7 UNVERIFIABLE).

## Docs

- [中文 README — full documentation](README.md)
- [Contest compliance](docs/contest-compliance.md) · [Submission intro](docs/submission-intro.md)
- [Cross-check run records (5 vendors, real calls)](docs/crosscheck-runs/README.md)
- [Model generation records](docs/model-runs/README.md)
- [Device snapshots: supply / datasheet / derating / thermal / SPICE](docs/device-snapshots.md)
- [Changelog](CHANGELOG.md)

## License

MIT — see [LICENSE](LICENSE).

> Contest entry for 嘉立创 EDA「AI 驱动硬件开发工具生态热身赛」, AI Agent track (2026-12-04 – ).