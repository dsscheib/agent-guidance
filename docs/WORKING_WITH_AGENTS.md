# Working with a coding agent: one page

For the engineer who writes the request. It is drawn from [our December 2026 study](../maintainer/V5_STUDY.md) of
1,840 scored runs on four command-line agents and 31 builds on one real project. The owner in most of those runs was a
model standing in for a person, the task sets were small, and a gap of fewer than four passes in thirty was not counted
as a difference. Treat this as a starting point to try, not a rule.

## The habit

1. **Pick the model by the job, not by habit.** For a change to existing code, start one step below the top model.
   For a new build, use the top model. The table below has a starting point per tool.
2. **Below the top model, ask for a written plan first.** It matters most for a new build and for the cheapest GPT
   model. Skip it with the top model: there the same conversation left results unchanged at about twice the cost, and
   on the real project it cost more than doing the small task.
3. **Read the plan itself and reply once with whatever you notice.** This is the step that paid. With it, the cheapest
   GPT model passed 28 of 30, as many as the top model alone, at about a fifth of the builder's credits. On Copilot a
   reply was about a hundred words, and one reply was usually enough. A plan nobody answers is not this habit: the
   cheapest Claude model passed fewer that way (14 of 30 against 20 alone).
4. **Do not rely on the agent's questions or its closing message.** Answering only what the plan asked added nothing
   (18 of 30 with and without the answers), and replying to the closing message alone gave 17. A reviewer found that
   most of what the plans got wrong was written in neither the message nor the plan: you find it by noticing what is
   missing.
5. **Run the result yourself, early.** On the real project an automatic judge passed 27 builds and 9 of them worked
   when the owner tried them. A design nobody has run is a guess, however well it is argued.
6. **Before a build that leans on a document or a plan, ask the agent what it took from it and what it will do because
   of it.** This is the owner's own practice. The study did not test it.

## A starting model per tool

Passes are of 30 runs on fifteen tasks (twelve changes to existing code, three new builds), from short requests.
Credits per pass are in cents of Copilot's AI credits: metered on Copilot, projected from token counts elsewhere.

| Tool | Changes to existing code | New builds | What the runs showed |
|---|---|---|---|
| Codex | Terra, low effort | Sol, medium effort | Terra passed every change and 26 of 30 overall at 7.0 credits per pass; Sol 28 at 23.9. On new builds Sol passed 9 of 12 runs and Terra 3 of 12 |
| Copilot CLI | Terra, low effort; or Luna, low effort, with the plan and your reply | Sol, medium effort | Terra 25 at 9.9; Luna with a plan and one reply 27 at 3.7 (18 alone); Sol 28 at 22.2 |
| Claude Code | Opus, medium effort, where the work must pass | Opus, medium effort | Opus 14 of 15 at 69.8; Sonnet 23 at 21.7; Haiku at low effort 20 at 3.2. Opus passed every change; Sonnet and Haiku did not. The plan and reply showed no gain for Haiku |
| Antigravity | Neon, medium effort | Neon, medium effort | Neon 30 of 30. Its cost could not be read there; on three Copilot runs it cost 3.7 times what Sol did |

Lowest cost that held up: Luna at low effort with the habit above, on Codex and Copilot. Alone it passed 14 and 18 of
30, so do not use it without the plan and your reply.

Going above Sol: these runs do not show that it pays, or which model to pick. Opus (14 of 15) and Neon (30 of 30) did
not differ from Sol (28 of 30) by the four-run rule. Opus cost about three times Sol's projected credits per pass, and
Neon 3.7 times Sol's metered credits on three runs. Sol failed only on new builds, six runs an arm, so these tasks
leave little room to show a better model, and neither Opus nor Neon ran on the real project.

## What did not pay

- **A top model planning for a cheap one, reviewing it, or delegating to it.** Each cost from about what the top model
  costs alone to twice that per pass, and none passed more often by the four-run rule.
- **Copilot's Fusion High.** It passed 3 of 6 new builds at 58.8 credits a run. Fusion Standard with a plan and one
  reply matched Sol (28 of 30) at 14.6 credits per pass.
- **More guidance files.** With no guidance file, a short notes file and this full package, results were within two
  passes of thirty on both models tried. The package is for keeping a project's documents, checks and decisions
  current over months, which those runs did not measure.
