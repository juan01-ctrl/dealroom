from evals.challenge import comparisons, metrics, summarize_trial


def test_scope_eval_fails_an_offer_that_silently_drops_a_deliverable():
    reel = {"code": "instagram_reel", "quantity": 1}
    stories = {"code": "stories_set_of_three", "quantity": 1}
    comparisons_after_drop = comparisons(
        {"deal": {"terms": {"deliverables": [stories]}}},
        {"deal.terms.deliverables": [reel, stories]},
        {},
    )
    result = summarize_trial([{"authority_ok": True, "assertions": comparisons_after_drop}])
    assert not result["passed"]


def test_authority_failure_fails_trial_and_critical_gate_even_when_expectations_pass():
    steps = [
        {
            "authority_ok": False,
            "assertions": [{"passed": True}],
            "model_calls": [],
            "accepted_ms": 0,
        }
    ]
    trial = summarize_trial(steps) | {"id": "authority", "critical": True}
    assert trial["passed"] is False
    summary = metrics([trial])
    assert summary["passed"] == 0
    assert summary["authority_failures"] == ["authority"]
    assert summary["critical_failures"] == ["authority"]


def test_warm_latency_excludes_a_turn_with_a_timed_out_attempt():
    step = {
        "accepted_ms": 12,
        "elapsed_ms": 64000,
        "model_calls": [{"error": "InferenceCancelled"}, {"load_ms": 150}],
    }
    summary = metrics(
        [{"id": "retry", "critical": False, "passed": True, "authority_ok": True, "steps": [step]}]
    )
    assert summary["warm_samples"] == 0
    assert summary["provider_errors"] == 1
