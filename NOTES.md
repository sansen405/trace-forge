# TraceForge lab notebook

TraceForge turns failed AI coding-agent traces (recordings of an agent's attempts) into verified RL environments (sealed tasks with an automatic grader), with a focus on "recovery tasks". This file is my lab notebook: dated entries recording what I did, what I found, and what I decided.

## 2026-11-29: Practice task and agent harness

- Built a minimal coding agent (`agent/agent.py`): a model (Claude Haiku via litellm) in a loop with one tool, `run_shell`, which runs commands inside a fresh Docker container (a sealed, throwaway Linux machine).
- A hidden grader (`tests/test.sh`, the script that decides pass or fail) is copied in only after the agent finishes.
- Practice task `practice_tasks/add_bug`: `calc.py`'s `add()` returns `a+b+1`.

| Run | Result | What happened | Lesson |
|---|---|---|---|
| 1 | FAIL | Agent fixed the bug, but `test.sh` was missing, so grading errored | A broken grader produces false failures; always check the reference solution passes |
| 2 | FAIL | Visible test file was missing; agent found a leftover compiled `__pycache__/*.pyc` file in the image and decompiled it to recover the tests | Information leaks into images; added `.dockerignore` and removed cache folders |
| 3 | PASS (4 steps, $0.0007) | Explored, read code and ran tests, fixed with `sed`, re-ran tests, stopped | Harness works end to end |

- Agents pipe commands (`pytest | tail`), so the recorded exit code can be `tail`'s, not pytest's. Read outputs; don't trust exit codes alone.
- Security: GitHub push protection blocked a push because my API key was in `.env.example`. Fixed by amending the unpushed commit. Keys now live only in `.env`.

## 2026-12-07: Trace data and test collection

- Data sources, linked by `instance_id`:
  - `nebius/SWE-rebench-openhands-trajectories`: 67,074 recordings of the OpenHands v0.54.0 agent running Qwen3-Coder-480B on real GitHub issues.
  - `nebius/SWE-rebench`: the bugs themselves (repo, buggy commit, real fix, real tests, pre-built Docker images).
- Wrote `scripts/peek_traces.py`, `pipeline/normalize.py` (raw trace -> steps of thought / tool / args / action / observation) and `pipeline/collect.py`.
- Example failed trace `PlasmaFAIR__sdf-xarray-24`: 92 steps. The agent verified with its own scratch scripts (`final_verification.py`, `comprehensive_test.py`, which also ended up in its patch), submitted, and was wrong.
- Test collection (100 failed + 25 resolved): 209 rows scanned, 124 bugs, 108 repos, median 65 steps (min 36, max 100).
  - Of 100 failures: 79 submitted a wrong fix, 21 hit the 100-step limit.
  - 2 resolved traces hit the step limit with the fix already correct.

## 2026-12-07: Decision: focus on recovery tasks

- A recovery task starts a new agent (no memory of the earlier attempt) from a failed agent's code changes already applied to the repo. It must find what's wrong and finish the fix.
  - Real-world analogy: taking over a colleague's broken pull request.
  - Different from self-correction, where the same agent retries in the same conversation.
- Each bug also gets a fresh version (original buggy code) as a baseline, so recovery and fresh can be compared on the same bugs.
- Prior work exists (SWE-Residual, OmniCode), so I will not claim novelty. My angle: does the type of earlier failure change how hard recovery is?
- Updated `collect.py` to skip failed traces whose patch changes no existing file (empty, or only adds new scratch files), since those give nothing to recover from. It also loads `HF_TOKEN` from `.env` now.

## 2026-12-07: Full collection (1,500 traces)

- 2,476 rows scanned -> 1,200 failed + 300 resolved, from 1,308 distinct bugs across 680 repos. Median 63 steps (min 27, max 100).
- 39 failed traces skipped because their patch changed no existing file (~3% of failures): almost every failure leaves real code changes behind.

| Outcome | Test run (100 failed) | Full run (1,200 failed) |
|---|---|---|
| Submitted a wrong fix | 79 (79%) | 1,034 (86.2%) |
| Hit 100-step limit | 21 (21%) | 162 (13.5%) |
| Stuck in a loop (detected by OpenHands) | 0 | 2 |
| Infrastructure error (1 unknown, 1 API timeout; excluded from analysis) | 0 | 2 |

- Resolved traces (300): 289 submitted a correct fix; 11 (3.7%) hit the step limit with the fix already correct.
- Finding: agents mostly fail by being confidently wrong, not by giving up. This motivates recovery tasks: the next agent inherits a fix that looks finished but isn't.
- Next step (Step 3): `pipeline/detect.py` to label each failed trace with:
  1. How the agent behaved: false confidence, step limit, looping, never ran tests before editing, edited test files, infrastructure error.
  2. What its patch did: files and lines changed, touched tests, left scratch files.

## Key findings so far

- Graders and images need checking as carefully as agents: a missing grader caused a false fail, and a leftover `.pyc` file let the agent recover hidden tests.
- In the full collection, 86.2% of failures were confident wrong submissions; only 13.5% hit the step limit.
- About 3% of failed traces left no changes to existing files, so nearly every failure can become a recovery task.
- In the example trace, the agent checked its work only with its own scratch scripts, which passed while the real tests failed, and those scripts ended up in its final patch.
- Recorded exit codes are unreliable when commands are piped; outputs must be read.

## Open questions

- Is recovering from a failed attempt harder or easier than starting fresh on the same bug?
- Does the type of earlier failure (wrong approach vs. partial fix vs. broke other tests) change recovery difficulty?
- Do models revert the earlier changes, build on top of them, or never notice the problem?
- Does giving the new agent the previous agent's summary or trace help?
- How many pre-built SWE-rebench images exist for my 1,308 bugs, and do they run acceptably on an Apple-chip Mac?

## 2026-12-07: First failure detection (Step 3)
- 1,200 failed traces: 86.3% false confidence, 13.5% hit step limit, 1.4% never ran tests,
  9.5% edited before testing, 51.9% left scratch files, 6.3% modified existing tests,
  median fix 21 lines in 1 file
- Detector bug caught: looping first measured at 53.8%, but all flagged "loops" were editor
  actions (481 views, 162 str_replace) compared by summary only (e.g. viewing different line
  ranges of one file). Fixed by comparing full arguments. Lesson: validate detectors before
  trusting their numbers
- After the fix, true looping is 0.3% (3 traces). This agent works methodically
  (tests, no loops) but is still confidently wrong 86% of the time.
- Hypothesis to check by hand: agents verify against their own idea of the bug
  (their own scripts), not what the real tests require