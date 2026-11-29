"""A tiny coding agent: a language model in a loop with one tool, run_shell.

Run from the repo root:
    python -m agent.agent practice_tasks/add_bug
    python -m agent.agent practice_tasks/add_bug --model openai/<model-name> --max-steps 20
"""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import litellm
from dotenv import load_dotenv
from pipeline import docker_utils

SYSTEM_PROMPT = """You are a careful software engineer working inside a Linux container.
The code is in /repo. You can run shell commands with the run_shell tool.
Work step by step: look around, reproduce the problem, make a fix, then run the tests.
Edit files with shell commands (for example sed, or python -c, or cat with a heredoc).
When you are confident the task is done, reply with a short summary and do not call a tool."""

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a bash command in /repo and return its exit code and output.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The bash command to run."}
                },
                "required": ["command"],
            },
        },
    }
]

def response_cost(response):
    """Dollar cost of one model call, if litellm knows the model's prices."""
    try:
        return litellm.completion_cost(completion_response=response) or 0.0
    except Exception:
        return 0.0

def run_agent(task_dir, model, max_steps=30):
    task_dir = Path(task_dir)
    instruction = (task_dir / "instruction.md").read_text()
    tag = f"traceforge-{task_dir.name}".lower()

    #1) Build task's environment and start fresh container from it
    print(f"Building image {tag} ...")
    docker_utils.build_image(task_dir / "environment", tag)
    container = docker_utils.start_container(tag)

    #2) The conversation so far: system prompt + instructions + the task
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": instruction},
    ]
    trace = {
        "task": task_dir.name,
        "model": model,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "steps": [],
    }
    usage = {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    finished = False

    try:
        #3) The agent loop.
        for step in range(max_steps):
            response = litellm.completion(
                model=model, messages=messages, tools=TOOLS, max_tokens=2000
            )
            reply = response.choices[0].message
            messages.append(reply)  #remember what the model said

            if response.usage:
                usage["input_tokens"] += response.usage.prompt_tokens or 0
                usage["output_tokens"] += response.usage.completion_tokens or 0
            usage["cost_usd"] += response_cost(response)

            #No tool call means the model thinks it's done
            if not reply.tool_calls:
                trace["steps"].append(
                    {"i": step, "thought": reply.content, "action": None, "observation": None}
                )
                print(f"[{step}] DONE: {reply.content}")
                finished = True
                break

            #Run every command the model asked for and send back the output.
            for call in reply.tool_calls:
                try:
                    command = json.loads(call.function.arguments)["command"]
                    exit_code, output = docker_utils.run(container, command)
                except (json.JSONDecodeError, KeyError, TypeError):
                    command, exit_code = None, None
                    output = "Error: arguments must be JSON with a 'command' field."

                observation = f"exit_code={exit_code}\n{output}"
                messages.append(
                    {"role": "tool", "tool_call_id": call.id, "content": observation}
                )
                trace["steps"].append(
                    {
                        "i": step,
                        "thought": reply.content,
                        "action": command,
                        "exit_code": exit_code,
                        "observation": output,
                    }
                )
                print(f"[{step}] $ {command}  (exit {exit_code})")   

        #4) Grade: copy in the hidden grader only now, then run it
        docker_utils.copy_in(container, task_dir / "tests", "/grader")
        grade_code, grade_output = docker_utils.run(
            container, "bash /grader/test.sh", timeout=300
        )
        passed = grade_code == 0
    finally:
        docker_utils.remove(container)  

    #5) Save the trace
    trace.update(
        {
            "finished": finished,
            "passed": passed,
            "num_steps": len(trace["steps"]),
            "grader_output": grade_output,
            **usage,
        }
    )
    out_dir = Path("runs")
    out_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = out_dir / f"{task_dir.name}_{stamp}.json"
    out_path.write_text(json.dumps(trace, indent=2))

    print(f"\nResult: {'PASS' if passed else 'FAIL'} | steps={trace['num_steps']} "
          f"| cost=${usage['cost_usd']:.4f} | trace saved to {out_path}")
    return trace

def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run the tiny agent on one task.")
    parser.add_argument("task_dir", help="Folder with instruction.md, environment/, tests/")
    parser.add_argument("--model", default=os.getenv("TRACEFORGE_MODEL", "anthropic/claude-haiku-5-5"))
    parser.add_argument("--max-steps", type=int, default=30)
    args = parser.parse_args()
    run_agent(args.task_dir, args.model, args.max_steps)


if __name__ == "__main__":
    main()            