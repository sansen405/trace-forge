"""Step 2: download a sample of real agent traces and save them in our format.

Run from the repo root:
    python -m pipeline.collect                       #default: 1200 failed + 300 resolved
    python -m pipeline.collect --failed 100 --resolved 25    #quick small test first
"""
import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from datasets import load_dataset
from dotenv import load_dotenv

from pipeline.normalize import SOURCE, normalize_row


def has_real_edit(patch):
    """True if the patch changes at least one file that already existed in the repo

    Recovery tasks start from this patch, so a patch that is empty or only ADDS new
    files (like scratch test scripts) gives the next agent nothing real to recover from
    """
    return "\n--- a/" in "\n" + (patch or "")


def main():
    load_dotenv()  #loads HF_TOKEN from .env for faster downloads
    parser = argparse.ArgumentParser(description="Collect and normalize agent traces.")
    parser.add_argument("--failed", type=int, default=1200, help="how many failed traces to keep")
    parser.add_argument("--resolved", type=int, default=300, help="how many successful traces to keep")
    parser.add_argument("--max-per-task", type=int, default=2, help="max traces per bug, for variety")
    parser.add_argument("--max-scan", type=int, default=30000, help="stop after reading this many rows")
    parser.add_argument("--out", default="data/traces.jsonl")
    args = parser.parse_args()

    ds = load_dataset(SOURCE, split="train", streaming=True)

    wanted = {False: args.failed, True: args.resolved}
    kept = Counter()       #how many failed / resolved we've kept
    per_task = Counter()   #how many traces we've kept for each bug
    scanned = 0
    no_edit = 0            #failed traces skipped because their patch edited no existing file

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w") as f:
        for row in ds:
            if scanned >= args.max_scan:
                break                                      #safety limit so it can't run forever
            scanned += 1
            if scanned % 1000 == 0:
                print(f"scanned {scanned} rows | kept {kept[False]} failed, {kept[True]} resolved")

            resolved = bool(row["resolved"])
            if kept[resolved] >= wanted[resolved]:
                continue                                   #already have enough of this kind
            if not resolved and not has_real_edit(row["model_patch"]):
                no_edit += 1
                continue                                   #failed but edited nothing real: useless for recovery
            if per_task[row["instance_id"]] >= args.max_per_task:
                continue                                   #enough traces for this bug

            try:
                trace = normalize_row(row)
            except Exception as e:                         #one weird row shouldn't kill the run
                print(f"skipping {row.get('trajectory_id')}: {e}")
                continue

            f.write(json.dumps(trace) + "\n")              #one trace per line (JSONL)
            kept[resolved] += 1
            per_task[row["instance_id"]] += 1

            if all(kept[k] >= wanted[k] for k in wanted):
                break                                      #we have everything we wanted

    #Basic stats for your notes / README
    traces = [json.loads(line) for line in out_path.open()]
    steps = [t["num_steps"] for t in traces]
    print("\n=== Collection summary ===")
    print(f"rows scanned:      {scanned}")
    print(f"traces saved:      {len(traces)}  ({kept[False]} failed, {kept[True]} resolved)")
    print(f"skipped (no edit): {no_edit} failed traces whose patch changed no existing file")
    print(f"distinct bugs:     {len(per_task)}")
    print(f"distinct repos:    {len({t['repo'] for t in traces})}")
    if steps:
        print(f"steps per trace:   median {statistics.median(steps):.0f}, min {min(steps)}, max {max(steps)}")
    print(f"exit statuses:     {Counter(t['exit_status'] for t in traces).most_common(5)}")
    print(f"saved to:          {out_path}")


if __name__ == "__main__":
    main()