"""Run seven optional engineering fixtures with the frozen compact-v6 local model."""

import argparse
from pathlib import Path

from containshield.execution_lease import keep_system_awake
from containshield.qwen_operational import run_gate, write_gate_report
from containshield.qwen_pilot import DIGEST


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wire-version", choices=("compact-v6",), default="compact-v6")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("the operational output directory must be new")
    host_receipt = args.output.with_name(args.output.name + "-host-runtime.jsonl")
    with keep_system_awake(host_receipt) as lease:

        def progress(message: str) -> None:
            if lease.checkpoint("gate-progress"):
                print(
                    "Host suspension detected; latency and gate criteria remain unchanged.",
                    flush=True,
                )
            print(message, flush=True)

        lease.checkpoint("before-gate")
        evidence = run_gate(
            args.output,
            repository_root=Path(__file__).resolve().parents[1],
            model="qwen3:4b",
            expected_digest=DIGEST,
            version="qwen-operational-v6",
            progress=progress,
        )
        lease.checkpoint("after-gate")
    write_gate_report(evidence, args.output / "report.md")
    print(f"GATE={'PASS' if evidence.passed else 'FAIL'}; reasons={evidence.reasons}")
    print("Engineering evidence only. No pilot or final primary experiment was started.")
    return 0 if evidence.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
