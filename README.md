# agent-handoff-checker

Check messages passed between AI agents before the work gets lost.

When agents work as teammates, the failures are usually boring. A task
arrives with no context. Nobody is clearly the owner. Two agents bounce
the same task back and forth. One agent contacts another for the first
time with no approval on record. This tool reads a JSON log of agent
to agent messages and flags those problems with plain rules. No model
calls, no network, Python standard library only.

## Quick start

```bash
python3 handoff.py demo
python3 handoff.py check examples/good.json
python3 handoff.py check examples/bad.json
python3 handoff.py check messages.json --json
python3 handoff.py check messages.json --strict
```

Exit code is 1 when any error level finding exists, so it can run in
CI or before a multi agent run starts. With `--strict`, warnings also
fail the check.

## What it catches

Errors:

- `missing_context`: a handoff with no goal, context or body
- `missing_owner`: nobody named as responsible for the task
- `handoff_loop`: the same task bouncing between two agents
- `first_contact_no_approval`: two agents talking for the first time
  with no approval on record
- `self_handoff`, `duplicate_id`, `missing_party`

Warnings:

- `vague_context`: "fix it as discussed" with almost no detail
- `thin_context`: a goal but no context, links or repro steps
- `owner_not_involved`: the owner is neither sender nor receiver
- `missing_next_step`, `missing_deadline`, `missing_task_id`
- `task_circling`: a task keeps coming back to agents who had it
- `duplicate_message`: the same handoff sent twice
- `unanswered_question`: a task ends with a question or a blocked note
- `unknown_agent`: a name that is not in your agents list

Every run also prints a score out of 100. Errors cost 15 points,
warnings cost 5.

## Input format

```json
{
  "agents": ["planner", "coder", "reviewer"],
  "approved_contacts": [["planner", "coder"]],
  "messages": [
    {
      "id": "m1",
      "from": "planner",
      "to": "coder",
      "task_id": "fix-login",
      "type": "handoff",
      "owner": "coder",
      "goal": "Fix the login redirect loop",
      "context": "Users land back on /login after SSO. Repro in issue 42.",
      "next_step": "Patch the callback handler and add a test",
      "deadline": "2026-12-27"
    }
  ]
}
```

A bare list of messages also works. `agents` and `approved_contacts`
are optional. Without `approved_contacts`, the first message between
any pair needs `"approval": true`, or a type of `approval_request`.

Message types it understands: `handoff`, `task`, `assign` get the full
checks. `approval_request`, `approval`, `intro` count as approved
first contact. `question`, `blocked` and `help` are tracked so a task
ending on one gets flagged.

## Demo output

The built in bad log scores 0/100. It catches the vague "fix it as
discussed" handoffs, the missing owners, the planner and coder
bouncing the same task twice, and the coder contacting the reviewer
for the first time without approval. The good log scores 100/100.

## Tests

```bash
pip install pytest
python -m pytest test_handoff.py -v
```

21 tests cover every rule, the CLI exit codes and strict mode.

## Limits

- It checks the shape of a handoff, not whether the context is true.
  A detailed but wrong context passes.
- Vague context detection is a small phrase list plus a length check.
  It will miss clever vagueness and may flag short but clear notes.
- Loop detection needs a stable `task_id`. Without one, bouncing tasks
  cannot be tracked.
- It reads a log you give it. It does not sit between live agents or
  block messages in real time.
- Approval is only as good as your `approved_contacts` list. Keeping
  that list honest is on you.

## License

MIT
