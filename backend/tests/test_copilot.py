from app.copilot import generate_copilot_guidance


def test_copilot_never_changes_deterministic_risk():
    low = generate_copilot_guidance(risk_score=10, risk_level="low", deviation_m=12.0, reasons=[])
    assert low["deterministic_risk_score"] == 10
    assert low["deterministic_risk_level"] == "low"
    assert low["decision_authority"] == "deterministic_rules_only"

    high = generate_copilot_guidance(
        risk_score=80,
        risk_level="high",
        deviation_m=460.0,
        reasons=["Large route-corridor deviation (>300m)"],
        question="Is this a scam?",
        solo_mode=True,
    )
    assert high["deterministic_risk_score"] == 80
    assert high["deterministic_risk_level"] == "high"
    assert "80/100" in high["summary"]
    assert "not proof of a scam" in high["summary"].lower()
