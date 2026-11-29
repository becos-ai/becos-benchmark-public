#!/usr/bin/env python3
"""Allowlisted review export. Cannot export runnable benchmark inputs before freeze."""
import argparse
import json
from pathlib import Path

from generate import ROOT
from validate import freeze_issues
from api_contract import project, project_adapter


def public_files(requirement):
    if requirement not in range(1, 51):
        raise ValueError("requirement must be 1..50")
    directory = ROOT / "requirements" / f"R{requirement:02}"
    files = {name: (directory / name).read_text() for name in ("request.md", "examples.json")}
    for name, projector in (("api-contract.json", project), ("adapter-contract.json", project_adapter)):
        files[name] = json.dumps(projector(json.loads((ROOT / name).read_text()), requirement), indent=2) + "\n"
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requirement", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--for-run", action="store_true")
    args = parser.parse_args()
    if args.for_run:
        protocol = json.loads((ROOT / "protocol.json").read_text())
        if not protocol.get("frozen") or freeze_issues(ROOT, protocol):
            parser.error("Run export blocked: study is not frozen/executable/gold-validated")
        parser.error("Run exporter/runner not implemented; review exports only")
    if args.output.exists():
        parser.error("Output already exists; refusing to overwrite review/user files")
    files = public_files(args.requirement)
    args.output.mkdir(parents=True)
    for name, text in files.items():
        (args.output / name).write_text(text)
    print("Review only: exported request/examples and active API/fixture contracts; no private/future/reference files.")


if __name__ == "__main__":
    main()
