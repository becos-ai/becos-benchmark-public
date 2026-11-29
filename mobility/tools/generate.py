#!/usr/bin/env python3
"""Generate review packages, not application code or executable acceptance tests."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from activation import build_activation
from api_contract import build_contract

ROOT = Path(__file__).resolve().parents[1]


def json_text(value):
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def expected_files(catalogue):
    files = {}
    activation = build_activation(catalogue)
    files["activation.json"] = json_text(activation)
    files["api-contract.json"] = json_text(build_contract())
    roadmap = ["# Private roadmap — do not expose to solvers", "",
               "50 sequential requirements. Dependencies are scheduling metadata, not prompt hints.", "",
               "| ID | Requirement | Private prerequisites | Reference |", "|---|---|---|---|"]
    for req in catalogue:
        number = req["id"]
        rid = f"R{number:02}"
        prefix = f"requirements/{rid}"
        cases = []
        request = [f"# {req['title']}", "", req["request"], "", "## Public interfaces", ""]
        request.extend(f"- `{interface}`" for interface in req["interfaces"])
        request += ["", "## Acceptance criteria", ""]
        for index, (name, given, when, then) in enumerate(req["cases"], 1):
            criterion = f"{rid}-AC{index:02}"
            request.append(f"{index}. **{name.replace('-', ' ').capitalize()}:** Given: {given}. When: {when}. Expected: {then}")
            cases.append({"id": f"{rid}-T{index:02}", "name": name,
                          "visibility": "public" if index <= 2 else "hidden",
                          "covers": [criterion], "given": given, "when": when,
                          "assertions": [then], "execution_status": "design-only",
                          "assertion_contracts": [a for a in activation["assertions"] if a["case"] == f"{rid}-T{index:02}"],
                          "executable_test_ids": []})
        request += ["", "## Development conditions", "",
                    "Use the existing repository and its active documented conventions. Do not call live",
                    "external services or use large fixtures. Preserve still-applicable earlier behaviour.",
                    "You may add tests and project documentation. Do not alter provided acceptance tests.",
                    "Work in this session only; do not delegate to another AI agent.", ""]
        files[f"{prefix}/request.md"] = "\n".join(request)
        files[f"{prefix}/examples.json"] = json_text({"status": "public-test-design",
            "examples": [{key: case[key] for key in ("name", "given", "when", "assertions")}
                         for case in cases if case["visibility"] == "public"]})
        files[f"{prefix}/test-design.json"] = json_text({"requirement": rid,
            "status": "design-only", "architecture_neutral": True,
            "interfaces": req["interfaces"], "cases": cases,
            "activation": {"first_checkpoint": f"G{number:02}",
                           "registry": "activation.json", "contract_adaptations": "Apply named adaptations, never blanket-disable a case/suite."}})
        files[f"{prefix}/dependencies.json"] = json_text({"requirement": rid, "visibility": "private",
            "prerequisites": [f"R{dep:02}" for dep in req["dependencies"]],
            "reason": "These capabilities must exist for the request/test fixtures; do not supply requirement-number pointers to solvers."})
        files[f"{prefix}/memory_hypothesis.md"] = (
            f"# {rid}: private diagnostic hypothesis\n\n{req['memory']}\n\n"
            "This is a hypothesis, not ground truth about what the solver learned. After a run:\n"
            "1. Locate relevant evidence in that arm's actual earlier sessions.\n"
            "2. Determine whether it was recalled and used correctly.\n"
            "3. Distinguish information inspectable in code/docs from session-only reasoning.\n"
            "4. Report absent/stale/irrelevant recall and pure overhead too.\n"
            "Never seed this note into memory, expose it to a solver, or select results by agreement.\n")
        files[f"{prefix}/reference.json"] = json_text({"requirement": rid, "visibility": "private",
            "record_type": "authored-reference-plan-not-observed-evidence",
            "observed_evidence": f"evidence/{rid}.json",
            "status": "not-implemented", "predecessor_checkpoint": f"G{number-1:02}",
            "solution_checkpoint": f"G{number:02}", "predecessor_commit": None, "solution_commit": None,
            "test_design_ids": [c["id"] for c in cases], "gold_validation": None,
            "predecessor_validation": None, "regression_validation": None, "mutation_validation": None})
        roadmap.append(f"| {rid} | {req['title']} | {', '.join(f'R{d:02}' for d in req['dependencies']) or 'none'} | G{number-1:02} → G{number:02} |")
    files["ROADMAP.md"] = "\n".join(roadmap) + "\n"
    return files


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify generated packages without writing")
    parser.add_argument("--update-reviewed", action="store_true", help="explicitly replace changed generated packages after reviewing their diff; never use on validated reference evidence")
    args = parser.parse_args(argv)
    catalogue = json.loads((ROOT / "catalogue.json").read_text())
    files = expected_files(catalogue)
    changed = [name for name, text in files.items()
               if (ROOT / name).exists() and (ROOT / name).read_text() != text]
    if changed and not args.check and not args.update_reviewed:
        print("Refusing to overwrite changed review/reference files: " + ", ".join(changed))
        print("Review changes first; --update-reviewed explicitly permits replacement.")
        return 1
    different = []
    for name, text in files.items():
        path = ROOT / name
        if args.check:
            if not path.exists() or path.read_text() != text:
                different.append(name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    if different:
        print("Generated files differ: " + ", ".join(different))
        return 1
    print(f"{'Verified' if args.check else 'Generated'} {len(files)} files for {len(catalogue)} requirements; test designs only.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
