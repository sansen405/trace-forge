# TraceForge

**TraceForge: turning failed AI agent traces into verified RL environments.**

AI coding agents often fail at real bug fixes. TraceForge finds those failures in public recordings of agent attempts, rebuilds each failed bug as a sealed task with an automatic grader, checks that every task is fair and cannot be cheated, and then measures how well different models do on them. The goal is a small, verified set of training tasks (about 85–150) built from the places where agents actually go wrong.

**Status:** Work in progress: Steps 0–2 done, Step 3 next.

## Why this matters

- AI labs improve coding agents with reinforcement learning (RL): the model tries a task, gets a score, and is updated to do better next time.
- RL needs many tasks with graders that score attempts automatically and reliably. A person cannot check every attempt by hand.
- Tasks built from real failures target real weaknesses. A task the model already solves teaches it little.
- A bad grader is worse than none. If a model can pass by editing the tests or finding a leaked answer, RL teaches it to cheat instead of fixing the bug.

## How it works

```mermaid
flowchart LR
    A[Collect traces] --> B[Find failures]
    B --> C[Build tasks]
    C --> D[Validate tasks]
    D --> E[Test models]
    E --> F[Analyze]
```

### Pipeline steps

| Step | What it does | Output | Status |
|---|---|---|---|
| 0. Setup | Python environment, Docker, API keys, smoke tests | Working dev setup | Done |
| 1. Tiny agent | Build a minimal coding agent and a practice task | `agent/agent.py`, `practice_tasks/add_bug` | Done |
| 2. Collect traces | Download public agent traces and convert them to one format | `data/traces.jsonl` | In progress (125-trace test run done; full ~1,500 run next) |
| 3. Find failures | Label how and where each agent failed (rules + an LLM judge, checked against hand labels) | Failure labels | Next |
| 4. Build tasks | One task folder per failed bug, fresh and recovery versions, from pre-built images | `tasks/` | Planned (design done) |
| 5. Validate | Reference fix passes, doing nothing fails, results are stable, cannot be cheated, right difficulty | Validation report | Planned |
| 6. Test models | 3–5 models × all tasks × several tries | Results table, pass@k | Planned |
| 7. Analyze | Findings, charts, write-up | Final version of this README | Planned |
| Stretch | Fine-tune an open model on successful traces and measure the change on held-out tasks | Training result | Optional |

## Key terms

| Term | Plain meaning |
|---|---|
| Agent | An AI model running in a loop: it picks an action, code runs it, it sees the result, and it repeats |
| Model | The "brain". It only reads and writes text and never touches a computer directly |
| Harness | The code around the model: the loop, the tools, and the record-keeping |
| Tool | An action the harness offers the model. The model asks for it in its reply; the harness carries it out |
| Container | A sealed, throwaway Linux computer made from an image (a frozen starting state). Every attempt gets a fresh one |
| Trace | The full recording of one agent attempt: every thought, action and output |
| Task / RL environment | A container + instructions + an automatic grader |
| Grader | A script that decides pass or fail by running tests. It is not AI |
| Reference solution | A known correct fix, used to prove the task can be solved |
| Reward hacking | Passing the grader without really solving the problem, such as by editing the tests |
| pass@k | The chance a model solves a task at least once in k tries |

## How one agent run works

Command: `python -m agent.agent <task folder>`

| Step | Who | What happens |
|---|---|---|
| 1 | `agent.py` | Reads `instruction.md` from the task folder |
| 2 | `docker_utils` | Builds the image from `environment/` and starts a fresh container |
| 3 | Model (Claude Haiku by default, via litellm) | Gets the full conversation so far plus one tool, `run_shell`. Replies with reasoning plus a command, or no command when done |
| 4 | `agent.py` | Runs the command inside the container (`timeout 120 bash -lc "<cmd>"`), keeping the last 4,000 characters of output |
| 5 | `agent.py` | Adds the output to the conversation and the trace, then goes back to step 3 (max 30 steps) |
| 6 | `docker_utils` | After the agent stops, copies the hidden `tests/` folder into the container as `/grader` |
| 7 | `test.sh` | Restores the original test files (undoing any tampering) and runs the tests. Exit code 0 = PASS |
| 8 | `docker_utils` | Deletes the container |
| 9 | `agent.py` | Saves the trace to `runs/<task>_<timestamp>.json` with PASS/FAIL, steps, tokens and cost |

The model never touches the container; it only sends text, and the harness runs the commands. The hidden tests are copied in only after the agent finishes, so the agent cannot read or edit them. Every run starts from a fresh container, so one attempt cannot affect the next.

## The data

| Dataset | What it is | Size | Used for |
|---|---|---|---|
| [`nebius/SWE-rebench-openhands-trajectories`](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories) | Recordings of the OpenHands v0.54.0 agent running Qwen3-Coder-480B on real GitHub issues | 67,074 traces, 1,823 Python repos | Finding where and how agents fail |
| [`nebius/SWE-rebench`](https://huggingface.co/datasets/nebius/SWE-rebench) | The bugs: repo, buggy commit, issue text, real fix, real tests, pre-built Docker image | ~21k tasks (test split) + 6.5k (filtered) | Rebuilding each bug as a task |

The two datasets link by `instance_id` (for example `PlasmaFAIR__sdf-xarray-24`). The agent in the traces had 5 tools: `execute_bash`, `str_replace_editor`, `think`, `task_tracker` and `finish`.

### Normalized trace format

Each trace is converted to one JSON object per line in `data/traces.jsonl`.

| Field | Meaning |
|---|---|
| `trace_id`, `instance_id`, `repo` | Which attempt, which bug, which project |
| `source`, `model`, `scaffold` | Where the trace came from, which model, which harness |
| `resolved` | `true` / `false`: did the real tests pass |
| `exit_status` | `submit` (the agent said it was done) or a step-limit error |
| `num_steps` | Number of actions |
| `task_text` | The issue the agent was given |
| `steps[]` | Each step: `i`, `thought`, `tool`, `args`, `action` (short summary), `observation` (last 4,000 characters of output) |
| `final_patch` | The agent's final code change |

## Early findings (preliminary, n=125 traces)

These numbers come from a 125-trace test sample (`python -m pipeline.collect --failed 100 --resolved 25`). The sample was picked to be mostly failures, so it does not show the overall success rate. All numbers will be re-checked on the full collection.

| Stat | Value |
|---|---|
| Rows scanned | 209 |
| Traces kept | 125 (100 failed, 25 resolved) |
| Distinct bugs | 124 |
| Distinct repos | 108 |
| Steps per trace | median 65, min 36, max 100 (100 = OpenHands step limit) |

| Solved? | How it ended | Count | Meaning |
|---|---|---|---|
| No | `submit` | 79 | Agent declared it was done, but the fix was wrong |
| No | hit 100-step limit | 21 | Never finished |
| Yes | `submit` | 23 | Normal success |
| Yes | hit 100-step limit | 2 | Fix was already correct; agent kept working |

Takeaways:

- 79 of 100 failures (79%) were confident wrong submissions, not give-ups or timeouts.
- An agent saying "done" tells you little. Grading has to check the final code, not the agent's claim.
- These failures are good material for tasks: the agent got far enough to submit, so the bug is within reach but was missed.

## Example: one failed trace

Bug `PlasmaFAIR__sdf-xarray-24`: writing data to NetCDF (a scientific file format) crashed when variable names contained `/`. The agent took 92 steps, ended with `submit`, and `resolved = 0`.

| Steps | What the agent did |
|---|---|
| 0 | `think`: planned |
| 1–5 | Viewed the workspace, repo, README, source folder, `pyproject.toml` |
| 6–9 | Listed Python files, ran tests, `pip install -e .`, re-ran tests |
| 10–88 | Read code, edited, wrote its own test scripts |
| 89–90 | Ran its own `final_verification.py`, then one specific test |
| 91 | `finish` |

The agent checked its work only with its own scratch scripts (which also ended up in its final patch), declared success, and was wrong. This is the "false confidence" pattern behind most failures in the sample.

## Lessons from building the harness

The practice task `practice_tasks/add_bug` has one bug: `add()` returns `a+b+1`. Getting the agent to pass it took three runs.

| Run | Result | What happened | Lesson |
|---|---|---|---|
| 1 | FAIL | The agent fixed the bug, but the grader script `test.sh` was missing | Broken graders cause false fails. Always check the reference fix passes |
| 2 | FAIL | The visible test file was missing. The agent found a leftover compiled `.pyc` file in the image and decompiled it to recover the tests | Information leaks into images. Added `.dockerignore` and cache cleanup |
| 3 | PASS (4 steps, $0.0007) | Explore → read code and run tests → fix with `sed` → re-test → stop | Harness works end to end |

Agents also often pipe commands (`pytest | tail`), so the recorded exit code can be `tail`'s instead of pytest's. Read the output; do not trust exit codes alone.

## Task format (Step 4 design)

Planned. Each task will be a folder generated by a script.

| File | Contents | Comes from |
|---|---|---|
| `instruction.md` | Where the repo is + the GitHub issue text (recovery tasks add a note about the previous attempt) | `problem_statement` |
| `environment/Dockerfile` | `FROM` the pre-built image, `WORKDIR /testbed`; recovery tasks also apply the failed agent's patch | `docker_image`, trace `model_patch` |
| `solution/solve.sh` + `fix.patch` | Applies the developers' real fix (recovery tasks first undo the bad fix) | `patch` |
| `tests/test.sh` + `test.patch` | Restores test files, adds the developers' tests, runs `FAIL_TO_PASS` + `PASS_TO_PASS`; exit 0 = pass | `test_patch`, test lists |
| `task.toml` | Labels: bug, repo, fresh/recovery, source trace, failure category | Both datasets |

Fresh tasks start from the buggy code. Recovery tasks start from a failed agent's wrong fix, and the new model must find what is wrong and finish the job.

## Repository layout

| Path | Purpose | Status |
|---|---|---|
| `agent/agent.py` | Minimal agent: system prompt, `run_shell` tool, loop, hidden grading, trace saving, CLI | Done |
| `pipeline/docker_utils.py` | Build images, start containers, run commands, copy files in, clean up | Done |
| `pipeline/normalize.py` | Convert one raw trace to the normalized format | Done |
| `pipeline/collect.py` | Stream traces, keep N failed + M resolved (max 2 per bug), save and print stats | Done |
| `scripts/peek_traces.py` | Inspect one raw trace | Done |
| `scripts/smoke_model.py`, `scripts/smoke_docker.py` | Setup checks | Done |
| `practice_tasks/add_bug/` | Toy task with a hidden grader | Done |
| `pipeline/detect.py`, `judge.py` | Failure detection | Planned |
| `pipeline/make_task.py`, `validate.py`, `evaluate.py`, `analyze.py` | Steps 4–7 | Planned |

## Quickstart

Requirements: Python 3.11+, Docker Desktop running, an Anthropic API key.

```bash
python -m venv .venv
source .venv/bin/activate          #Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               #then add ANTHROPIC_API_KEY (and optionally HF_TOKEN)

python scripts/smoke_model.py      #can we call a model?
python scripts/smoke_docker.py     #can we run a container?

python -m agent.agent practice_tasks/add_bug                       #run the agent on the practice task
python -m pipeline.collect --failed 100 --resolved 25              #collect a small sample of traces
```

## Roadmap

- [x] Step 0: Setup
- [x] Step 1: Tiny agent and practice task
- [ ] Step 2: Collect traces (test run done; full ~1,500 run next)
- [ ] Step 3: Find failures
- [ ] Step 4: Build tasks
- [ ] Step 5: Validate tasks
- [ ] Step 6: Test models
- [ ] Step 7: Analyze and write up
- [ ] Stretch: Fine-tune an open model on successful traces

## Related work

- [SWE-bench](https://github.com/SWE-bench/SWE-bench): real GitHub issues as agent tasks.
- [SWE-rebench](https://huggingface.co/datasets/nebius/SWE-rebench): 21k+ executable tasks; the source of our bugs and images.
- [SWE-rebench OpenHands trajectories](https://huggingface.co/datasets/nebius/SWE-rebench-openhands-trajectories): the source of our traces.
- [OpenSWE](https://huggingface.co/datasets/GAIR/OpenSWE): 45k executable environments.
- [SWE-Residual](https://arxiv.org/abs/2610.25899): tasks built from prior failed attempts; the closest prior work to our recovery tasks.
- [OmniCode](https://arxiv.org/abs/2602.02262): includes fixing partly correct patches.
- [Terminal-Bench / Harbor](https://github.com/harbor-framework/terminal-bench): inspiration for the task format.

Recovery tasks are not a new idea; SWE-Residual and OmniCode cover close ground. This project's aim is a small, carefully validated set built from labeled failures.

## Limitations

- Small sample so far: findings come from 125 traces.
- Python repositories only.
- All public traces come from one model (Qwen3-Coder-480B) and one harness (OpenHands), so failure patterns may not carry over to other agents.
- The pre-built Docker images are x86-only and run slowly on Apple-chip Macs.
- No model evaluation results yet.

## About

Built by Sanjay ([`sansen405`](https://github.com/sansen405)) as a learning and portfolio project. Designed and written by me, with AI assistance used as a coding tutor.
