#!/usr/bin/env python3
"""Write the plan of a series of chains: every version with every model once in each block, in an order drawn from the seed.

The plan names the four runs of each chain beforehand, so that one can see that each was made once and none was left out.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys
from uuid import uuid4

PROJECT = Path(__file__).resolve().parents[1]
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from mcp_adapter.model_policy import validate_live_model
from scripts.run_handover_chain import TESTBED, settings_of

VERSIONS = ("training-data", "training-data-reworded-records")
SERIES = {
    "first": (
        ("mini-swe-agent", "bedrock/converse/global.openai.gpt-6.1-terra", "medium", "us-east-1"),
        ("claude-code", "bedrock/global.anthropic.claude-opus-5-5", "high", "us-east-1"),
        ("mini-swe-agent", "bedrock/converse/qwen.qwen3-coder-next", None, "eu-west-2"),
    ),
    "second": (
        ("mini-swe-agent", "bedrock/converse/global.moonshotai.kimi-k3.1", "medium", "us-east-1"),
        ("mini-swe-agent", "bedrock/converse/global.xai.grok-4.7", "medium", "us-east-1"),
    ),
}


def build(series: str, seed: int, blocks: int, first: int) -> dict:
    drawn, rows = random.Random(seed), []
    for block in range(1, blocks + 1):
        cells = [(version, *model) for version in VERSIONS for model in SERIES[series]]
        drawn.shuffle(cells)
        for version, agent, model, effort, region in cells:
            validate_live_model(model)
            steps, _ = settings_of(TESTBED / "chains" / version)
            rows.append({
                "chain_id": f"C{first + len(rows):03d}", "block": block, "chain": version, "agent": agent, "model": model,
                "effort": effort, "region": region, "run_ids": {step["step"]: "mcp-" + uuid4().hex for step in steps},
            })
    return {"schema_version": "handover-plan-v1", "series": series, "seed": seed, "blocks": blocks, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", choices=tuple(SERIES), default="first")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--blocks", type=int, required=True)
    parser.add_argument("--first", type=int, default=1, help="the number of the first chain")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plan = build(args.series, args.seed, args.blocks, args.first)
    with args.output.open("x") as file:
        file.write(json.dumps(plan, indent=2) + "\n")
    print(f"{len(plan['rows'])} chains, {sum(len(row['run_ids']) for row in plan['rows'])} runs")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
