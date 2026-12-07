"""Replay the guarded decision on paired Bedrock outputs; never sends network requests."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lambda"))
from app_inspect.services.violation_detector import guarded_use_v2, guarded_v2_is_decisive


def replay(rows):
    cohort = {}
    labels = {"bedrock-baseline", "bedrock-v2"}
    for row in rows:
        label = row["provider"]["label"]
        if label not in labels:
            continue
        if row["response"]["output"].get("error"):
            raise ValueError("Replaying requires successful decisions.")
        pair = cohort.setdefault(row["vars"]["id"], {})
        if label in pair:
            raise ValueError("Expected exactly one recorded response per method and ID.")
        pair[label] = row
    if not cohort:
        raise ValueError("No paired input rows found.")

    for pair in cohort.values():
        if set(pair) != labels:
            raise ValueError("Unpaired response.")
        left, right = (pair[k] for k in ("bedrock-baseline", "bedrock-v2"))
        if left["vars"] != right["vars"]:
            raise ValueError("Pair metadata does not match.")
        base, v2 = (v["response"]["output"] for v in (left, right))
        signals = v2.get("signals")
        if not signals or ("stance" not in signals and not signals.get("invite_links")):
            raise ValueError("Missing v2 decision evidence.")
        use_v2 = guarded_use_v2(base, v2, signals)
        skipped = guarded_v2_is_decisive(v2, signals)
        picked = {
            "error": None,
            "is_violation": (v2 if use_v2 else base)["is_violation"],
            "article_id": (v2 if use_v2 else base)["article_id"],
            "method": "BedrockGuardedReplay",
            "latency_sec": None,
            "cost_usd": v2["cost_usd"] + (0.0 if skipped else base["cost_usd"]),
        }
        yield {"vars": left["vars"], "provider": {"label": "bedrock-guarded-replay"},
               "response": {"output": picked}}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("paired_results", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    rows = json.loads(args.paired_results.read_text())["results"]["results"]
    args.output.write_text(json.dumps({"results": {"results": list(replay(rows))}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
