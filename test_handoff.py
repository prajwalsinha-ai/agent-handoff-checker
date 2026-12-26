import json

from handoff import DEMO_BAD, DEMO_GOOD, check_log, load_log, main, score


def codes(findings):
    return [f.code for f in findings]


def good_message(**overrides):
    msg = {
        "id": "m1", "from": "planner", "to": "coder", "task_id": "t1",
        "type": "handoff", "owner": "coder",
        "goal": "Fix the login redirect loop",
        "context": "Users land back on /login after SSO, repro in issue 42.",
        "next_step": "Patch the callback handler",
        "deadline": "2026-12-27",
    }
    msg.update(overrides)
    return msg


def log(messages, approved=(("planner", "coder"),)):
    return load_log({
        "agents": ["planner", "coder", "reviewer"],
        "approved_contacts": [list(pair) for pair in approved],
        "messages": messages,
    })


def test_good_handoff_is_clean():
    assert check_log(log([good_message()])) == []


def test_demo_good_is_clean_and_demo_bad_is_not():
    assert check_log(load_log(DEMO_GOOD)) == []
    found = codes(check_log(load_log(DEMO_BAD)))
    assert "handoff_loop" in found
    assert "first_contact_no_approval" in found
    assert "missing_owner" in found


def test_missing_context():
    msg = good_message(goal="", context="")
    assert "missing_context" in codes(check_log(log([msg])))


def test_vague_context():
    msg = good_message(goal="", context="fix it as discussed")
    assert "vague_context" in codes(check_log(log([msg])))


def test_thin_context_goal_only():
    msg = good_message(context="")
    assert "thin_context" in codes(check_log(log([msg])))


def test_missing_owner():
    msg = good_message(owner="")
    assert "missing_owner" in codes(check_log(log([msg])))


def test_owner_not_involved():
    msg = good_message(owner="reviewer")
    assert "owner_not_involved" in codes(check_log(log([msg])))


def test_missing_next_step_and_deadline():
    msg = good_message(next_step="", deadline="")
    found = codes(check_log(log([msg])))
    assert "missing_next_step" in found
    assert "missing_deadline" in found


def test_first_contact_needs_approval():
    msg = good_message(to="reviewer", owner="reviewer")
    assert "first_contact_no_approval" in codes(check_log(log([msg])))


def test_first_contact_ok_with_approval_flag():
    msg = good_message(to="reviewer", owner="reviewer", approval=True)
    assert "first_contact_no_approval" not in codes(check_log(log([msg])))


def test_first_contact_ok_with_approval_request():
    intro = {"id": "m0", "from": "planner", "to": "reviewer",
             "task_id": "t1", "type": "approval_request"}
    msg = good_message(id="m2", to="reviewer", owner="reviewer")
    assert "first_contact_no_approval" not in codes(check_log(log([intro, msg])))


def test_approved_pair_only_checked_once():
    first = good_message()
    second = good_message(id="m2", **{"from": "coder", "to": "planner",
                                      "owner": "planner"})
    assert "first_contact_no_approval" not in codes(check_log(log([first, second])))


def test_handoff_loop_bouncing():
    msgs = [
        good_message(id="m1"),
        good_message(id="m2", **{"from": "coder", "to": "planner",
                                 "owner": "planner"}),
        good_message(id="m3"),
    ]
    assert "handoff_loop" in codes(check_log(log(msgs)))


def test_normal_chain_is_not_a_loop():
    msgs = [
        good_message(id="m1"),
        good_message(id="m2", **{"from": "coder", "to": "reviewer",
                                 "owner": "reviewer"}),
    ]
    found = codes(check_log(log(msgs, approved=(("planner", "coder"),
                                                  ("coder", "reviewer")))))
    assert "handoff_loop" not in found
    assert "task_circling" not in found


def test_self_handoff_and_duplicate_id():
    msg = good_message(to="planner", owner="planner")
    found = codes(check_log(log([msg, dict(msg)])))
    assert "self_handoff" in found
    assert "duplicate_id" in found


def test_duplicate_message():
    found = codes(check_log(log([good_message(), good_message(id="m2")])))
    assert "duplicate_message" in found


def test_unanswered_question_at_end():
    question = {"id": "m2", "from": "coder", "to": "planner",
                "task_id": "t1", "type": "question", "body": "Which branch?"}
    assert "unanswered_question" in codes(check_log(log([good_message(), question])))


def test_bare_list_input():
    findings = check_log(load_log([good_message(approval=True)]))
    assert findings == []


def test_score_drops_with_findings():
    assert score([]) == 100
    bad = check_log(log([good_message(owner="", context="", goal="")]))
    assert score(bad) < 100


def test_cli_exit_codes(tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"approved_contacts": [["planner", "coder"]],
                                "messages": [good_message()]}))
    assert main(["check", str(good)]) == 0

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(DEMO_BAD))
    assert main(["check", str(bad)]) == 1
    assert main(["check", str(bad), "--json"]) == 1
    assert main(["check", str(tmp_path / "missing.json")]) == 2


def test_cli_strict_fails_on_warning(tmp_path):
    path = tmp_path / "warn.json"
    path.write_text(json.dumps({
        "approved_contacts": [["planner", "coder"]],
        "messages": [good_message(deadline="")],
    }))
    assert main(["check", str(path)]) == 0
    assert main(["check", str(path), "--strict"]) == 1
