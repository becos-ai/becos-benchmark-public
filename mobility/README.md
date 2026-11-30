# Mobility backend task

The coding task behind §7 and §9.1 of the paper. An agent builds a small mobility backend
(Python, FastAPI, SQLite, versioned SQL migrations) in ten dependent steps, S01–S10. The code carries
over from step to step; after each step, hidden tests run offline and are never shown to the agent.
The score is how many of 21 hidden tests the final code passes.

## What the agent sees

Each step in [`steps/`](steps/) is what one session received:

- `prompt.md`: the request for that step, with its acceptance criteria.
- `api-contract.json`, `adapter-contract.json`, `examples.json`: the exact API, test-adapter contract and
  public examples, placed in the agent's repository under `.pilot-task/`.

Nothing else from this folder reaches the agent: not the hidden tests, the dependency metadata or the
memory hypotheses.

## Hidden tests

[`acceptance/`](acceptance/) holds the hidden tests. [`hidden_test_map.csv`](hidden_test_map.csv) lists
which tests belong to each step: the ten steps cover requirements R01–R05, two steps per requirement,
21 tests in all. Tests for later requirements are included but were not part of these runs.

## Requirement catalogue

The task was designed as a longer, 50-requirement build. [`catalogue.json`](catalogue.json) is the source
for all 50, and [`requirements/`](requirements/) has one package per requirement:

- `request.md`: the user request and acceptance criteria.
- `examples.json`, `test-design.json`: public examples and the test designs.
- `dependencies.json`: which earlier requirements it builds on.
- `memory_hypothesis.md`: what earlier sessions are expected to carry over to this one.
- `reference.json`: reference-build status.

[`PROTOCOL.md`](PROTOCOL.md) and [`protocol.json`](protocol.json) are the draft protocol for that
50-requirement study; the runs reported in the paper used the first five requirements, and §9.1 states
their setup (agent, model, provider, setups compared). [`API_CONVENTIONS.md`](API_CONVENTIONS.md) gives
the conventions every requirement follows: UTC times, integer cents, explicit ordering.

## Tools

[`tools/`](tools/) has the scripts that generate and check the packages (`generate.py`, `validate.py`)
and the scripts that prepared, launched, validated and graded the ten-step runs (`pilot10*.py`,
`pilot10small*.py`). They expect the coding-agent image, the BECOS plugin bundle, a BECOS backend and
some private helper modules, which are not in this repository.

Results of the runs are in [`../results/`](../results/).
