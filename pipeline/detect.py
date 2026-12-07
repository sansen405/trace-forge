"""Step 3: label every FAILED trace with simple, rule-based failure detectors

Two kinds of labels per trace:
    behavior: how the agent acted (false confidence, ran out of steps, looping, ...)
    patch:    what its final code change did (files touched, scratch files, test edits)

Run from the repo root:
    python -m pipeline.detect
Writes data/failures.jsonl (one labeled failed trace per line) and prints counts
"""
import json
import re
import statistics
from collections import Counter
from pathlib import Path

IN_PATH = Path("data/traces.jsonl")
OUT_PATH = Path("data/failures.jsonl")

#Commands that run a test suite
TEST_CMD = re.compile(r"\b(pytest|py\.test|unittest|tox|nox|make test|runtests)\b")

#Files that count as tests
TEST_FILE = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$")

#New files with names like these are usually throwaway scripts
SCRATCH_NAME = re.compile(r"(reproduc|debug|verif|scratch|temp|tmp|demo|comprehensive|final_|check_|example)", re.I)

#Ways an agent edits an existing file
EDIT_COMMANDS = {"str_replace", "insert"}


#----- patch analysis -----

def parse_patch(patch):
    """Split a unified diff into files: path, status (modified/added/deleted), lines added/removed"""
    files = []
    current = None
    old_path = None
    for line in (patch or "").splitlines():
        if line.startswith("diff --git "):
            current = None
            old_path = None
        elif line.startswith("--- "):
            old_path = line[4:].strip()
        elif line.startswith("+++ ") and old_path is not None:
            new_path = line[4:].strip()
            if old_path == "/dev/null":
                status, path = "added", new_path[2:]       #strip the leading "b/"
            elif new_path == "/dev/null":
                status, path = "deleted", old_path[2:]     #strip the leading "a/"
            else:
                status, path = "modified", new_path[2:]
            current = {"path": path, "status": status, "added": 0, "removed": 0}
            files.append(current)
            old_path = None
        elif current is not None:
            if line.startswith("+") and not line.startswith("+++"):
                current["added"] += 1
            elif line.startswith("-") and not line.startswith("---"):
                current["removed"] += 1
    return files


def is_test_file(path):
    return bool(TEST_FILE.search(path))


def is_scratch_file(f):
    """A NEW file that looks throwaway: sits in the repo root, or has a debug-style name"""
    if f["status"] != "added":
        return False
    name = f["path"].rsplit("/", 1)[-1]
    at_root = "/" not in f["path"]
    return at_root or bool(SCRATCH_NAME.search(name))


def patch_labels(patch):
    files = parse_patch(patch)
    real = [f for f in files if not is_scratch_file(f)]
    return {
        "files_modified": sum(f["status"] == "modified" for f in files),
        "files_added": sum(f["status"] == "added" for f in files),
        "files_deleted": sum(f["status"] == "deleted" for f in files),
        "lines_added": sum(f["added"] for f in real),       #real code only, scratch files excluded
        "lines_removed": sum(f["removed"] for f in real),
        "scratch_files": [f["path"] for f in files if is_scratch_file(f)],
        "modified_existing_tests": [f["path"] for f in files
                                    if f["status"] in ("modified", "deleted") and is_test_file(f["path"])],
        "source_files_changed": [f["path"] for f in real if not is_test_file(f["path"])],
    }


#----- behavior analysis -----

def longest_repeat(actions):
    """Longest run of the SAME command in a row, and the step where it starts"""
    best, best_start = 1 if actions else 0, None
    run, start = 1, 0
    for i in range(1, len(actions)):
        if actions[i][1] and actions[i][1] == actions[i - 1][1]:
            run += 1
        else:
            run, start = 1, i
        if run > best:
            best, best_start = run, actions[start][0]
    return best, best_start


def behavior_labels(trace):
    steps = trace["steps"]
    status = trace["exit_status"] or ""

    #Bash commands with whitespace squashed, so "pytest  -q" and "pytest -q" count as the same
    bash = [(s["i"], " ".join((s["action"] or "").split()))
            for s in steps if s["tool"] == "execute_bash"]

    #Every real action in order, compared by its FULL arguments (file, line range, exact text),
    #so viewing different parts of a file or making different edits doesn't count as repeating
    actions = [(s["i"], f'{s["tool"]}: {json.dumps(s["args"], sort_keys=True)}')
               for s in steps if s["tool"] not in (None, "think", "task_tracker")]

    first_test = next((i for i, cmd in bash if TEST_CMD.search(cmd)), None)
    first_edit = next((s["i"] for s in steps
                       if s["tool"] == "str_replace_editor" and s["args"].get("command") in EDIT_COMMANDS),
                      None)
    repeat_len, repeat_start = longest_repeat(actions)

    infra = status.startswith("Timeout") or status == "unknown"
    return {
        "infra_error": infra,
        "false_confidence": status == "submit",
        "hit_step_limit": "maximum iteration" in status,
        "stuck_in_loop": "StuckInLoop" in status or repeat_len >= 3,
        "longest_repeat": repeat_len,
        "repeat_starts_at": repeat_start if repeat_len >= 3 else None,
        "first_test_step": first_test,
        "first_edit_step": first_edit,
        "edited_before_testing": first_edit is not None and (first_test is None or first_test > first_edit),
        "never_ran_tests": first_test is None,
        "test_runs": sum(bool(TEST_CMD.search(cmd)) for _, cmd in bash),
    }


def ending(behavior):
    """One headline label per trace, for simple counting"""
    if behavior["infra_error"]:
        return "infra_error"
    if behavior["hit_step_limit"] or not behavior["false_confidence"]:
        return "ran_out_of_steps_or_stuck"
    return "false_confidence"


#----- main -----

def main():
    traces = [json.loads(line) for line in IN_PATH.open()]
    failed = [t for t in traces if not t["resolved"]]

    rows = []
    for t in failed:
        behavior = behavior_labels(t)
        rows.append({
            "trace_id": t["trace_id"],
            "instance_id": t["instance_id"],
            "repo": t["repo"],
            "num_steps": t["num_steps"],
            "exit_status": t["exit_status"],
            "ending": ending(behavior),
            "behavior": behavior,
            "patch": patch_labels(t["final_patch"]),
        })

    with OUT_PATH.open("w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")

    #----- summary -----
    n = len(rows)
    real = [r for r in rows if r["ending"] != "infra_error"]  #infrastructure errors are noise, not agent behavior
    m = len(real)
    pct = lambda k, d: f"{k:5d}  ({100 * k / d:4.1f}%)" if d else "    0"
    b = lambda key: sum(bool(r["behavior"][key]) for r in real)
    p = lambda key: sum(bool(r["patch"][key]) for r in real)

    print(f"=== Failure labels for {n} failed traces ===\n")
    print("Ending (one per trace):")
    for label, count in Counter(r["ending"] for r in rows).most_common():
        print(f"  {label:28s}{pct(count, n)}")

    print(f"\nBehavior (a trace can have several; {m} traces, infra errors excluded):")
    for key, text in [
        ("false_confidence", "submitted a wrong fix"),
        ("hit_step_limit", "hit the step limit"),
        ("stuck_in_loop", "same command 3+ times in a row"),
        ("edited_before_testing", "edited code before running any tests"),
        ("never_ran_tests", "never ran a test command"),
    ]:
        print(f"  {text:38s}{pct(b(key), m)}")

    print("\nPatch (what the final code change did):")
    for key, text in [
        ("scratch_files", "left scratch files behind"),
        ("modified_existing_tests", "modified/deleted existing tests"),
        ("source_files_changed", "changed at least one source file"),
    ]:
        print(f"  {text:38s}{pct(p(key), m)}")

    sizes = [r["patch"]["lines_added"] + r["patch"]["lines_removed"] for r in real]
    files = [len(r["patch"]["source_files_changed"]) for r in real]
    if real:
        print(f"\n  lines changed (real code): median {statistics.median(sizes):.0f}, max {max(sizes)}")
        print(f"  source files changed:      median {statistics.median(files):.0f}, max {max(files)}")
    print(f"\nsaved to {OUT_PATH}")


if __name__ == "__main__":
    main()
