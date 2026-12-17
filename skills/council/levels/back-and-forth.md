# Back and forth

More than one round with the same guest, in the same conversation. Read [../SKILL.md](../SKILL.md) first; its rules apply here.

There are two forms. An **open back and forth** is for working something out together. A **review** asks the guest to attack something and say whether it holds. `SCRIPTS` is the `scripts` folder of this installed skill.

## When the user wants to watch

Start with `ask.py <seat> --host <host> --room <id> --back-and-forth --brief <file>`. Resume the same run for subsequent replies. Put one natural question or response in the first short paragraph, followed by a blank line and the full context. Ask the guest to lead with its answer in a couple of sentences, then give the evidence. The room shows both sides verbatim with long material expandable. Preserve a blind first opinion when requested.

Answer what the guest actually said. Say what changed your mind or which specific point you still dispute. Read `user_notes` after each round and check `ask.py --room <id> --notes` before the next dispatch. Close with a host message using `--say` that states the decision or remaining disagreement. Never invent a dispute to make a recording more interesting.

**Challenge this** lets the user ask for a single independent assessment at any point in Council Live. The reviewer sees selected public messages through the challenged claim. Give the reasoning behind your position and key constraints in the room. Weigh the answer when it arrives in `user_notes` and acknowledge it in the room. Keep the original pair, round limit and sign-off rules.

## How a next round works

The guest remembers the conversation, so the next brief is only the new message:

```
python SCRIPTS/ask.py --run-dir <the run folder> --brief <next message file>
```

This works only while the last round's `can_continue` was true. If it was false, or the runner warns that the guest may not remember earlier rounds, start a new run folder and put the needed history into the brief yourself.

Write each round's message so it stands on its own evidence:

- say what you accepted and changed, in a line each;
- for each point you reject, give the reason and the evidence (the file and line, the test output), not just "I disagree";
- ask the one or two questions that would change your mind.

Do not resend material it already has. Do not soften a rejection to keep the peace: the point of a second family is that it does not agree by default, and that only works if you do not either.

## Open back and forth

Use it when the user says "go back and forth with Gemini on this", "push back on that", "keep going until you two agree".

- **Cap: 3 rounds** unless the user sets one (`rounds=N`).
- **Tell the user one line per round**: what came back, what you are pushing on next.
- **It ends in one of three ways:**
  - you agree: report what changed along the way and the result;
  - the cap is hit: list each open point with both positions. Do not present it as settled;
  - the disagreement is about taste or scope: stop at once and bring it to the user. More rounds between two models do not settle a preference.

If the talk turns into making something ("have it make those now"), add `--write auto` on the next round. An API seat cannot take it: switch to `codex` or `claude` for the hand-off, with a full brief. The same conversation carries on with what it already knows. That is then a Hand-off: see [hand-off.md](hand-off.md) for where it may write and how you check the result.

## Review

Use it when the user says "have Codex tear this apart", "review this before we build".

**Which runner.** If the thing under review is a **plan file that code will be built from**, use the plan-bound review in [the Loop](loop.md), started at `mode=review`: its verdict is structured, checked, and tied to the exact plan text, so a later edit cannot ride on an old approval. For anything else (an idea, a design, a draft, a diff you want a quick read on), review through `ask.py` as below. That verdict is a convenience and is never called an approval.

**The brief (round 1)**

> You are reviewing `<what>` before `<what happens next>`. Be skeptical and specific: your job is to find what breaks, not to agree. Read `<path>` and whatever else you need under `<folder>`. Name concrete flaws: `<the kinds that matter here>`. For each, say where, what is wrong, how sure you are, and a one-line fix. Change no files. End with exactly one line: `VERDICT: APPROVED` if it is sound enough to go ahead, or `VERDICT: REVISE` if material problems remain.

**Each round**

1. Run it. Act on a verdict only when the round's `ok` is true. The script's `verdict` is filled only when the answer's last line is exactly the verdict; if it is empty, read the end of the answer yourself, and if there is still no clear verdict treat the round as `REVISE`. A failed round is not a verdict either way: report it and stop. If `warning` says the resumed conversation was not confirmed, the guest may have answered without the earlier rounds: do not take a verdict from that answer at all. Start a fresh review in a new run folder with the history in the brief.
2. `APPROVED`: go to the end. `REVISE`: decide what is worth acting on. You decide, and the reviewer advises. Make the changes, and keep a note of what you changed, what you rejected, and why.
3. Next round brief: "I revised it. Read it again at `<path>`. Check whether your earlier findings are answered and flag anything new. Same last line."

**Cap: 5 rounds** unless set otherwise. Taking every finding defeats the check as surely as ignoring them all: accept what holds, reject what does not, and say why either way.

**The end**

- *Approved:* tell the user what the review improved and how many rounds it took.
- *Cap hit without approval:* list each point the reviewer still holds and your answer to it. The user breaks the tie. A flagged disagreement is a real result; a false "approved" is not.

## Two guests (only when the user asks)

1. **Round 1:** both get the same brief at the same time, each in its own run folder, neither shown the other's answer.
2. **You revise** with what holds from both.
3. **Later rounds:** each re-reads the revised version, and this time each brief includes the other guest's open objections, so they can agree or argue with them.
4. **It ends** when both approve, or at the cap with the open points listed by guest. The cap covers the whole review, not each guest.

## Tie-break by another family

When a review with one guest is stuck at the cap on a **technical** point, a family that has not taken part can be asked once before the user decides. Inside the Loop you may do this yourself. Outside the Loop it is a second guest, so offer it in one line and wait for the user's yes. Send the two positions as "A" and "B" with no model names and no hint of which is yours, plus the evidence for each, and ask which holds and why. One call, read-only. Report its answer beside the two positions. It informs the user's decision and does not make it. Never use this for taste, scope or product questions.
