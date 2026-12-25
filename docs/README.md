# Documentation

Read in this order to understand what was built and how.

| Document | What it tells you | State |
|---|---|---|
| [01 Analysis](01-self-improving-agents-analysis.md) | The research: the idea, why it is needed, what exists already | History |
| [02 Roles](02-how-each-role-knows-what-to-do.md) | How each role knows what to do when requirements change | History, ideas still hold |
| [03 First plan](03-plan-self-improving-agent-kit.md) | The first design (a QA testing agent) | Superseded |
| [04 Plan](04-pipeline-plan.md) | The design and how it works today, build status, costs, limits | **Current** |
| [04 Review log](04-review-log.md) | Every review round: what was wrong and how it was fixed | **Current** |
| [05 Plugin plan](05-axon-pipeline-plugin-plan.md) | Design-only plan for turning this pipeline into the `axon-pipeline` Claude Code plugin | Design only |

HTML copies are in `html/`. Rebuild them after any edit: `node tools/md2html.mjs docs/*.md`.

**Keeping them current:** a change in behaviour updates document 04 (plan) and adds to the review log. Documents 01 to 03 are not rewritten.
