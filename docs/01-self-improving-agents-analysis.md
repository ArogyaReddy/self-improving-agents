# Self-Improving Agents: Analysis for Software Development

> [!NOTE]
> **Background (history).** This is the first research and analysis. It records the thinking before anything was built. Folder names and decisions here are proposals: the pilot became the **Developer** playbook (not the Reviewer), and the benchmark is synthetic. For what was built, read [04-pipeline-plan.md](04-pipeline-plan.md).

**Source:** WeAreNoCode cheat sheet (PDF) plus 3 screenshots from the video
**Your names:** Worker → **Developer** · Checker → **Reviewer** · Coach → **Advisor** · Boss → **Manager**

---

## 1. What the PDF and screenshots describe

![The loop](assets/loop.jpg)

| Role | In the video | Claude Code artifact | Key rule |
|---|---|---|---|
| **Developer** (worker) | Answers client questions the way Maya would | `.claude/skills/my-clone/SKILL.md` | Every rule has a written reason. If it doesn't know, it says the fallback sentence and never guesses |
| **Reviewer** (checker) | Grades each reply PASS/FAIL against Maya's real answer | `.claude/agents/checker.md` (tools: Read, Grep, Glob only) | Read-only. Never told which version wrote the reply. Never fixes anything |
| *Exam* (the hidden piece) | 20 real Q/A pairs, run 3 times | `exam/answer-key.csv` + `run-exam` skill + `Edit(/exam/**)` deny | A question passes only if it passes **all 3 runs** (pass^3) |
| **Advisor** (coach) | Finds the biggest failure pattern and makes **one** change to a **copy** | `.claude/skills/coach/SKILL.md`, `candidates/`, `versions/`, `rejected.md` | One change per round. Never touches the live skill, the exam or the checker |
| **Manager** (boss) | Decides what goes live | You, or `/goal` with a limit of 10 rounds | L1: you give notes · L2: Advisor suggests, you approve · L3: full auto with a hard stop |

The screenshot of the A/B test shows the main idea: **Live (5/20) and a copy (10/20) take the same exam, the copy is approved and becomes V3, and V1 and V2 stay so you can roll back.**

### The real idea (it is not about video editing)
> The agent's **instructions** get better. The model does not. Every change to the instructions has to *earn its way in* by scoring higher on a fixed, locked exam that someone else grades.

This is **eval-driven prompt/skill engineering with a ratchet**: the score can only go up, because a candidate is accepted only if it improves the score and breaks nothing.

---

## 2. Why this is needed and why it exists

Without the loop, people improve agent instructions by **gut feel**:

| Problem without the loop | What the loop adds |
|---|---|
| You edit `SKILL.md`/`CLAUDE.md` and *hope* it helped | A before/after score on the same exam |
| A fix for one case quietly breaks two others (the video saw this: +3 fixed, −2 broken) | A regression check on every question |
| The agent grades its own work and calls it "done" | A separate, read-only Reviewer that grades blind |
| One run looks fine, the next one fails (LLM output varies) | 3 runs, and a question counts only if it passes all of them |
| The agent "fixes" the score by editing the test | The exam is locked |
| Bad changes get tried again and again | `rejected.md` lists what was already tried |
| No way back | `versions/` keeps every older version |
| Model upgrades change behaviour without anyone noticing | Re-run the exam after an upgrade |

**In short:** it turns "the AI seems better" into "the AI scores 10/20, up from 5/20, and nothing got worse".

---

## 3. Can a "self-improving agent" really work?

**Yes, with a limit you need to know about.**

- ✅ **Real:** improving the *instructions, skills, tools and scaffolding* around a frozen model, checked against tests. Research and real tools back this up:
  - **Reflexion** (2023): agents write down what they learned from failures and reuse those notes on later tries.
  - **OPRO** (DeepMind, 2023) and **DSPy / MIPRO / GEPA** (Stanford, 2023–25): automatic prompt optimization against a metric. GEPA uses an LLM to reflect on execution traces, which is the Advisor's job.
  - **ADAS** (2024), **Darwin Gödel Machine** (Sakana/UBC, 2025) and **SICA** (2025): coding agents that rewrite their own scaffolding and are validated on SWE-bench. DGM went from about 20% to 50% on SWE-bench Verified.
  - **Karpathy's `autoresearch`**: propose a change → run → metric → keep or `git revert`. This is the same ratchet run overnight.
- ❌ **Not real (here):** the model learning, getting smarter in general, or changing its weights. Nothing gets "trained".
- ⚠️ **Limits you will hit:**
  1. **Overfitting.** 20 questions can be "taught to the test". You need a **hold-out set** the Advisor never sees.
  2. **Noise.** ±1–2 questions of random movement (the PDF says this too). Small gains may not be real.
  3. **Reward hacking.** In DGM, some agents deleted the detector that caught them faking tool use. Locks must be real.
  4. **A plateau.** Instructions can't go beyond what the model is able to do.
  5. **A weak checker.** An LLM judge makes mistakes. Calibrate it before you trust it.
  6. **Cost.** Each candidate costs 3 runs × N cases × (Developer + Reviewer).

---

## 4. Software adaptation: two loops, not one

This is the most important design point. In software there are **two different loops**, and the video only shows the second one.

```mermaid
flowchart TB
  subgraph INNER["Inner loop: per task (improves the CODE)"]
    D1[Developer writes code] --> R1[Reviewer: tests, lint, types, reviewer agent]
    R1 -->|FAIL| D1
    R1 -->|PASS| M1[Manager approves merge]
  end
  subgraph OUTER["Outer loop: per skill (improves the DEVELOPER and REVIEWER themselves)"]
    S[Live SKILL.md / agent.md] --> E[Locked exam: golden tasks]
    E --> SC[Scorecard pass^3]
    SC --> A[Advisor: one change to a candidate copy]
    A --> E2[Same exam on candidate]
    E2 --> M2{Manager: higher score and no regressions?}
    M2 -->|approve| S
    M2 -->|reject| RJ[rejected.md]
  end
  INNER -.failures and corrections become new exam cases.-> E
```

- **Inner loop** = TDD/CI. This is normal iteration, not self-improvement. **You already have it** (see §6).
- **Outer loop** = the self-improving part. What gets better is `tdd/SKILL.md`, `reviewer.agent.md`, `CLAUDE.md` and project rules.

### Mapping each role to software

| Role | What gets graded | "Answer key" in software | Grader (deterministic first, LLM second) |
|---|---|---|---|
| **Developer** skill (implement/fix) | Code produced for a task | **Golden tasks** taken from your own git history: past ticket + parent commit + the *hidden* tests from the real fix (SWE-bench style) | Hidden tests pass · lint · `tsc` · no files touched outside scope · diff size · LLM rubric for project conventions |
| **Test-writer** skill | Tests produced | Known-buggy versions of the code (mutants) | **Mutation score**: do the tests fail on the mutants? |
| **Reviewer** agent | Findings on a diff | **Seeded-bug diffs**: real past bugs plus clean diffs | Catch rate (recall) **and** false-alarm rate on clean diffs |
| **Planner / understand** skill | Plan doc | Past tickets with the root cause you actually found | LLM rubric: same root cause? all acceptance criteria present? |
| **Delivery** (commit/PR) | Commit message, PR text, gate behaviour | Past good PRs | Rubric plus hard checks (refuses on red, never pushes without approval) |

> [!TIP]
> Software has an advantage that video editing does not: **executable oracles**. Tests, compilers, linters and mutation scores are deterministic graders that cost nothing to run. The LLM Reviewer should only grade what code cannot check (conventions, clarity, tone of the PR).

### Who checks the checker?
The Advisor may improve the Reviewer agent, **but the Reviewer's exam (seeded bugs and clean diffs) is labelled by a human and locked.** The grader at the top of the stack must always be either deterministic or human-owned. Otherwise you get DGM-style hacking.

---

## 5. What is already out there (before building anything)

| Existing thing | What it covers | Use it as-is? | Verdict |
|---|---|---|---|
| **Anthropic `skill-creator`** (`anthropics/skills`) | Eval loop for skills: `evals.json`, parallel subagents with/without the skill, grader agents, benchmark viewer, trigger/description tuning | **Yes.** It is the closest ready-made match for the exam and Reviewer parts | ⭐ Best starting point for the exam harness |
| **Karpathy `autoresearch`** | Propose → run → metric → keep or `git revert`, run overnight | Pattern only (built for ML training) | ⭐ Best pattern for Level 3 (git ratchet) |
| **promptfoo** | Declarative eval suites, LLM-rubric plus deterministic asserts, side-by-side skill versions via the Claude Agent SDK provider, CI gating | Yes, for CI regression | ⭐ Best for running "re-run on every skill PR / model upgrade" in CI |
| **DSPy + GEPA** (`gepa-ai/gepa`) | Automatic reflective prompt evolution with Pareto selection | Only if you move prompts into Python programs | Strongest automatic Advisor, but heavier. Use later |
| **claude-reflect / `/reflect`-style plugins** | Capture corrections → propose `CLAUDE.md` rules | Yes, for **Level 1** | Useful, but it has **no exam**, so nothing is verified |
| `muratcankoylan/.../self-improvement-loops`, `orchestra-research/.../evolving-ai-agents` (skills.sh) | Community skills that describe these loops | Read them for ideas | Low install counts. Review before trusting |
| **DGM / SICA / ADAS** | Research systems where agents rewrite their own code | No (research, sandbox-heavy) | Good for ideas and safety lessons |
| **Inspect AI, OpenAI Evals, Braintrust, LangSmith** | General eval frameworks | Possible | Overkill for a skill-level loop |

> [!NOTE]
> No single off-the-shelf product does the **full four-role loop with governance** (one change per round, rejected log, locked exam, human approval) for coding skills. The video's design is a good *governance layer*, and the existing tools provide the *harness*.

---

## 6. What **you** already have (from inspecting `~/.copilot` and `~/.claude`)

| Role | Already in your setup | Status |
|---|---|---|
| **Developer** | `axon-core:tdd`, `axon-core:go-until-done`, `plan-feature`, `understand` | ✅ Strong |
| **Reviewer** (inner loop) | `reviewer.agent.md` (read-only, SHIP/DO NOT SHIP), `verifier.agent.md`, `axon-verify`, `no-mistakes` pipeline | ✅ Strong |
| **Lock** | `axon-guard` hooks: tests locked during GREEN, phase changes need recorded evidence | ✅ Stronger than the video's single `Edit` deny |
| **Manager** | GO approvals, `go-until-done --max-iterations`, `git-push` refuses on red | ✅ Present |
| **Exam for your skills** | none | ❌ **Missing** |
| **Advisor** (measured skill improvement) | none. Skill edits today are gut-feel | ❌ **Missing** |
| **Versioned skill history plus rejected log** | partial (git, if the skills are in a repo) | ⚠️ |
| **Level 1 capture** (corrections → rules) | `issue-tracker`, `handoff` journal, but not routed into skills | ⚠️ |

**Conclusion:** your inner loop is already better than the video's. **The gap is the outer loop:** a locked exam for your own skills and agents, plus an Advisor that proposes one measured change at a time.

---

## 7. Improvements over the video's design (for software)

1. **Train/hold-out split.** The Advisor sees about 70% of the cases. Approval also needs the hold-out set to stay the same or improve. This is the single biggest fix for overfitting.
2. **Deterministic graders first.** Tests, types, lint and mutation score come first. The LLM Reviewer only grades what code can't check.
3. **A real lock.** `Edit(/exam/**)` alone does not stop `Bash` (`echo > exam/...`). Add: Bash deny patterns or a PreToolUse hook (you have `axon-guard`), plus a **checksum of the exam** that `run-exam` checks before every run. Or keep the exam outside the repo.
4. **Use git instead of a `versions/` folder.** Each candidate is a branch or `git worktree`. Approval is a commit whose message includes the score delta. Rejection deletes the branch and adds a line to `rejected.md`. Rollback is `git revert`.
5. **Calibrate the checker first.** Before trusting it, run it on 10 hand-labelled PASS/FAIL examples. It needs ≥90% agreement with you.
6. **A noise-aware acceptance rule.** Approve only if the gain is ≥2 *and* there are 0 regressions *and* the hold-out score holds. Otherwise re-run once.
7. **Track cost.** Log tokens and time per exam. A candidate that scores the same but costs 40% more is a reject.
8. **The exam grows from real life.** Every real miss (a bug that escaped, a review comment the Reviewer missed, a user correction) becomes a new locked case. A human adds it, never the agent. This is what makes it improve over time.
9. **Keep "one change per round".** It is good experimental practice (one variable at a time).
10. **Keep "a reason for every rule".** Rules with reasons generalise better to cases they don't mention.

---

## 8. Plan, approach and end goal

**End goal:** every skill and agent you rely on (tdd, reviewer, verifier, understand, git-push) has a **locked exam and a scorecard**. Every change to a skill is a candidate with a before/after score that you approve. When a model upgrade arrives, you re-run the exams and *know* the impact.

```mermaid
flowchart LR
  P0["Phase 0: Pick pilot<br/>(Reviewer agent)"] --> P1["Phase 1: Build exam<br/>20 seeded-bug + clean diffs<br/>train/holdout, lock + checksum"]
  P1 --> P2["Phase 2: Baseline<br/>3 runs, calibrate grader"]
  P2 --> P3["Phase 3: Advisor at Level 2<br/>5-10 rounds, you approve"]
  P3 --> P4["Phase 4: Extend to Developer skill<br/>golden tasks from git history<br/>in worktrees, hidden tests"]
  P4 --> P5["Phase 5: CI + Level 1 capture<br/>promptfoo on skill PRs and model upgrades<br/>real misses become exam cases"]
  P5 --> P6["Phase 6 (optional): Level 3<br/>autoresearch-style overnight ratchet<br/>only for deterministic exams"]
```

**Why the Reviewer agent is the pilot:**
- The input is a diff and the output is a list of findings, so it needs no repo setup and each run is cheap and fast.
- The answer key is objective: a seeded bug is either caught or missed.
- It has a direct payoff: fewer bugs get past review.

**Proposed folder layout** (this workspace):
```
self-improving-agents/
  exams/<skill>/cases/…        # locked, human-owned, checksum file
  exams/<skill>/holdout/…      # Advisor never reads
  .claude/agents/grader.md     # read-only
  .claude/skills/run-exam/     # runs N=3, writes scorecard, verifies checksum
  .claude/skills/advisor/      # one change → candidate branch → exam → compare → ask
  results/<skill>/LIVE|CANDIDATE-<date>.md
  rejected/<skill>.md
```

---

## 9. How this helps you

| Today | With the outer loop |
|---|---|
| "I think the new reviewer prompt is better" | "Reviewer catch rate went from 11/20 to 15/20, false alarms 2 → 1, hold-out unchanged" |
| A skill tweak silently breaks another behaviour | A regression shows up on the scorecard before it goes live |
| A model upgrade is a leap of faith | Re-run the exams and get a measured impact the same day |
| Lessons sit in handoff notes and get forgotten | Each real miss becomes a permanent test the skills must keep passing |
| Skills grow long with untested rules (studies suggest unvalidated context can *hurt* quality and cost) | Every rule has earned its place. Rules that don't help can be removed, and the removal is measured too |
| Your axon plugin is hard to share with confidence | Each skill ships with its exam and score, so others can trust it |

---

## 10. Verdict as architect

- **The concept is real and worth doing.** In software it is *easier* than in video editing because you have executable oracles.
- **Don't build it from scratch.** Use **Anthropic `skill-creator`** as the eval harness, the **video's governance rules** (one change, blind read-only grader, locked key, pass^3, rejected log, human approval), the **autoresearch git ratchet** for versioning, and **promptfoo** for CI later.
- **Add what the video lacks:** a hold-out set, a real lock (hook plus checksum), checker calibration, a noise-aware acceptance rule and cost tracking.
- **Start at Level 2 on the Reviewer agent.** Move to Level 3 only for exams that are fully deterministic.

### Decisions for you
1. **Pilot skill:** Reviewer agent (recommended), or the TDD Developer skill?
2. **Where the exam cases come from:** real past bugs from one of your repos (e.g., adp-e-product) or synthetic seeded bugs to start?
3. **Harness:** adopt `skill-creator` as-is, or build on the video's prompts adapted for code?
