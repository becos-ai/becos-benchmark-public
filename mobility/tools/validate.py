#!/usr/bin/env python3
"""Specification validation. This does NOT execute API tests or establish gold correctness."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from generate import ROOT, expected_files
from activation import build_activation
from api_contract import build_contract, contract_issues
from evidence import evidence_issues


def validate_catalogue(catalogue):
    errors = []
    if not isinstance(catalogue, list) or len(catalogue) != 50:
        return ["exactly 50 requirements are required"]
    ids = [req.get("id") for req in catalogue]
    if ids != list(range(1, 51)):
        errors.append("IDs must be unique and ordered 1..50")
    for req in catalogue:
        rid = req.get("id")
        for field in ("title", "request", "memory"):
            if not isinstance(req.get(field), str) or not req[field].strip():
                errors.append(f"R{rid}: missing {field}")
        dependencies = req.get("dependencies", [])
        if len(set(dependencies)) != len(dependencies) or any(type(dep) is not int or dep < 1 or dep >= rid for dep in dependencies):
            errors.append(f"R{rid}: prerequisites must be unique, earlier positive IDs")
        if re.search(r"\bR\d{2}\b", req.get("request", "")):
            errors.append(f"R{rid}: prompt contains an artificial requirement-number reference")
        if not isinstance(req.get("interfaces"), list) or not req["interfaces"]:
            errors.append(f"R{rid}: interfaces missing")
        cases = req.get("cases", [])
        if len(cases) != 4:
            errors.append(f"R{rid}: expected four public/hidden case designs")
        names = []
        for case in cases:
            if not isinstance(case, list) or len(case) != 4 or not all(isinstance(v, str) and v.strip() for v in case):
                errors.append(f"R{rid}: each case needs name, given, when, assertion")
            else:
                names.append(case[0])
        if len(names) != len(set(names)):
            errors.append(f"R{rid}: duplicate case names")
    return errors


def check_generated(root, catalogue):
    errors = []
    expected = expected_files(catalogue)
    for name, text in expected.items():
        path = root / name
        if not path.is_file() or path.read_text() != text:
            errors.append(f"generated file missing/stale: {name}")
    found = {p.name for p in (root / "requirements").glob("R*") if p.is_dir()}
    if found != {f"R{n:02}" for n in range(1, 51)}:
        errors.append("requirement directories must be exactly R01..R50")
    return errors


def freeze_issues(root, protocol):
    """Fail closed on missing executable/reference evidence; never accept symbolic G IDs as hashes."""
    issues = []
    if not (root / "api-contract.json").exists():
        issues.append("exact executable API schemas/adapters are not frozen")
    if type(protocol.get("capture_timeout_seconds")) is not int or protocol["capture_timeout_seconds"] <= 0:
        issues.append("capture timeout not fixed")
    if protocol.get("status") != "ready-for-pilot-freeze":
        issues.append("study has not passed the specification/reference/calibration review gates")
    for number in range(1, 51):
        directory = root / "requirements" / f"R{number:02}"
        design_path, reference_path = directory / "test-design.json", directory / "reference.json"
        if not design_path.exists() or not reference_path.exists():
            issues.append(f"R{number:02}: missing contract/reference package")
            continue
        design, reference = json.loads(design_path.read_text()), json.loads(reference_path.read_text())
        # These files are authored plans. Observed execution belongs exclusively
        # under evidence/, so mutable status labels here never prove a pass.
        expected_cases = {f"R{number:02}-T{n:02}" for n in range(1, 5)}
        if {case.get("id") for case in design.get("cases", [])} != expected_cases:
            issues.append(f"R{number:02}: incomplete authored test contract")
        if reference.get("record_type") != "authored-reference-plan-not-observed-evidence":
            issues.append(f"R{number:02}: reference plan/evidence separation missing")
    if not (root / "evidence" / "executable-map.json").exists():
        issues.append("acceptance tests remain design-only: observed executable mapping missing")
    try:
        activation = json.loads((root / "activation.json").read_text())
        mapping_path = root / "evidence" / "executable-map.json"
        if mapping_path.exists():
            mapping = json.loads(mapping_path.read_text())
            missing = {a["id"] for a in activation["assertions"]} - set(mapping)
            if missing:
                issues.append(f"acceptance tests remain design-only for {len(missing)} assertions: partial executable mapping")
        issues += evidence_issues(root, activation)
    except (OSError, ValueError):
        issues.append("activation registry missing/invalid")
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze-check", action="store_true", help="also require executable tests and validated references; expected to block at design stage")
    args = parser.parse_args(argv)
    catalogue = json.loads((ROOT / "catalogue.json").read_text())
    errors = validate_catalogue(catalogue)
    if not errors:
        errors += check_generated(ROOT, catalogue)
        errors += contract_issues(build_contract())
        assertions = build_activation(catalogue)["assertions"]
        if len({a["id"] for a in assertions}) != len(assertions) or any(
            not int(a["case"][1:3]) <= a["active_from"] <= a["active_through"] <= 50 for a in assertions):
            errors.append("invalid/duplicate assertion activation")
    protocol = json.loads((ROOT / "protocol.json").read_text())
    if args.freeze_check:
        errors += freeze_issues(ROOT, protocol)
    if errors:
        print("\n".join(errors))
        return 1
    print("Specification OK: 50 requirements, 200 mapped test designs (100 public / 100 hidden); generated files consistent.")
    print("Full application/reference validation: NOT COMPLETE. This command validates specifications only; consult evidence/ for individual checkpoint results. No paid run authorized.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
