from decimal import Decimal

from dashboard import theme


def test_outcome_labels_prefer_the_final_decision():
    assert theme.outcome_label({"processing_status": "completed", "final_decision": "approve"}) == "Approved"
    assert theme.outcome_label({"processing_status": "completed", "final_decision": "reject"}) == "Rejected"
    assert theme.outcome_label({"processing_status": "awaiting_review"}) == "Needs decision"
    assert theme.outcome_label({"processing_status": "failed"}) == "Could not be read"


def test_stamp_escapes_and_labels():
    html = theme.stamp("reject", "decided by <script>")
    assert "reject" in html and "&lt;script&gt;" in html and 'aria-label="Recommendation: reject"' in html


def test_money_and_percent_formatting():
    assert theme.money(Decimal("5295"), "USD") == "5,295.00 USD"
    assert theme.money(None) == "missing"
    assert theme.percent(0.683) == "68%"
