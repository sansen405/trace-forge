"""Step 2: look at ONE raw trace before writing any conversion code."""
import json
from pathlib import Path
from datasets import load_dataset

def text_of(content):
    """Message content is usually a string, but can be a list of parts. Return plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content)


#streaming=True reads rows one at a time instead of downloading all ~2 GB first.
ds = load_dataset("nebius/SWE-rebench-openhands-trajectories", split="train", streaming=True)
row = next(iter(ds))  #just the first row

print("COLUMNS:", list(row.keys()))
for key in ["trajectory_id", "instance_id", "repo", "exit_status", "resolved"]:
    print(f"{key}: {row[key]}")

tool_names = [t.get("function", {}).get("name") if isinstance(t, dict) else str(t) for t in row["tools"]]
print("TOOLS THE AGENT HAD:", tool_names)
print("NUMBER OF MESSAGES:", len(row["trajectory"]))
print("FINAL PATCH (first 300 chars):\n", (row["model_patch"] or "")[:300])

#Show the first 8 messages, trimmed so the screen doesn't flood
for i, msg in enumerate(row["trajectory"][:8]):
    print(f"\n----- message {i}  role={msg['role']} -----")
    print(text_of(msg.get("content"))[:400])
    for call in msg.get("tool_calls") or []:
        fn = call.get("function", {})
        print(f">>> TOOL CALL: {fn.get('name')}  args={str(fn.get('arguments'))[:300]}")

#Save the whole row so you can open it in VS Code and explore it.
Path("data").mkdir(exist_ok=True)
Path("data/sample_trace.json").write_text(json.dumps(row, indent=2, default=str))
print("\nSaved full row to data/sample_trace.json")