---
name: plan-interview
description: Question the owner before planning or building from a short request. Use when the request leaves decisions open, starts something new, or the owner asks to be questioned first.
---
# Plan interview

Goal: show the owner what you took from the project's documents and settle what only the owner can decide, in one exchange the owner can answer in a minute.

## 1. Look first
Read the request, the project profile, and the code, tests and documents the change touches. Never ask what the repository already answers.

## 2. Find the open points
Go through the request once and note each point the repository does not settle:
- What the owner sees or gets when it works: the exact thing, its name, direction, order, units.
- Input at the edges: empty, missing, repeated, too large.
- What happens when it fails or is interrupted part-way.
- What must stay as it is: behaviour, data, interfaces, permissions.
- Limits, defaults and priorities. Never invent one.
- Anything about the real environment you inferred and could not run.

## 3. Say what you read
Start your reply with `From what I read:` and at most five lines, one for each document or file that shapes this change:

    - <file>: <what it says that matters here>, so <what you will do because of it>.

Write each line from the file as you opened it for this request, not from memory. Name any document this change touches that you did not open.

## 4. Ask once, then stop
After those lines, write the questions out in your reply itself, even if you also record them in a file. At most seven, the most consequential first, each one line and answerable in a few words, each with the answer you would choose:

    1. <question>? I'd go with: <answer>, because <reason>.

Then `Unless you say otherwise I'll assume:` with at most five smaller points.
Then `I could not check:` with the smallest command the owner can run for each.
End with: `Reply with the numbers you want changed. "Go" accepts the rest.`

## 5. After the reply
Treat each answer as a decision. If the owner corrects a line of what you read, open that file again and say what changes. Ask again only if an answer opens a new decision that changes behaviour, and then only that question. Say in two lines what you will build, then plan or build as asked. In your final reply, list any point you assumed because nobody answered it.

Never ask about file names, internal structure or anything the owner would not notice.
