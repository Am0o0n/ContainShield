"""Run software checks and create a machine-generated primary contract snapshot."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from containshield.contract_registry import validate_primary_configuration
from containshield.contract_snapshot import (
    DEFAULT_MATRIX_PATH,
    ContractCheckResult,
    create_contract_snapshot,
    sha,
)


def _run_checks(root: Path) -> tuple[ContractCheckResult, ...]:
    commands = (
        (sys.executable, "-m", "pytest", "-q"),
        (sys.executable, "-m", "ruff", "check", "."),
        (sys.executable, "-m", "mypy", "src", "scripts"),
        ("git", "diff", "--check"),
    )
    results: list[ContractCheckResult] = []
    for arguments in commands:
        completed = subprocess.run(
            arguments,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        output = completed.stdout + completed.stderr
        summary = "\n".join(line for line in output.splitlines()[-5:]) or "(no output)"
        command = subprocess.list2cmdline(list(arguments))
        result = ContractCheckResult(
            command=command,
            exit_code=completed.returncode,
            output_sha256=sha(output.encode("utf-8")),
            summary=summary,
        )
        results.append(result)
        print(f"{command}: exit {completed.returncode}")
        if completed.returncode != 0:
            print(output)
    return tuple(results)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(DEFAULT_MATRIX_PATH))
    parser.add_argument(
        "--output", type=Path, default=Path("contract-snapshots/primary-matrix-v2.json")
    )
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    matrix_path = (root / args.config).resolve()
    output_path = (root / args.output).resolve()
    try:
        validate_primary_configuration(root, matrix_path)
        results = _run_checks(root)
        if any(result.exit_code != 0 for result in results):
            return 1
        snapshot = create_contract_snapshot(
            root,
            output_path,
            matrix_path=matrix_path,
            test_results=results,
        )
    except (FileExistsError, OSError, ValueError) as error:
        parser.error(str(error))
    print(snapshot.model_dump_json(indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())