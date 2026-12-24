# How Each Role Knows What to Do (Reviewer, Advisor, Manager)

> [!NOTE]
> **Background (history).** This explains the ideas behind the roles, and the ideas still hold. Its file names are early examples: the locked tasks are in `pipeline-checks/developer/`, the change log is `pipeline-rejected-changes/developer.md`, and there are now six agents plus you. For what was built, read [04-pipeline-plan.md](04-pipeline-plan.md).

> Answers to: "How does the Reviewer, Advisor and Manager know what to check, what to fix and what the existing code is, when requirements change every time?"

---

## 0. The one idea that answers everything

**The self-improving loop does NOT review your feature. It reviews your Developer's way of working.**

There are three separate kinds of knowledge, stored in three separate places:

| Knowledge | Example | Where it lives | Changes how often | Who reads it |
|---|---|---|---|---|
| **A. The requirement** (WHAT to build) | "Add a rush-fee of 30% for jobs under 3 days" | The ticket / plan doc / acceptance criteria | **Every task** | Developer (and the inner-loop reviewer) |
| **B. The project context** (WHAT EXISTS) | Code, architecture, conventions, GraphQL-not-SQL rule | The repo itself + `CLAUDE.md` + `.claude/rules/` | Slowly, as the code grows | Developer reads it **live** at the start of every task |
| **C. The skill** (HOW to work) | "Write a failing test first. Run `tsc` before saying done. Read callers of a changed function." | `SKILL.md` / `agent.md` | Only when the **Advisor** proposes a change and the **Manager** approves it | Developer follows it; Advisor edits a copy of it |

**The self-improving loop improves C only.**
A changes every time, and that is fine. The loop is built so that a changing A does not matter (explained below).
B is not "known" in advance by any role. The Developer discovers it every time by reading the repo.

---

## 1. Two loops = two different "reviewers"

People get confused here because the word "Reviewer" is used for two different jobs.

```mermaid
flowchart TB
  subgraph INNER["INNER LOOP: today's real task"]
    T["Ticket / plan doc<br/>(requirement A, new every time)"] --> DEV1["Developer<br/>reads repo + CLAUDE.md (B)<br/>follows SKILL.md (C)"]
    DEV1 --> REV1["Task reviewer<br/>(your reviewer.agent.md + tests)<br/>checks against THIS ticket's acceptance criteria"]
    REV1 -->|SHIP| MERGE["You merge"]
  end
  subgraph OUTER["OUTER LOOP: improving the Developer"]
    EXAM["Locked exam: 20 past tasks<br/>each with its OWN requirement + OWN expected result"] --> DEV2["Developer (live or candidate SKILL.md)"]
    DEV2 --> GRADER["Exam grader<br/>checks each case against THAT case's answer key"]
    GRADER --> SCORE["Scorecard 12/20"]
    SCORE --> ADV["Advisor: one change to a COPY of SKILL.md"]
    ADV --> MGR{"Manager: approve / reject"}
  end
  MERGE -. "a real miss becomes a new exam case (added by a human)" .-> EXAM
```

| | Task reviewer (inner loop) | Exam grader (outer loop, the "Reviewer" in the video) |
|---|---|---|
| Reviews | Today's diff | The Developer's output on past exam cases |
| Checks against | **Today's** acceptance criteria (from the plan doc / ticket) | **That case's** locked answer key |
| Requirement changes? | Yes, every task. It is handed the new criteria each time | No. Each case is frozen forever |
| You already have it? | Yes: `reviewer.agent.md`, `verifier.agent.md`, `axon-verify` | No, this is what needs to be built |

---

## 2. The Reviewer (exam grader)

### How does it know WHAT to review?
It is handed exactly two things per exam case, nothing else:
1. The Developer's output for that case (the diff, the test results, the reply).
2. That case's **answer key**.

It does not read your current feature, your backlog or your ticket queue. It reviews **one exam case at a time**.

### "Doesn't the requirement change each time?"
**No, not for the grader.** Each exam case is a **complete, frozen package** that carries its own requirement:

```
exams/developer/cases/case-07/
  requirement.md      # "Discount must round half-up to integer cents"  (the requirement of THAT case)
  repo-snapshot       # git commit SHA of the code BEFORE the real fix
  hidden-tests/       # the tests from the real fix commit (Developer never sees them)
  rubric.md           # human-written: "must not use floats for money", "must touch only pricing/*"
```

Twenty cases = twenty different requirements. That is on purpose. It works like a **driving test**: every test route is different, but they all measure the same skill (driving). The route changing does not break the test, because each route has its own correct answer.

In Maya's case: each question ("How long does an edit take?", "Can I get a refund?") is a different requirement, and each has its own correct answer in `answer-key.csv`.

### How does it know what to check AGAINST?
Against the answer key of that case, which **a human created** from real history:
- **Code cases:** take a past bug or feature from git. The requirement is the ticket text. The code is the commit before the fix. The answer key is the tests from the real fix plus a short human rubric.
- **Reviewer-agent cases:** take a past diff with a known bug. The answer key is "the bug is on line 42: float rounding".
- **Maya cases:** the answer key is what Maya really replied.

The grader never decides what "correct" means. A human did that once, when writing the case.

### How does it grade and score?
| Step | Rule |
|---|---|
| 1. Deterministic checks first | Hidden tests pass? `tsc` clean? Lint clean? Only allowed files touched? Any of these fails → **FAIL** |
| 2. LLM rubric second | Only for what code can't check (convention followed, no invented behaviour). Result: PASS / FAIL + a one-line reason |
| 3. 3 runs | Every case runs 3 times with a fresh Developer each time |
| 4. Case score | A case counts as passed **only if it passes all 3 runs** |
| 5. Total score | Passed cases / total cases, e.g. **12/20** → written to a scorecard file |

---

## 3. The Advisor

### How does it know WHAT to fix?
It reads **the scorecard and the failure evidence**, never the requirements directly:
- Which cases failed, in which runs
- The grader's one-line reason for each failure
- The Developer's transcript for the failed runs (what it read, what it ran, what it skipped)
- `rejected.md` (changes that were already tried and failed)

### What does it fix?
**Only the Developer's skill file (C). It never fixes code. It never fixes the product. It never edits the exam or the grader.**

It looks for a **pattern that repeats across different cases**, for example:

| Failure reasons across cases | Pattern the Advisor finds | One change to a COPY of SKILL.md |
|---|---|---|
| case-03: "used float for money" · case-11: "rounding wrong" · case-17: "0.1+0.2 bug" | Developer doesn't know the money rule | Add: "Money is integer cents, half-up rounding, because floats lose cents" |
| case-05, 09, 14: "hidden test failed: caller broke" | Developer changes a function without checking callers | Add: "Before changing a function signature, grep for all callers and update them" |
| case-02, 08: "declared done but `tsc` fails" | Developer skips verification | Add: "Run `tsc` and the tests before saying done" |

### "Doesn't the requirement change each time?"
**Yes, and that is exactly why the Advisor must fix habits, not requirements.**
A rule like "rush fee is 30%" only helps one case. That is overfitting, and it gets caught:
- The **hold-out cases** (which the Advisor never sees) won't improve, so the Manager rejects it.
- A rule like "check callers before changing a signature" helps every future requirement. That is what survives.

**What the Advisor learns is HOW to work, so it still applies when the next requirement is different.**

### How does it know the existing code and functionality?
**It doesn't need to know your whole codebase, and it should not try.**
- The **Developer** is the one who reads the existing code, every time, live, from the repo snapshot of each case (and from your real repo during real tasks).
- The **Advisor** only needs to see **where the Developer went wrong** in that code. It gets this from the transcript and the grader's reason. If it needs more detail, it may open the case's repo snapshot **read-only**.
- Project-specific knowledge ("we use GraphQL, not raw SQL") belongs in `CLAUDE.md` / project rules (B), which the Developer reads at the start of every task. The Advisor may *propose* a line for that file, but only through the same approve/reject gate.

---

## 4. The Manager

### What does the Manager understand?
**The Manager does not read code, does not understand features and does not fix anything.** It makes **one decision per round: approve or reject**.

In the video, the Manager is **you** (Level 1 and 2), or an automatic rule you wrote (Level 3 `/goal`).

### What does it decide on?
Only numbers and a short summary the Advisor shows it:

| Input | Example |
|---|---|
| The one change, in plain English | "Added rule: run `tsc` before saying done" |
| Old score (LIVE) | 12/20 |
| New score (CANDIDATE) | 14/20 |
| Cases that got worse | none |
| Hold-out score | 4/6 → 4/6 (no drop) |
| Cost | +5% tokens |

**Decision rule:** approve only if the score went up, nothing got worse, the hold-out score did not drop and the cost is acceptable. Otherwise reject.

### "How does the Manager know what to fix in the Developer?"
**It doesn't fix the Developer. The roles are deliberately split:**
- **Advisor** = proposes (it sees the details)
- **Manager** = decides (it sees the evidence)
- **Developer** = does the work (it sees the code)
- **Grader** = measures (it sees only the output and the answer key)

No role does two jobs. That split is what stops the system from grading and approving its own work.

### How does it know the existing Developer?
The Manager knows exactly three things:
1. The **live** `SKILL.md` (the current Developer)
2. The **LIVE scorecard** (how good the current Developer is)
3. The **version history** in git (every approved change, with its score delta, so any version can be restored)

### Who changes things when the business requirements REALLY change?
**A human, in two specific places:**
- New rule for the product (e.g., Maya starts charging for rush jobs) → **add new exam cases** with the new answer, and update the requirement/plan doc for real tasks.
- New project convention (e.g., "we moved from REST to GraphQL") → update `CLAUDE.md` / rules, and add exam cases that check it.

The loop never invents requirements. It only learns to meet the ones humans wrote down.

---

## 5. One-page summary

| Question | Reviewer (grader) | Advisor | Manager |
|---|---|---|---|
| Looks at | One case's output + its answer key | Scorecard + failure reasons + transcripts | Old vs new score, regressions, hold-out, cost |
| Checks / fixes against | The case's locked answer key (written by a human) | Patterns repeated across many cases | The acceptance rule (score up, nothing worse) |
| Affected by changing requirements? | No: each case carries its own frozen requirement | No: it fixes habits, not features; hold-out catches overfitting | No: it only compares numbers |
| Knows existing code? | No, doesn't need to | Only where the Developer failed (read-only peek at the snapshot) | No |
| Who knows existing code? | **The Developer**, by reading the repo + `CLAUDE.md` live on every task | | |
| Can change | Nothing (read-only) | A **copy** of SKILL.md only | Approve → copy becomes live; reject → logged in `rejected.md` |
| Who creates the "truth"? | **A human**: writes the exam cases and answer keys, and adds new ones when real misses or real requirement changes happen | | |

## 6. What the PDF leaves out
The PDF skips these details because Maya's case is simple: her business rules are fixed, and each question is a self-contained input with one correct reply. In software the same structure holds, but each exam case must carry its own **requirement + repo snapshot + hidden tests + rubric**. Building those cases from your git history is the main work of the system.
