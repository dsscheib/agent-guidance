# Working with a coding agent: one page

For the engineer who writes the request. It is drawn from [our December 2026 study](../maintainer/V5_STUDY.md): 1,840
scored runs on four command-line agents (412 on a first set of twelve tasks, 1,428 on a harder set of fifteen), and 31
builds on one real project. The figures below are from the harder set unless a line says otherwise: fifteen tasks,
each one session's work, most arms run twice, which gives "of 30". Two limits apply throughout. Where an owner replied
in those runs, a model played the owner; no person was tested there. And a gap of fewer than four passes in thirty was
not counted as a difference. Treat this as a starting point to try, not a rule.

## The habit

1. **Pick the model by the job.** On Codex and Copilot, try a change to existing code one step below the top model:
   on Codex, Terra at low effort passed every such change, as Sol did. For a new build from a short request, with no
   planning exchange, start with the top model.
2. **With Luna on Codex or Copilot, or Fusion Standard on Copilot, ask for a written plan, read it, and reply with
   whatever you notice.** These are the setups where a gain showed. Luna, the cheapest GPT model, went from 14 of 30 to
   28 on Codex with up to three replies, and from 18 to 27 on Copilot with exactly one. Fusion Standard went from 24 to
   28 with one, in a setup that also changed which models it routed to; a reviewer put three of the four added passes
   on corrections the reader raised unasked and one on routing. On Copilot both then passed 4 of 6 new builds, as many
   as Sol alone. No gain showed for the others: Terra went from 26 to 28 and Haiku from 20 to 22, inside the margin,
   and Sol stayed at 28 at about twice the builder's cost.
3. **Know what that reply was.** The reader saw the plan files and could raise anything. It was a model with the
   reference solution in front of it, told not to hand over code or design. Reviewers judged that what it leaked
   changed no result. Off Copilot, where up to three replies were allowed, 357 of its 626 corrections were raised
   unasked. There the planner called its plan settled after the first reply in 151 of 180 conversations, and a reviewer
   judged 149 of those plans sufficient; where the reader spoke again, in 20 of them, it mattered in 2. So one reply is
   worth trying first. On Copilot, in Luna's arm, a reply had a median of about 110 words. Copilot's runs also changed
   the tool and the follow-up wording, so they do not show what a limit of one reply would have done on Codex. What a
   person's reply is worth was not measured.
4. **Do not count on the agent's questions or its closing message to carry it.** For Luna on Codex, answers to the
   plan's own questions added nothing (18 of 30 with and without them). For Haiku they did (14 to 22, against 20 with
   no plan at all). On Copilot, a reader who saw only Luna's closing message and was told to add nothing beyond it gave
   17, against 18 with no plan. A reviewer found that most of what the plans got wrong was written in neither the
   message nor the plan files.
5. **Run the result yourself, early.** On the real project an automatic judge passed 27 builds, and 9 of them worked
   when the owner tried them. A design nobody has run is a guess, however well it is argued.
6. **Before a build that leans on a document or a plan, ask the agent what it took from it and what it will do because
   of it.** This is the owner's own practice. The study did not test it.

Size the process to the job. On the real project each planning conversation with Sol cost more than Sol doing the
task alone (about 45, 84 and 79 credits against 31, 45 and 58). What the planning was worth there was not measured.

## A starting model per tool

Passes are of 30 runs on the fifteen tasks (twelve changes to existing code, three new builds) unless a line says
otherwise. Credits per pass are an arm's credits over its passes across that whole mix, failed runs included, in cents
of Copilot's AI credits: metered on Copilot, projected from token counts elsewhere. They count the model that builds;
where a model also wrote the owner's reply, the line says so.

| Tool | Changes to existing code | New builds | What the runs showed |
|---|---|---|---|
| Codex | Terra, low effort | Sol, medium effort, from a short request. Or Luna, low effort, with the plan and your reply | Sol 28 at 23.9. Terra 26 at 7.0, every change passed. Luna with the plan and up to three replies 28, with 5 of 6 new builds against Sol's 4 of 6. Two stages of the same three new builds pooled: Sol 9 of 12, Terra 3 of 12 |
| Copilot CLI | Terra, low effort. Or Luna, low effort, with the plan and your reply | Sol, medium effort, from a short request. Or Luna or Fusion Standard with the plan and your reply | Sol 28 at 22.2. Terra 25 at 9.9. Luna with the plan and one reply 27, and 18 alone. Fusion Standard with the plan and one reply 28, at 14.6 for the builder and 18.1 with a model writing the reply. New builds: 4 of 6 for Sol and for each of the two plan arms, 1 of 6 for Terra |
| Claude Code | Opus, medium effort | Opus, medium effort | Opus ran once per task: 12 of 12 changes and 2 of 3 new builds, at 69.8. Sonnet 23 at 21.7 and Haiku at low effort 20 at 3.2; neither passed every change |
| Antigravity | Neon, medium effort | Neon, medium effort | Neon 30 of 30. Its cost could not be read there; on three Copilot runs, all changes to existing code, it cost 3.7 times what Sol did |

What Luna with the plan costs depends on who replies. The builder alone came to 4.6 credits per pass on Codex and 3.7
on Copilot. With a model writing the reply it was 14.7 and 7.1. A person's reply costs no credits, and the person's
time is not priced here. Terra alone, at 7.0 on Codex, needs no reply. Luna without the plan and the reply passed 14
and 18 of 30. The same goes for Fusion Standard: 18.1 with a model's reply, against Sol alone at 22.2.

Going above Sol: these runs do not show that it pays, or which model to pick. Neon's 30 on Antigravity and Sol's 28 on
Codex are inside the margin, on different tools. Opus ran 15 times, too few for the four-run rule. Opus cost about
three times Sol's projected credits per pass, and Neon 3.7 times Sol's metered credits on three changes to existing
code. Sol failed only
on new builds, six runs an arm, so these tasks leave little room to show a better model, and neither Opus nor Neon ran
on the real project.

## What did not pay

- **A top model planning for a cheap one, reviewing it, or delegating to it.** Sol alone passed 28 at 23.9 credits per
  pass. Sol delegating to Terra passed 30 at 49.6. Sol reviewing Terra passed 27 at 25.2, where Terra alone passed 26
  at 7.0. Sol planning for Luna passed 16 to 26 at 19.1 to 24.4, where Luna planning for itself passed up to 28 at
  4.6. None passed more often than Sol alone by the four-run rule.
- **Copilot's Fusion High, on new builds.** It passed 3 of 6 at 58.8 credits a run. Sol alone passed 4 of 6 at 48.4 a
  run, and Luna with the plan and one reply 4 of 6 at 7.8 a run for the builder. Routed models were billed at 0.70 of
  the pinned rate until the end of 2026.
- **More guidance files.** With no guidance file, a short notes file and this full package, Terra passed 25, 24 and 26
  of 30 and Haiku 22, 22 and 20. The package is for keeping a project's documents, checks and decisions current over
  months, which those runs did not measure.
