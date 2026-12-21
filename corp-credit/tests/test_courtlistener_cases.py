from corpcredit.sources.courtlistener_cases import classify_outcome


def oc(*texts):
    return classify_outcome([{"date": f"2025-01-{i + 1:02d}", "text": t} for i, t in enumerate(texts)])


def test_outcome_priority_and_dates():
    r = oc("Chapter 11 Voluntary Petition", "Order (I) Authorizing the Sale of Substantially All of the Debtors' Assets Free and Clear",
           "Order Converting Case from Chapter 11 to Chapter 7", "Chapter 7 Trustee's Report of No Distribution")
    assert r["outcome"] == "sale_363" and r["date"] == "2025-01-02" and set(r["seen"]) == {"sale_363", "converted_ch7", "no_distribution"}


def test_confirmation_with_apostrophes_and_amendments():
    assert oc("Findings of Fact, Conclusions of Law, and Order Confirming the Debtors' Second Amended Joint Chapter 11 Plan of Reorganization")["outcome"] == "plan_confirmed"


def test_dismissal_and_unknown():
    assert oc("Order Dismissing Chapter 11 Case")["outcome"] == "dismissed"
    assert oc("Receipt of filing fee", "BNC Certificate of Mailing")["outcome"] == "unknown"
