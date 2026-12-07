"""Step 2: convert one raw OpenHands trace into TraceForge's simple format.

Raw trace  = a long list of messages (system, user, assistant + tool_calls, tool results).
Our format = a list of steps: {thought, tool, args, action, observation}.

Test it on the sample you saved:
    python -m pipeline.normalize data/sample_trace.json
"""
import json
import sys
from pathlib import Path

SOURCE = "nebius/SWE-rebench-openhands-trajectories"
MODEL = "Qwen3-Coder-480B-A35B-Instruct"
SCAFFOLD = "OpenHands-0.54.0"
MAX_OBS_CHARS = 4000  #same limit our own agent uses


def text_of(content):
    """Message content is usually a string, but can be a list of parts. Return plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


def parse_args(arguments):
    """Tool-call arguments are a JSON string (or already a dict). Always return a dict."""
    if isinstance(arguments, dict):
        return arguments
    try:
        parsed = json.loads(arguments or "{}")
        return parsed if isinstance(parsed, dict) else {"_value": parsed}
    except (json.JSONDecodeError, TypeError):
        return {"_raw": str(arguments)}


def summarize_action(tool, args):
    """A short, human-readable version of what the agent did."""
    if tool == "execute_bash":
        return args.get("command", "")
    if tool == "str_replace_editor":
        return f"{args.get('command', '?')} {args.get('path', '')}".strip()
    if tool in ("think", "finish"):
        return tool
    if tool == "task_tracker":
        return f"task_tracker {args.get('command', '')}".strip()
    return f"{tool} {json.dumps(args)[:200]}"


def trim(text):
    """Keep the END of long outputs (errors usually appear last)."""
    if len(text) <= MAX_OBS_CHARS:
        return text
    return "[...truncated...]\n" + text[-MAX_OBS_CHARS:]


def normalize_row(row):
    messages = row["trajectory"]

    #Tool results point back to the request that caused them, via tool_call_id
    results = {
        m.get("tool_call_id"): text_of(m.get("content"))
        for m in messages
        if m.get("role") == "tool"
    }

    #The first user message holds the task (the GitHub issue)
    task_text = next((text_of(m.get("content")) for m in messages if m.get("role") == "user"), "")

    steps = []
    for m in messages:
        if m.get("role") != "assistant":
            continue
        thought = text_of(m.get("content")).strip()
        calls = m.get("tool_calls") or []

        if not calls:  #the model just talked, no action
            steps.append({"i": len(steps), "thought": thought, "tool": None, "args": {},
                          "action": None, "observation": None})
            continue

        for call in calls:
            fn = call.get("function", {}) or {}
            tool = fn.get("name")
            args = parse_args(fn.get("arguments"))
            steps.append({
                "i": len(steps),
                "thought": thought,
                "tool": tool,
                "args": args,
                "action": summarize_action(tool, args),
                "observation": trim(results.get(call.get("id"), "")),
            })

    return {
        "trace_id": row["trajectory_id"],
        "instance_id": row["instance_id"],
        "repo": row["repo"],
        "source": SOURCE,
        "model": MODEL,
        "scaffold": SCAFFOLD,
        "resolved": bool(row["resolved"]),
        "exit_status": row["exit_status"],
        "num_steps": len(steps),
        "task_text": task_text,
        "steps": steps,
        "final_patch": row.get("model_patch") or "",
    }


if __name__ == "__main__":
    #Quick test: normalize one saved raw trace and print a summary
    path = sys.argv[1] if len(sys.argv) > 1 else "data/sample_trace.json"
    trace = normalize_row(json.loads(Path(path).read_text()))
    print(f"{trace['instance_id']} | resolved={trace['resolved']} | steps={trace['num_steps']}")
    for s in trace["steps"][:10]:
        print(f"  [{s['i']}] {s['tool']}: {str(s['action'])[:90]}")
    print("  ...")
    for s in trace["steps"][-3:]:
        print(f"  [{s['i']}] {s['tool']}: {str(s['action'])[:90]}")