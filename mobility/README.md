# Mobility backend: sequential-development study (PRIVATE)

This study is separate from ledgerflow and the interrupted-task experiment.
**Current stage: A/B specification and test-design review.** The application,
executable API acceptance suite and reference progression have not been built.
Nothing here authorizes a paid run or a memory-arm run.

The canonical source is `catalogue.json`. Generate the 50 human-readable packages
with `python3 tools/generate.py`, then run `python3 tools/validate.py` and
`python3 -m unittest discover -s tools/tests -v` from this directory.
The validator checks specifications, coverage mapping, dependency ordering and
generated-file consistency. Passing it is **not application gold validation**.

Each package under `requirements/RNN/` contains:

* `request.md`: natural user ask and all acceptance criteria, without dependency IDs;
* `examples.json`: public Given/When/Then examples;
* `test-design.json`: public/hidden test contracts, including criteria coverage;
* `dependencies.json`: private ordering/continuity metadata;
* `memory_hypothesis.md`: private, falsifiable diagnostic hypothesis;
* `reference.json`: pending predecessor/solution checkpoint and validation status.

Only request.md, public examples, active projected API/fixture contracts and eventual
public executable tests may reach agents. **Do not mount this repository or a whole
requirement directory into a solver.**
Use a reviewed export allowlist. Dependencies, hidden tests, hypotheses, reference
code, the future roadmap and this study directory must remain outside solver images.

## Scope and defaults

Python 3.14.4 (operator-approved runtime revision, 2026-11-19), FastAPI, SQLite,
versioned SQL migrations and pytest. Pin exact package
versions in the reference-build stage, before calibration. A backend simulator only:
no frontend, live GPS/maps, real payments, external login, trading, Kubernetes or
load tests. Use tiny fixtures, straight-line geodesic distance and fake providers.
Tests must interact with documented APIs/CLI, not force an internal architecture.

All times are timezone-aware ISO-8601 instants, normalized to UTC; injectable clock,
never sleeps in tests. Monetary amounts are integer USD cents; use decimal
ROUND_HALF_UP for intermediate calculations. Stable ordering uses explicit
tie-breakers, never random scheduling. SQLite must enforce transactional invariants.
Test credentials and provider fixtures are synthetic, never real secrets.

Requirements arrive one at a time. Each session starts fresh but retains its arm's
own repository, documentation and local Git history. Preserve legitimate project
documentation in both arms; prohibit benchmark-generated handoffs and transcript dumps.

## Gates

1. **A/B — review now:** all 50 requests, dependency graph, 200 test designs,
   exposure rules, scope/protocol and failure rules. No application code yet.
2. **C — reference build:** implement the public API and executable tests for every
   design; construct real incremental G0..G50 checkpoints with no future-feature code
   in earlier checkpoints. Validate cumulative contracts and negative mutations.
3. **D — sizing calibration:** separately approve one no-memory run each for R10,
   R18, R24, R35 and R48, starting from their respective reference predecessors.
4. **E — revision/freeze:** target 40–60 meaningful steps, not a guarantee of length
   or resolution. Revalidate downstream checkpoints after edits. Keep natural short
   roadmap requirements; do not import the standalone-task 35-step exclusion here.
5. **F — paired pilot:** freeze first, obtain a separate paid approval, then run
   R11..R15 from G10, two arms x two repetitions = 20 fresh coding sessions.
6. **G — main run:** review pilot integrity/cost, choose and freeze the full-chain
   repetition count, obtain separate approval for each declared paid batch.

The A/B review gate deliberately blocks reference implementation until reviewed;
the current test designs must not be represented as executable or gold-validated.

See `PROTOCOL.md`, `protocol.json`, `ROADMAP.md`, `API_CONVENTIONS.md` and
`REFERENCE_BUILD.md`. `DECISIONS.md` and `REVIEW_PASS_2.md` record the next review pass;
exact authored API/fixture schemas are now present but not implemented. Generation
refuses to overwrite changed packages unless the operator
explicitly uses `--update-reviewed`; never regenerate over validated reference evidence.
Existing task import/run commands do not support this study.
