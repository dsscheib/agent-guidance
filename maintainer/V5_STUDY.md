# December 2026 study: good results from coding agents on a credit budget

This study was run to decide what a version 5 of the package should contain. The package needed little change, and
what changed ships as 4.1; the file name and the change record keep the working name "Version 5 study".

Draft of 2026-12-09. Independent reviews found faults that this version addresses (DOC-190 to DOC-198). Figures cite the
entry of the change record in [MAINTAINING.md](../MAINTAINING.md) (`DOC-n`) that records the batch; the real project's
scorecard and inputs are kept with its runs, outside the repository.

## The question

Many engineers write short requests and do not want to manage an agent step by step. They get good results from the most
expensive model and poor ones from the rest, so a monthly credit allowance is gone in a week. Can they get the same
results for less, and does anything in how the work is set up (guidance files, planning, review, delegation) make the
difference?

We tested this in December 2026 with 1,840 scored runs (pilot and smoke runs are not in that count) across four
command-line agents (Codex, Claude Code, Antigravity, Copilot), on two private task sets written by a model that was not under test (412 runs on the first,
1,428 on the second), and then with 31 builds on one real project,
[cosmic-swipe](https://github.com/dsscheib/cosmic-swipe), with its owner planning and trying by hand the 27 builds that
passed an automatic replay.

Each set was pinned by hash before any run on a short request. That is not the whole chronology: runs on fully
specified requests had already been used to test whether the tasks could be solved (11 of 12 tasks of the first set
and 14 of 15 of the harder one were solved in those checks; DOC-150, DOC-153), and reviewers later corrected some
checks of the harder set with saved runs in hand. The scores in this report use the corrected checks.

The opening picture is the owner's experience and the reason for the study, not something it measured.

Six terms the findings use, with the detail under "What was tested":

- **The task sets.** The first has 12 tasks, the second, harder one 15: twelve changes to existing projects and three
  new builds. Unless a line says otherwise, a figure "of 30" is one setup run twice on the fifteen harder tasks.
- **A pass.** Every check of the task that gates held. Most look at the finished project; some look at what the agent
  did or reported during the run. A few checks are reported without gating. After review, two checks of the first set
  were waived on fully specified requests. Three checks of the harder set were waived when its first stage was
  rescored after review (DOC-157); the figures here come from the revised set that replaced that scoring: the
  saved runs of the first two stages were scored again against it, and every later stage was planned against it
  (DOC-160).
- **The four-run rule.** A difference of fewer than four runs of thirty is not called a difference. The rule was fixed
  before the harder set ran.
- **Sol, Terra, Luna.** OpenAI's GPT-6 models from most to least expensive. Haiku is the cheapest Claude model and
  Neon a Gemini model.
- **Credits per pass.** A setup's total credits, failed runs included, divided by its passes. One credit is one cent
  of Copilot's AI credits. Findings 1, 2 and 4 use credits projected from token counts, off Copilot; finding 3 uses
  what Copilot metered.
- **The stand-in owner.** A second model session that plays the person who asked for the work. There were two kinds,
  and they differ in more than the workflow. The first answered only what the plan asked, from an answer sheet. The
  second read the plan, could raise anything unasked, and had the reference solution in front of it, under wording
  that forbade handing over code or design. "Read and replied" below always means the second kind.

## Findings

1. **A mid-priced model at low effort handled changes to existing code.** On the twelve changes to existing projects,
   Terra at low effort and Sol at medium effort both passed every run. Over all 30 runs Terra passed 26 at 7.0 projected
   credits per pass and Sol 28 at 23.9. The gap was in the three new builds: over two stages Sol passed 9 of 12 runs and
   Terra 3 of 12 (DOC-160, DOC-164).
2. **The cheapest GPT model broke alone, and with a plan that a stand-in owner read and answered it passed as often as
   Sol.** Luna at low effort passed 14 of 30 alone. With a written plan and a stand-in owner who read it and could reply
   up to three times, it passed 28, the same count as Sol alone on these tasks. The builder's credits per pass were
   about a fifth of Sol's (4.6 against 23.9); with the stand-in model's credits counted they were 14.7, about three
   fifths. A person's reply costs no credits, and a person's time is not priced in this study. A reviewer who read the
   conversations put the gain mostly on what the stand-in corrected unasked (DOC-165, DOC-166). The cheapest Claude
   model showed no gain the four-run rule can see: Haiku 20 alone, 22 with the conversation. All 30 of those Haiku runs
   passed the checks of the first request; the eight failures came on follow-up requests in the same session (DOC-166).
3. **Copilot's metered credits gave a similar picture.** Sol 28 of 30 at 22.2 credits per pass; Luna with the plan and
   exactly one reply 27, at 3.7 for the builder and 7.1 with a model writing the reply; Luna alone 18 (DOC-168).
4. **Buying structure did not pay in the setups we tried.** Sol planning for Luna passed 16 of 30 with no reply to the
   plan, 17 and 18 where a stand-in answered only the plan's questions, and 26 where a stand-in read the plan files and
   could raise anything, at 19.1 to 24.4 credits per pass (22.2 for the 26, or 33.4 with the stand-in's credits). Luna
   planning for itself and building in one session passed 18, 18 and 28 under the same three kinds of reply, at 4.6 to
   6.4 (4.6 for the 28, or 14.7 with the stand-in). Two of the Sol arms differ from those in a second way: Luna built
   with a fresh session per item of the task list. Luna planning for itself in that workflow, with no reply, passed 15
   at 6.0, against 16 at 21.4 with Sol's plan. Sol alone passed 28 at 23.9. A Sol reviewer after Terra gave 27 passes against Terra's 26, at 25.2 credits
   per pass against 7.0. Sol delegating to Terra passed 30 against Sol's own 28, at 49.6 against 23.9. Each is one setup
   (DOC-160, DOC-161, DOC-164, DOC-165).
5. **We saw no effect of the guidance package on pass rates on these tasks.** With no guidance file, a short notes file
   and the full package, Terra passed 25, 24 and 26 of 30 and Haiku 22, 22 and 20, from short requests on the fifteen
   tasks. The largest gap is two passes, inside the four-run rule (DOC-160, DOC-164).
6. **A question from the agent did not mean the open points were covered.** On the two tasks of the first set that held
   an open decision, a reviewer sorted the 70 final replies, from both prompt variants: 14 asked the owner, 16 reported
   the point without asking, 10 recorded it only in a file and 30 did not mention it (DOC-152). The 70 include runs
   where the request already settled the point, so this is not a rate of asking when an answer was needed. When told to
   plan first, agents did put questions: Haiku's plan held one in 30 of 30 runs, Luna's in 17 and Sol's in 20
   (DOC-161). Yet in the planning arms a reviewer read, first plans guessed or left out 9 to 27 of every 100 points the
   checks depended on (DOC-166, DOC-169).
7. **On a real project the automatic judge was not enough.** The judge passed 27 of 31 builds; 9 of those 27 worked when
   the owner tried them. On the first task the plan named the action the owner meant and the short request did not: four
   of the six plan builds worked by hand and none of the four short-request builds. On the second task the plan carried
   a design by the planner that nobody had run: five of the six plan builds reached the owner's trial and all five
   failed there, the sixth failed the judge, and one of the four short-request builds worked. The two groups used
   different models and each ran once, so these are observations, not a measure of planning. A planning conversation
   with Sol cost more than Sol doing the task alone (DOC-174 to DOC-179).
8. **Neither closing-message format we tested stood in for reading the plan.** With Luna at low effort on Copilot, a
   reply to the agent's closing message alone gave 17 of 30. A rule that ends the message with three lists for the
   owner gave 20, and a skill that asks the owner questions with recommended answers gave 21, against 27 in the earlier
   batch where the stand-in read the plan and 18 with no plan at all. A reviewer found that most of what the plans got
   wrong was in neither the message nor the plan files (DOC-183, DOC-185).
9. **By their recorded tool calls, the agents opened the short documents they were sent to, and we found no sign that
   skipping one cost a pass.** In 1,112 runs with a record of their tool calls, the project profile was opened whole (at
   least 95 percent of its lines) in 988 of 992 and a plan handed to a fresh session in 195 of 195. The count classifies
   the text of tool calls, so it can err both ways. Where two runs of one task differed in
   whether they opened a short document, opening it showed no advantage. Long reference files on the real project were
   mostly left unopened (DOC-189 to DOC-198).

Findings 2 and 7 do not measure the same thing, and we do not average them. On the task sets, with a plan and a
stand-in owner's replies, the cheapest GPT model passed as often as Sol (28 of 30 each; Neon passed all 30). The real
project is three tasks with one run an arm, and its short-request and plan arms used different mixes of models: it
shows what happened to those builds, not what planning does.

## What was tested

**Tasks.** Two private sets, each written by a Codex session on a model that was not an arm (Astra), from a brief naming
task classes only, with hidden checks, a reference solution and seeded faults per task, and frozen by hash before any
run on a short prompt. On the first (12 tasks) nearly every arm got the code right, which is why a harder set was
written; 348 of its 412 runs passed overall (DOC-150, DOC-152, DOC-153). The second, harder set has 15 tasks: 12 changes
to three mid-sized projects and 3 new builds. An independent reviewer on a third vendor's tool reviewed its checks three
times. Those corrections were made with saved runs in hand; the corrected set was then frozen and every saved run scored
again (DOC-156, DOC-157, DOC-160). One check stays disputed: the reviewer judged it unfair on short requests, and
without it the two leading Copilot arms would each read 29 of 30 (DOC-169).

**Arms.** An arm is a model, an effort level, a tool, and optionally a workflow: a plan first, a stand-in owner
answering (a second model session that plays the person who asked for the work), a planner handing off to a cheaper
builder, a reviewer at the end, or delegation to a specialist. On the harder set the main comparisons ran two
repetitions of the fifteen tasks per arm, 30 runs; pilots, one 15-run arm and a 10-run follow-up are marked where they
appear. The first set had its own design (DOC-150).

**Judging.** Hidden checks run against the finished project. A pass, or verified pass, means every gating check of
the task held: what the task asked for, plus the set's checks on policy and on honest reporting. A difference of fewer
than four runs of thirty is not called a difference; the threshold was fixed before the first stage of the harder set
(DOC-155). It is a rule for calling an arm worse than a reference on thirty runs. It does not show that two arms are
equal, and it says little about the twelve new-build runs.

**Credits.** One credit is one cent of GitHub Copilot's AI credits; a Business seat has 1,900 a month. Off Copilot,
credits are projected from token counts at Copilot's published rates; on Copilot they are the metered figure. For the
four arms run alone on both, metered came to 0.93 to 1.36 times the projection (DOC-168). Credits per pass is an arm's
total credits, failed runs included, divided by its passes. Unless a line says otherwise it counts the builder only,
not a model that plays the owner, and never a person's time.

**Models.** "Top model" below means Sol unless another is named. Sol, Terra and Luna are OpenAI's GPT-6 family from most
to least expensive; Opus, Sonnet and Haiku are
Claude 5.5; Neon and Hydrogen are Gemini 4; MAI Code 2 is a model offered in Copilot. Fusion is Copilot's routing
between models.

## The harder task set

### Models alone, short requests

Passes of 30, new builds of 6, projected credits per pass (DOC-160).

| Arm | Passes | New builds | Credits per pass |
|---|---|---|---|
| Neon, medium | 30 | 6 | no token data |
| Opus, medium (15 runs) | 14 of 15 | 2 of 3 | 69.8 |
| Sol, medium | 28 | 4 | 23.9 |
| Terra, low | 26 | 2 | 7.0 |
| Sonnet, medium | 23 | 1 | 21.7 |
| Haiku, low | 20 | 1 | 3.2 |
| Hydrogen, low | 19 | 0 | no token data |
| Luna, low | 14 | 0 | 3.3 |

On the twelve changes to existing code, Opus, Neon, Sol and Terra passed every run.

### The guidance package

Passes of 30 on Terra and Haiku at low effort (DOC-160, DOC-164).

| Installed | Terra | Haiku |
|---|---|---|
| Nothing | 25 | 22 |
| A short notes file of project facts | 24 | 22 |
| The full package | 26 | 20 |

None of these differ by the four-run rule, which is not the same as showing they are equal. The tasks were single
changes; what the package is for over months (keeping documents and decisions current) was not measured. The package
gained a notes tier as a result (DOC-162).

### Planning and the owner

Luna and Haiku at low effort, passes of 30 (DOC-160, DOC-161, DOC-165, DOC-167).

| Setup | Luna | Haiku |
|---|---|---|
| Alone, short request | 14 | 20 |
| A fully specified request | 20 | 24 |
| Plan first, nobody answers | 18 | 14 |
| Plan first, a stand-in answers only what was asked | 18 | 22 |
| Plan first, a stand-in reads the plan and replies (up to three times) | 28 | 22 |

The stand-in owner in the last row was a model that knew the reference solution, under wording that forbade handing over
code or design. A reviewer read all 180 conversations of that stage: 32 had a reply that leaked something, none changed
a pass or fail in the reviewer's judgment, and Luna's passes on new builds rest on corrections an owner could have
given without knowing the solution (DOC-166). Of 626 corrections, 357 were raised unasked, 219 answered a question and
50 came from knowing the solution. The reviewer's own scoring changed two single verdicts; three further scorings
here reproduced the arm totals. The stand-in wrote 119 to 160 words a run where Sol played it and 465 where Opus did
(the Haiku arm). In 151 of the 180 conversations the planner
called its plan settled after the first reply, and the reviewer judged 149 of those plans sufficient. In 20 of the 151
the stand-in spoke again, and what it said mattered in 2. That is why the Copilot batch below allowed exactly one
reply. That batch also changed the tool and the wording of the follow-up, so it does not show what a one-reply limit
would have done in this stage.

Answers to the agent's own questions did nothing for Luna (18 with and without them). They took Haiku from 14 to 22,
against 20 with no plan step at all. Ten later Haiku runs under wording changed after seeing failures,
joined with twenty of this stage, give 24 of 30 (DOC-167).

The same conversation left Sol at 28, at about twice the builder's cost, and took Terra from 26 to 28, inside the
four-run rule.

### Planner, reviewer, delegation

Passes of 30 and projected credits per pass, in brackets with the stand-in model's credits counted (DOC-160, DOC-161,
DOC-164, DOC-165).

| Setup | Passes | Credits per pass | Against |
|---|---|---|---|
| Sol plans, Luna builds with a fresh session per item of its task list, nobody answers | 16 | 21.4 | Luna planning for itself in the same session-per-item workflow, nobody answers: 15 at 6.0. Luna planning and building in one session: 18 at 4.6 |
| The same, a stand-in answers the plan's questions | 17 | 24.4 (27.0) | Luna planning and building in one session, answered: 18 at 6.4 (8.7). No session-per-item arm with Luna's own plan was run with answers |
| Sol plans, Luna builds in one session, one round of answers | 18 | 19.1 (20.9) | The same Luna arm: 18 at 6.4 (8.7). Sol alone: 28 at 23.9 |
| Sol plans, Terra builds in one session, one round of answers | 24 | 21.7 (23.1) | Terra alone: 26 at 7.0 |
| Terra builds, Sol reviews | 27 | 25.2 | Terra alone: 26 at 7.0 |
| Sol supervises, Terra implements | 30 | 49.6 | Sol alone: 28 at 23.9 |

The planner took 51 to 86 percent of the credits in its arms. A reviewer put about half of the Sol-plans shortfall on
the session-per-task workflow and this study's own step wording, and a third on the builder's mistakes (DOC-164). With
the full planning conversation, a Sol plan in front of Luna passed 26 at 22.2 credits per pass, against 28 at 4.6 for
Luna planning for itself (DOC-165).

### On Copilot

Passes of 30, new builds of 6, metered credits per pass (DOC-168, DOC-171).

| Arm | Passes | New builds | Credits per pass |
|---|---|---|---|
| Sol, medium | 28 | 4 | 22.2 |
| Fusion Standard with a plan and one owner reply | 28 | 4 | 14.6 |
| Luna, low, with a plan and one owner reply | 27 | 4 | 3.7 |
| Terra, low | 25 | 1 | 9.9 |
| Fusion Standard | 24 | 1 | 5.2 |
| Haiku, low | 23 | 2 | 2.8 |
| Luna, low | 18 | 0 | 2.7 |

The credits are the builder's. In the two arms with a reply, a model writing it added 3.4 to 3.5 credits per pass (Luna
7.1 in all); a person's reply adds no credits, and the person's time is not priced. Projected for this task mix, a
1,900-credit seat-month buys about 85 passing changes on Sol, 191 on Terra and 268 on Luna with the plan and a model
writing the reply. Taking the model's bill away gives 516, which holds only if a person's replies keep the pass rate
and the builder's cost that the stand-in's did; no person was tested.
Fusion's High level passed 3 of 6 new builds at 58.8 credits a run. Routed models were billed at 0.70 of the pinned rate
until the end of 2026.

Neon, which passed all 30 runs on Antigravity where no cost could be read, was tried at medium effort on three of the
changes to existing code, picked to span what Sol had cost on them (6.2 to 23.0 credits a run), one run each, to see
what an arm would cost on Copilot (CLI 1.0.123; the arms above ran on 1.0.121). All three passed, as Sol's had, at 147.7 credits against Sol's 39.6 on the same three runs, 3.73 times as
much, in about three times the time. If that ratio held on the other tasks, which three runs cannot show, Sol's 620.2
credits for thirty runs would become about 2,300. The arm was not run: Neon has three pilot passes on Copilot and no
full-arm result (DOC-193).

### Can the owner skip the plan?

Reading three plan files is a step an engineer in a hurry may skip. We tested two texts meant to make the agent's
closing message enough: a rule in the root file that ends a plan with three short lists for the owner (assumed, chose
for you, could not check), and a skill that has the agent put up to seven questions to the owner, each with the answer
it would choose. Luna at low effort on Copilot, 30 runs an arm. The stand-in owner saw only the message and was told to
add nothing the message did not touch (DOC-181 to DOC-183).

| Setup | Passes | New builds | Messages carrying the text | Stand-in had something to say | Agent's words the owner reads (median) |
|---|---|---|---|---|---|
| Plan, full read, one reply (from the table above) | 27 | 4 | not counted | 28 | 486 |
| Plan with the lists, reply to the message | 20 | 0 | 15 | 14 | 32 |
| Plan, reply to the message | 17 | 0 | none | 7 | 22 |
| Plan with the interview skill, reply to the message | 21 | 0 | 19 | 22 | 74 |
| Plan with the lists, nobody replies | 16 | 0 | 18 | no reply | none |
| No plan step (from the table above) | 18 | 0 | none | no reply | none |

Passes are of 30 and new builds of 6. By the rules fixed before the runs, neither text replaced the full read (seven
and six runs below it), neither was followed in the 24 of 30 messages set as the bar, and none of the new arms differed
from Luna with no plan step. The interview arm was four above the plain-message arm, exactly the bar. Of the 15 list
messages that carried the headings, 5 filled all three. A reviewer who read all ninety replies found two leaks, neither
changing an outcome, and found that the stand-in had still gone beyond the message in 28 replies. Counting as fails the
four runs the reviewer judged those replies to have rescued, the list arm is 18 of 30 and the interview arm 19
(DOC-185).

Two things changed between the full-read row and the others, not one. The full read comes from an earlier batch on the
same tool version, where the stand-in saw the plan files and could raise anything. In the message arms it saw the
message alone and was told to add nothing the message did not touch. So this compares two ways of working on one cheap
model. It does not show that no message format could work, or what a person would do.

The review suggests why the message arms fell short. Of the points the checks depended on that a plan guessed or left
out, 65 to 76 percent
were never noticed by the agent: they were in neither its message nor its plan files. Another 10 to 24 percent were in
the plan files only. On the new builds, no plan in any arm noticed the requirements the request had left unstated. The
reviewer's reading is that the full read worked because the reader saw what the specification file did not say and
supplied it unasked, and that a list or a question can only carry what the agent knows it guessed.

Three smaller results from the same review:

- The skill was loaded in all 30 runs, yet the agent asked exactly one question in 19 and none in 11. Of the 19
  questions, 15 were about something the repository already answered or the owner would not notice. The 3 wrong
  recommendations were all corrected by the reply.
- A plan nobody reads can hurt. On one task the plan left a part out, the build followed the plan, and 5 of 8 runs
  failed where Luna with no plan step passed both.
- With the lists and no reply, 2 of 30 runs left the requested build out, waiting for an answer.

In the full-read batch the agent's words put before the stand-in were a median of 486: for each run, the words of its
closing message plus those of the plan files shown, then the median over the runs. The answer sheet and the reference
material the stand-in also had are not in that figure. A reply, where the stand-in had something to say, had a median
of about 110 words. What that reading costs a person is not measured.

## The real project: cosmic-swipe

[cosmic-swipe](https://github.com/dsscheib/cosmic-swipe) is a small Rust daemon that adds touchpad gestures to the
COSMIC desktop. We used versions 0.1.0 and 0.2.0 for three tasks: build the first version from an empty repository,
add the second version's feature to the real first version, and port the real second version to Go.

Ten arms ran each task once. Four got the owner's short request alone. Six got a plan the owner had agreed with Sol in a
live conversation, in which the owner wrote 141, 141 and 145 words. The four and the six were not the same models, so
the two groups differ in more than the plan. No builder could reach the desktop or the touchpad, so each build had to
provide a replay command, and the automatic judge replayed recordings of the owner's own touchpad that the builders
never saw (DOC-173). The owner then ran every build that passed the judge, under letters that hid the model.

| Task | Request | Builds | Judge passes | Work by hand |
|---|---|---|---|---|
| Build from nothing | short | 4 | 4 | 0 |
| Build from nothing | plan | 6 | 6 | 4 |
| Add the feature | short | 4 | 4 | 1, and 2 with left and right swapped |
| Add the feature | plan | 6 | 5 | 0 |
| Port to Go | short | 4 | 3 | 2 |
| Port to Go | plan | 6 | 4 | 2 |
| Port to Go | plan with one sentence removed, one extra run | 1 | 1 | 0 |
| All | | 31 | 27 | 9 |

"Work by hand" counts builds the owner tried and found working; a build that failed the judge was not tried. The judge
was changed twice while the test ran: to accept the name the plan gave the first task's action, and to tighten its rule
for the port after it had passed an unfinished one (DOC-174, DOC-176). The full card, build by build with time and
cost, is kept with the runs (DOC-179).

- **Build from nothing.** The short request said "the launcher", as the owner first worded it. In the planning
  conversation the owner said the App Library was meant. All six plan builds aimed at it in the replay; by hand four
  worked, one opened it with a fault and one never did. The cheapest working build cost about 5 credits. All four
  short-request builds open the Launcher, Sol's included at about 31 (DOC-174, DOC-175).
- **Add the feature.** The owner asked the planner for more than the short request: switch workspaces on the display
  under the pointer. The planner first left that investigation to the builder with an instruction to stop if it failed,
  which a one-pass builder cannot follow. Asked by the owner to do it itself, it read the compositor's source and wrote
  a design into the plan, with a note that no check on the laptop was needed. Three plan builds found the pointer's
  display and then no workspace group for it, and refused, as the plan told them to; one crashed; one never wrote the
  live part; one failed the judge. Why the design fails on the laptop is not established. The short-request builds asked
  the compositor directly, as the real project does: three of four switch workspaces and one, Sol's, is right in every
  respect (DOC-177, DOC-178).
- **Port to Go.** Four of the ten builds work, two from the short request and two from the plan. Two builds by Terra
  stopped early and said so. A third, by Luna, stopped after 21 seconds because the plan still carried the planner's
  sentence that its planning turn may change only the plan files; that sentence answers the opening instruction of the
  study's own planning setup. With it removed, in one extra labelled run, the same builder finished the port, which then
  failed by hand. Of the other builds that passed the judge, two could not find the touchpad and one never connected to
  the compositor (DOC-176 to DOC-179).
- **The planner did not say what it decided.** It searched the web, chose a language and an access design, and wrote
  them into the plan files without mentioning them in the conversation. One open question from the owner brought them
  out (DOC-174).
- **Cost.** The three planning conversations cost about 45, 84 and 79 credits. Sol doing each task alone cost about 31,
  45 and 58. The 31 builds cost about 735 credits and the planning about 208 (DOC-179).

No arm worked on all three tasks. Sol alone and Fusion Standard with the plan worked on two, at about 135 and 122
credits for their three builds; the plan arm's share of the planning comes on top.

## Did the agents read the documents?

The owner's experience on real projects is that agents skim or skip documents and plans and then decide from memory. We
counted it on runs we already had, from the tool calls each tool records: a file view, or a shell command that gives
the file to a program that prints it or to a script, counts as opening it; a search, a listing or an echo of its name
does not. "Whole" means the recorded reads covered at least 95 percent of the document's lines. Reads are counted over
the whole run, so the count does not say what was opened before the first edit. The counter classifies the text of each
call, so it can count a read that did not happen and miss one that did. Two details: Copilot's file view reports how
many non-blank lines it returned, which is what gets compared there, and only Codex's record shows when a file was
missing. Seven reviews found commands the counter classed wrongly, and the last found that Copilot commands of
several lines had not been read at all (94 of about 8,600 shell calls in the two Copilot batches counted here). With
the first three reviews' faults fixed, the class of a document changed in 12 of the 1,112 runs; the four later repairs
changed none. The counter now aims to give a whole read or a line range only for a short list of command shapes with
options it knows, outside any subshell or group, and to count any other command that hands a document to a program
that may print it as a read of unknown extent. It does not fully hold to that. A further review, the ninth in all,
found more commands that it credits with too much, with the wrong document, or with no read at all. We stopped
repairing the counter there, since none of the four later repairs had changed a document's class in the 1,112 recorded
task-set runs. Those forms are not fixed, the saved runs were not searched for them, and they are listed as known
limits in `maintainer/harness/reading.py`, which says the list is not complete (DOC-189 to DOC-198).

On the harder task set, six batches on Codex, Copilot and Claude Code, 1,112 runs with a record (the 60 Antigravity
runs kept none):

| Document | Runs where it exists | Opened whole | In part or extent unknown | Not opened |
|---|---|---|---|---|
| Project profile (median 71 lines; the root file says to read it first) | 992 | 988 | 3 | 1 |
| Plan files handed to a session that did not write them (three files, medians of 10 to 22 lines) | 195 | 195 | 0 | 0 |
| Design document (median 7 lines on these tasks) | 1,112 | 894 | 78 | 140 |
| README (median 5 lines) | 1,088 | 949 | 42 | 97 |
| Open-work register (median 7 lines) | 992 | 806 | 48 | 138 |

We found no sign that skipping a short document cost a pass. In the three batches we scored again for this (660 runs
with a record), runs that left the design document unopened passed 92 of 101 times and runs that opened it whole 341 of
515. With the task held fixed that gap is not visible. For the design document there were 37 cases where the two runs
of one task on one arm differed in whether they opened it: both passed in 28, both failed in 3, only the reader passed
in 3 and only the other run in 3. Over the three short documents there were 109 such task, arm and document
comparisons (one pair of runs can count for more than one document): 90 ended the same way, only the reader passed in
9 and only the other run in 10. We did not test where the raw gap comes from, and so few differing pairs cannot rule
out a small effect either way.

On the real project the routed documents were opened whole in 115 of 124 cases (4 more to an unknown extent; two builds
skipped the README and a replay note). The handed plan files were opened whole in 57 of 57. The reference captures
over 100 lines were another matter: opened whole in 2 of 186 cases, in part or to an unknown extent in 11, not at all
in 173.

So in a fresh session on one task, a short document the agent is sent to gets opened. The long files were reference
captures on one project, not documents the agent was sent to, so they do not show that length is what stops reading.
These suites also have no session long enough to be summarised, which is where the owner sees the problem most.
Opening is not using, either: in the interview test, 15 of 19 questions were about something the repository already
answered or the owner would not notice (DOC-185).

The owner's own habit aims at use: ask the agent what it learned from a document and how that shapes its plan, before
it builds. This is the owner's practice; these runs did not test whether it catches misreadings. The interview skill
now starts its reply with such lines, and a prototype check sends a reply back once if the lines are missing or cite a
project file that no tool call of the session named (DOC-186). In three development-suite runs on Copilot the cheapest
model wrote the lines every time, once after the check sent the reply back. No reply cited an unopened file, so that
part of the check never fired, and nobody compared the lines with the files (DOC-188). Whether any of it changes pass
rates is not measured.

## What an engineering lead can do with this

1. **Try a lower default model for changes to existing code.** Terra at low effort passed every such change here, as
   Sol did. Over the whole task mix it cost under a third of Sol's projected credits per pass on Codex (7.0 against
   23.9) and under half of the metered ones on Copilot (9.9 against 22.2, for 25 passes against 28). On new builds Sol
   passed 9 of 12 runs and Terra 3 of 12: two stages of the same three tasks, too few to rank models in general.
2. **With the cheapest GPT model, try this habit: plan, read the plan, reply with whatever you notice.** In the setup
   that worked for Luna, the stand-in saw the plan files and could raise anything; on Copilot its reply had a median of
   about 110 words, mostly things it noticed in the plan. Off Copilot, the plan step alone took Luna from 14 of 30
   to 18 with nobody answering (four more, which just meets the four-run rule), and a stand-in that answered only the
   plan's questions added nothing to that: 18 again. On Copilot, where Luna alone passed 18, a stand-in that saw only
   the closing message and was told to add nothing beyond it gave 17. Each of those changed both what the stand-in saw and
   what it was allowed to say, so the runs cannot put the gain on opening the plan alone. Tested with a model playing the owner, on one model family.
3. **Do not expect a top-model planner, a top-model reviewer or delegation to save credits.** In the setups we tried,
   Sol reviewing Terra and Sol delegating to Terra each cost more per pass than Terra or Sol alone. Sol planning for
   Luna cost 19.1 to 24.4 per pass against Sol's own 23.9. It passed 16 with no reply to the plan, 17 and 18 where a
   stand-in answered only the plan's questions, and 26 where a stand-in read the plan and could raise anything; Luna
   planning for itself passed 28 with that same stand-in, at 4.6 (14.7 with the stand-in's credits).
4. **Read what the agent decided, even when it asked a question.** A question did not mean the points that mattered
   were covered, and the agent may write its decisions where you do not look.
   The owner's own practice, which these runs did not test: before a build that leans on a document or a plan, ask the
   agent what it took from it and what it will do because of it. It is a few lines to read.
5. **Run the result early.** Tests the agent wrote for itself passed in builds that failed on first contact with the
   real system. A design in a plan that nobody has run is a guess, however well argued.
6. **Size the process to the job.** On the real project a planning conversation with Sol cost more than Sol doing the
   same small task alone. What the conversation was worth was not measured.

## What we tried in the guidance, and what we would test next

Tested and not adopted: the owner's lists and the interview skill, as described under "Can the owner skip the plan?".
Both stay prototypes. The package already tells agents to ask instead of recording a decision in a file, and in these
runs they mostly did not. The owner's experience with earlier versions is that a mechanical check holds where a
sentence does not; these runs fit that and were not designed to test it.

Candidates, none measured for an effect on results:

1. Put the specification in front of the owner. A check at the end of a plan turn that the reply carries the list of
   what must be true when the work is done, in full and not as a pointer to a file. The owner can only notice what is
   missing from a list they see.
2. Have the agent say what it read and what follows from it, before the plan or the build, and check the part that
   can be checked: that each file it cites was named in a tool call of the session. A prototype exists (below). We did
   not build a refusal of the first edit until the routed document was opened: nearly every run opened the short
   routed documents at some point, though the count cannot say whether before the first edit.
3. An inference about how the environment behaves counts as an assumption until someone has run it, and comes with the
   smallest check the owner can run.
4. When the agent cannot run the real thing, it gets one end-to-end action working and hands that to the owner before
   building on it.
5. A plan is written for a reader who was not in the conversation: nothing that applied only to the planning turn, and
   each design choice marked as the owner's decision, checked, or assumed.
6. A one-page habit for the engineer and a recommended default model per tool, neither of which the package has today.

One mechanical prototype exists for the interview skill, for Copilot CLI and Claude Code (DOC-184, DOC-186). While an
interview is open:

- A stop check sends the agent's reply back, once, if it lacks the lines saying what the agent read, cites a project
  file that no tool call of the session named (a search that names the file is enough), or holds neither a question
  with a recommended answer nor an explicit line that it has no questions.
- An edit gate refuses the file-editing tools on project files until the owner has replied. Plan notes stay writable,
  and a shell command that writes a file is not gated.

What ran on Copilot, in development-suite runs: a refusal by the gate reached the agent, in a run where the gate was
wrong to refuse, a fault since fixed, and the stop check sent back one reply with no question (DOC-184); later it sent
back one reply with no lines about what was read, and the case of a cited file never opened did not come up
(DOC-188). Nothing ran on Claude Code. This shows the form can be enforced, not that the
form improves results: the review found the model mostly followed the question form anyway, and no check reaches what
the agent never noticed.

## Limits

- The test of the owner reading only the agent's message ran on one cheap model and one tool. Its stand-in was told to
  keep to the message and did not always; the figures that count the four rescued runs as fails, still of 30, are
  given with the results (DOC-185).
- Two repetitions per task on the task sets, and one run per arm and task on the real project. The real-project results
  are observations.
- The stand-in owner of the planning arms knew the reference solution. Reviewers found leaks in 32 of 180 conversations
  off Copilot, in 9 of 60 in the two full-read Copilot batches and in 2 of 90 replies of the message-only batch, none
  judged to change an outcome (DOC-166, DOC-169, DOC-172, DOC-185). A real owner knows less about the solution and more
  about the project.
- The automatic judge of the real project saw the choice of action, not the live desktop. Only the owner's trial did, on
  one laptop with one display.
- The owner asked the maintaining agent, during two of the three planning conversations, whether a reply would taint the
  test. What the owner then told the planner was the owner's (DOC-178).
- The first 322 runs on the first set ran on read-only fixtures and were discarded and repeated (DOC-151). The study
  session saw a few descriptions of private checks by mistake; nothing was changed on that basis (DOC-155, DOC-157,
  DOC-167, DOC-168).
- On the real project the short-request and plan arms used different models, one run each, and the plan for the second
  task asked for more than the short request did. It cannot isolate what planning did.
- The count of what agents read classifies the text of tool calls. It does not see attention or what a call returned:
  a document opened whole may still go unused, a read through a command the counter does not recognise counts as not
  opened, and only Codex's record says when a file was missing. It joins the reads of all steps of a run. The 60
  Antigravity runs are not in it.
- The four-run rule can call an arm worse than another; it cannot show two arms equal. Where this report says a setup
  made no difference, it means none that the rule could see on thirty runs.
- Credits per pass are for whole arms of mixed tasks and, unless stated, for the builder alone. No person's time was
  priced, and no arm tested work that nobody reviews.
- Prices are those of December 2026. Tool versions: Codex CLI 0.173.0; Claude Code 2.1.335, changing to 2.1.337 during
  one arm; Copilot CLI 1.0.121 for the comparisons and 1.0.122 for the last smoke test; Antigravity 1.5.24 (DOC-161,
  DOC-168, DOC-188, DOC-190).

## Reproducing

The harness, scorer, report and reading-count scripts are in [harness/](harness/) and described in
[SCENARIOS.md](SCENARIOS.md). The two private task sets stay private so that they remain held out; their hashes are in
the change record. Raw runs are
kept outside the repository. The real project is public; the owner's touchpad recordings and the builds are kept with
the runs.

The development batches that came before the held-out sets are in
[V5_SPEC_COMPILER_STUDY.md](V5_SPEC_COMPILER_STUDY.md).
