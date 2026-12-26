#!/usr/bin/env python3
"""Check handoffs between AI agents before the work gets lost.

Agents that message each other fail in boring ways. A task arrives with
no context, nobody is clearly the owner, two agents bounce the same
task back and forth, or one agent contacts another for the first time
with no approval on record.

This tool reads a JSON log of agent to agent messages and flags those
problems with plain rules. No model calls, no network, stdlib only.

Input format:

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
          "context": "Users land back on /login after SSO. Repro steps in issue 42.",
          "next_step": "Patch the callback handler and add a test",
          "deadline": "2026-12-27"
        }
      ]
    }

A bare list of messages also works. The agents and approved_contacts
fields are optional. Without approved_contacts, every first contact
between a pair needs an "approval": true field on that message, or a
type of "approval_request".

Usage:
    python3 handoff.py check messages.json
    python3 handoff.py check messages.json --json
    python3 handoff.py check messages.json --strict
    python3 handoff.py demo

Exit code is 1 when any error level finding exists. With --strict,
warnings also fail the check.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict

VAGUE_PHRASES = [
    "as discussed",
    "same as before",
    "you know what to do",
    "do the needful",
    "handle it",
    "take care of it",
    "the usual",
    "that thing",
    "fix it",
    "do it",
]

HANDOFF_TYPES = {"handoff", "task", "assign", "assignment", ""}
APPROVAL_TYPES = {"approval_request", "approval", "intro", "introduction"}


class Finding:
    def __init__(self, severity, code, message_id, text):
        self.severity = severity
        self.code = code
        self.message_id = message_id
        self.text = text

    def as_dict(self):
        return {
            "severity": self.severity,
            "code": self.code,
            "message_id": self.message_id,
            "text": self.text,
        }

    def __str__(self):
        where = self.message_id or "-"
        return f"[{self.severity}] {where} {self.code}: {self.text}"


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _pair(a, b):
    return frozenset((a, b))


def load_log(data):
    """Accept a dict with messages, or a bare list of messages."""
    if isinstance(data, list):
        return {"agents": [], "approved_contacts": [], "messages": data}
    if isinstance(data, dict):
        messages = data.get("messages")
        if not isinstance(messages, list):
            raise ValueError("input object needs a 'messages' list")
        return {
            "agents": data.get("agents") or [],
            "approved_contacts": data.get("approved_contacts") or [],
            "messages": messages,
        }
    raise ValueError("input must be a JSON object or a list of messages")


def check_log(log):
    agents = set(log["agents"])
    approved = set()
    for pair in log["approved_contacts"]:
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            approved.add(_pair(pair[0], pair[1]))

    messages = log["messages"]
    findings = []

    seen_ids = Counter()
    seen_bodies = {}
    contacted = set()
    task_path = defaultdict(list)  # task_id -> [(from, to, message_id)]

    for index, msg in enumerate(messages):
        if not isinstance(msg, dict):
            findings.append(Finding("error", "bad_message", None,
                                    f"message {index} is not an object"))
            continue

        mid = _text(msg.get("id")) or f"#{index}"
        sender = _text(msg.get("from"))
        receiver = _text(msg.get("to"))
        task_id = _text(msg.get("task_id"))
        mtype = _text(msg.get("type")).lower()
        owner = _text(msg.get("owner"))
        goal = _text(msg.get("goal"))
        context = _text(msg.get("context"))
        next_step = _text(msg.get("next_step"))
        body = _text(msg.get("body") or msg.get("message"))

        if _text(msg.get("id")):
            seen_ids[mid] += 1
            if seen_ids[mid] == 2:
                findings.append(Finding("error", "duplicate_id", mid,
                                        "two messages share this id"))

        if not sender or not receiver:
            findings.append(Finding("error", "missing_party", mid,
                                    "message needs both 'from' and 'to'"))
            continue
        if sender == receiver:
            findings.append(Finding("error", "self_handoff", mid,
                                    f"{sender} hands off to itself"))
        if agents:
            for who in (sender, receiver, owner):
                if who and who not in agents:
                    findings.append(Finding("warning", "unknown_agent", mid,
                                            f"'{who}' is not in the agents list"))

        if not task_id:
            findings.append(Finding("warning", "missing_task_id", mid,
                                    "no task_id, loops and ownership cannot be tracked"))
        else:
            task_path[task_id].append((sender, receiver, mid))

        # First contact between a pair needs approval on record.
        pair = _pair(sender, receiver)
        if sender != receiver and pair not in contacted:
            contacted.add(pair)
            has_approval = (
                pair in approved
                or msg.get("approval") is True
                or mtype in APPROVAL_TYPES
            )
            if not has_approval:
                findings.append(Finding(
                    "error", "first_contact_no_approval", mid,
                    f"first contact between {sender} and {receiver} has no "
                    "approval on record (add the pair to approved_contacts, "
                    "set approval: true, or send an approval_request first)"))

        if mtype in HANDOFF_TYPES:
            # Missing or vague context.
            combined = " ".join(part for part in (goal, context, body) if part)
            if not goal and not context and not body:
                findings.append(Finding(
                    "error", "missing_context", mid,
                    "handoff has no goal, context or body, the receiver "
                    "cannot tell what the task is"))
            else:
                lowered = combined.lower()
                vague = [p for p in VAGUE_PHRASES if p in lowered]
                if vague and len(combined) < 80:
                    findings.append(Finding(
                        "warning", "vague_context", mid,
                        f"context leans on '{vague[0]}' with almost no detail, "
                        "the receiver probably cannot act on it alone"))
                elif not context and not body:
                    findings.append(Finding(
                        "warning", "thin_context", mid,
                        "goal is set but there is no context, links, repro "
                        "steps or constraints for the receiver"))

            # Owner must be clear.
            if not owner:
                findings.append(Finding(
                    "error", "missing_owner", mid,
                    "no owner named, so nobody is clearly responsible "
                    "for finishing this task"))
            elif owner not in (sender, receiver):
                findings.append(Finding(
                    "warning", "owner_not_involved", mid,
                    f"owner is {owner}, who is neither sender nor receiver, "
                    "make sure they know they own it"))

            if not next_step:
                findings.append(Finding(
                    "warning", "missing_next_step", mid,
                    "no next_step, the receiver has to guess where to start"))
            if not _text(msg.get("deadline")):
                findings.append(Finding(
                    "warning", "missing_deadline", mid,
                    "no deadline, so this can sit forever without anyone noticing"))

        # Exact repeats usually mean a retry loop or a stuck agent.
        fingerprint = (sender, receiver, task_id, goal, context, body)
        if any(fingerprint[3:]):
            if fingerprint in seen_bodies:
                findings.append(Finding(
                    "warning", "duplicate_message", mid,
                    f"same handoff already sent as {seen_bodies[fingerprint]}"))
            else:
                seen_bodies[fingerprint] = mid

    findings.extend(_loop_findings(task_path))
    findings.extend(_orphan_findings(messages))
    return findings


def _loop_findings(task_path):
    """Flag tasks bouncing between agents instead of moving forward."""
    findings = []
    for task_id, hops in task_path.items():
        if len(hops) < 3:
            continue
        # Count direction flips between the same pair, e.g. A->B, B->A, A->B.
        flips = 0
        for prev, cur in zip(hops, hops[1:]):
            if prev[0] == cur[1] and prev[1] == cur[0]:
                flips += 1
        holders = [hops[0][0]] + [hop[1] for hop in hops]
        revisits = len(holders) - len(set(holders))
        if flips >= 2:
            findings.append(Finding(
                "error", "handoff_loop", hops[-1][2],
                f"task '{task_id}' bounced back and forth {flips} times "
                f"({' -> '.join(holders)}), someone needs to just own it"))
        elif revisits >= 2 and len(hops) >= 4:
            findings.append(Finding(
                "warning", "task_circling", hops[-1][2],
                f"task '{task_id}' keeps coming back to agents who already "
                f"had it ({' -> '.join(holders)})"))
    return findings


def _orphan_findings(messages):
    """A question as the last word on a task means it is probably stuck."""
    last_by_task = {}
    for index, msg in enumerate(messages):
        if not isinstance(msg, dict):
            continue
        task_id = _text(msg.get("task_id"))
        if task_id:
            last_by_task[task_id] = (index, msg)
    findings = []
    for task_id, (index, msg) in last_by_task.items():
        if _text(msg.get("type")).lower() in ("question", "blocked", "help"):
            mid = _text(msg.get("id")) or f"#{index}"
            findings.append(Finding(
                "warning", "unanswered_question", mid,
                f"task '{task_id}' ends with an unanswered "
                f"{_text(msg.get('type')).lower()} from {_text(msg.get('from'))} "
                f"to {_text(msg.get('to'))}"))
    return findings


def score(findings):
    """100 minus penalties. Errors cost more than warnings."""
    points = 100
    for finding in findings:
        points -= 15 if finding.severity == "error" else 5
    return max(points, 0)


def report(log, findings):
    errors = sum(1 for f in findings if f.severity == "error")
    warnings = len(findings) - errors
    lines = [
        f"Checked {len(log['messages'])} message(s): "
        f"{errors} error(s), {warnings} warning(s), score {score(findings)}/100"
    ]
    if findings:
        lines.extend(str(f) for f in findings)
    else:
        lines.append("Clean. Every handoff has context, an owner and approval.")
    return "\n".join(lines)


DEMO_BAD = {
    "agents": ["planner", "coder", "reviewer"],
    "approved_contacts": [["planner", "coder"]],
    "messages": [
        {"id": "m1", "from": "planner", "to": "coder", "task_id": "fix-login",
         "type": "handoff", "body": "fix it as discussed"},
        {"id": "m2", "from": "coder", "to": "planner", "task_id": "fix-login",
         "type": "handoff", "body": "not mine, handle it"},
        {"id": "m3", "from": "planner", "to": "coder", "task_id": "fix-login",
         "type": "handoff", "body": "same as before"},
        {"id": "m4", "from": "coder", "to": "reviewer", "task_id": "fix-login",
         "type": "handoff", "owner": "reviewer",
         "goal": "Review the login fix",
         "context": "Branch fix-login, tests in test_auth.py",
         "next_step": "Check the callback handler change",
         "deadline": "2026-12-27"},
    ],
}

DEMO_GOOD = {
    "agents": ["planner", "coder"],
    "approved_contacts": [["planner", "coder"]],
    "messages": [
        {"id": "m1", "from": "planner", "to": "coder", "task_id": "fix-login",
         "type": "handoff", "owner": "coder",
         "goal": "Fix the login redirect loop",
         "context": "Users land back on /login after SSO. Repro steps in issue 42.",
         "next_step": "Patch the callback handler and add a test",
         "deadline": "2026-12-27"},
    ],
}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="check a JSON message log")
    check.add_argument("path")
    check.add_argument("--json", action="store_true", help="machine readable output")
    check.add_argument("--strict", action="store_true",
                       help="warnings also fail the check")

    sub.add_parser("demo", help="run the built in bad and good examples")

    args = parser.parse_args(argv)

    if args.command == "demo":
        for name, sample in (("bad log", DEMO_BAD), ("good log", DEMO_GOOD)):
            log = load_log(sample)
            print(f"--- {name} ---")
            print(report(log, check_log(log)))
            print()
        return 0

    try:
        with open(args.path, encoding="utf-8") as handle:
            log = load_log(json.load(handle))
    except (OSError, ValueError) as exc:
        print(f"could not read {args.path}: {exc}", file=sys.stderr)
        return 2

    findings = check_log(log)
    if args.json:
        print(json.dumps({
            "score": score(findings),
            "errors": sum(1 for f in findings if f.severity == "error"),
            "warnings": sum(1 for f in findings if f.severity == "warning"),
            "findings": [f.as_dict() for f in findings],
        }, indent=2))
    else:
        print(report(log, findings))

    has_error = any(f.severity == "error" for f in findings)
    if has_error or (args.strict and findings):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
