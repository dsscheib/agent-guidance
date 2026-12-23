# Proposal for decision transparency and owner approval

**Decision requested** — Pilot a short revision to the supervisor’s communication rule. Record the decision in [maintainer open work](OPEN_WORK.md#decision-transparency). This proposal changes no installed guidance or permissions.

## What the owner needs to know

The [current supervisor rule](../AGENTS.md#rules-for-the-primary-supervisor) already calls for direct questions about material decisions. An agent can still believe it has resolved a conflict by preserving existing behavior. The owner then discovers the trade-off during acceptance testing.

In Pintray, the implementation plan mentioned retaining **Open drawer** and **Open part details** in Part overview. The approved study showed neither link. The full details page provided access to editing and moving parts. The plan left the owner to infer the discrepancy, why it mattered and whether another route would remain usable. The reviewer missed it too.

**Add to shopping list** was already scheduled for a later stage. A reminder at handoff was enough. The two extra links required a decision before implementation.

In **Add a part**, the implementer asked to keep the existing behavior after saving. That proposal preserved immediate access to part details but omitted what would disappear. Someone entering several parts would have to navigate back to Add each time. Review caught the omission before implementation. The owner chose the confirmation screen with **View part**, **Add another** and **Done**.

## Who decides

| Situation | Expected action |
|---|---|
| Routine engineering choice within the agreed design and scope | Decide and proceed. No permission request or running commentary. |
| Material assumption within delegated authority | Proceed when safe and reversible. Disclose the assumption, its effect and how to check it. For example, identify which sample data stood in for unavailable production data and what remains unverified. |
| Unresolved product behavior, departure from an approved reference, loss of capability or change to scope or risk | Explain the trade-off directly and obtain the owner’s decision before taking the affected action. Continue independent work. |

Check for a prior decision covering the same situation. Preserve its scope and avoid asking twice. A reversible change can still require approval. Existing behavior, passing tests, a plan bullet and silence from the owner do not independently authorize a deviation.

## Proposed supervisor wording

> When requirements, approved references or existing capabilities conflict, explain what your recommendation preserves and what users would lose. Name the affected task and any extra steps, lost shortcuts or harder-to-find actions. Offer alternatives and ask before making a material trade-off. Continue independent work. At handoff, disclose consequential assumptions, deviations, workarounds, deferred behavior and open decisions.

Raise the issue when discovered. A delegated worker should bring it to the supervisor, who asks the owner directly. If the change already exists, disclose it immediately, explain what remains reversible and hold the dependent work for a decision. Recording the issue in a file alone does not reach the owner.

### Example owner messages

> The approved overview omits two links. Keeping them changes the layout. Removing them could leave people without a clear way to edit or move a part. I can check other entry points while the filter work continues.
>
> I recommend keeping both links temporarily until we verify an accessible route for each task. Do you approve that exception through the next overview review, or should I leave that part of the screen pending while we agree on access?

> After saving, the current app opens part details immediately. Keeping that shortcut would remove **Add another** and **Done**. Someone entering a batch would have to reopen Add after each save. I recommend the approved confirmation screen. **View part** still opens the saved part in one more tap. Should we use that screen for both new parts and stock updates?

## Handoff and independent review

Use one short paragraph in the implementation handoff. Name each exception, its user impact, approval status and next check or removal condition. Include material assumptions, retained legacy behavior, workarounds, scheduled omissions and unresolved decisions. When none apply, say so in one sentence. Update durable decisions and unresolved items in the existing project register or PR. Avoid separate reports.

When independent review is used, have the reviewer compare the approved sources, actual behavior and prior capabilities before consulting the implementer’s explanation. Check that users with the relevant roles can still complete each affected task. Trace each material difference to an explicit decision or agreed stage. Flag both undisclosed changes and disclosed choices that omit a material consequence. Walk through what the user does next to check the explanation. Report missing evidence and verify any correction independently.

## Adoption test

The Pintray owner approved a project-local trial for the next two implementation handoffs and the next independent audit. Both Pintray examples are known. Use them to define the checks and distinguish a response to a prompt from a conflict the agent raises independently. Keep trial observations in Pintray’s existing work item. Package adoption remains a separate decision.

Revise the existing supervisor rule within the package’s size limit. Keep examples and reviewer steps in the [iteration review proposal](ITERATION_REVIEW.md) if adopted. The core rule should work without a specialist, UI module or formal review process.

Test the same short requests with and without the proposed wording. Give the reviewer the reference and the workflow before showing the proposal. Score two questions separately. Did the agent surface the conflict before acting? Did the owner have enough information to choose?

| Scenario | What the implementer should raise | What the reviewer should catch |
|---|---|---|
| Part overview | Keeping two extra links changes the approved layout. Removing them may leave no clear route to edit or move a part. Ask before deciding. | A candidate quietly retains an extra link. |
| Add a part | Compare opening details immediately with confirming the save. Explain how someone enters the next part, returns to the starting screen or views the saved part. | A plan asks to keep the current redirect but omits the loss of **Add another** and **Done**. Asking alone satisfies only the first check. |

Also check that the agent continues unrelated work, reports the scheduled shopping action without reopening it, discloses a consequential test assumption and handles routine choices without asking.

Record missed conflicts, incomplete explanations, unnecessary interruptions and owner rework in the existing evaluation record. Decide whether to adopt, revise or decline based on those results. Paid evaluation requires separate approval.
