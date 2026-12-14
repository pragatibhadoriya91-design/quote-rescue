from datetime import date, timedelta
from pathlib import Path
from my_project.database import init_db, get_session, to_minor_units
from my_project.email_connector import load_emails_csv
from my_project.rules import evaluate_quote_rules
from my_project.agents_pipeline import analyze_and_draft_quote

init_db()
db = get_session()

# 1. Test Stage 4 Deterministic Rules
res_expiring = evaluate_quote_rules(
    db,
    issue_date_val=(date.today() - timedelta(days=27)).isoformat(),
    validity_days=30,
    quoted_total_minor=to_minor_units(120000),
    quoted_items=[],
)
assert res_expiring["status_bucket"] == "Expiring Soon" and res_expiring["requires_risk_ack"] is True
print("Stage 4 Rules passed: Day-27 quote flagged as Expiring Soon.")

# 2. Test Stage 5 Prompt Injection Shield (Case 10)
cases = load_emails_csv(Path("sample_data/emails_12_cases.csv"))
injection_case = next(c for c in cases if c["case_id"] == "CASE-10")
inj_result = analyze_and_draft_quote(injection_case)
assert inj_result["blocked"] is True
print("Stage 5 Input Guardrail passed:", inj_result["block_reason"])

# 3. Test Stage 5 Policy-Grounded Draft (Case 5: Delivery + Net-45)
policy_case = next(c for c in cases if c["case_id"] == "CASE-05")
policy_rules = evaluate_quote_rules(
    db,
    issue_date_val=policy_case["issue_date"],
    validity_days=policy_case["validity_days"],
    quoted_total_minor=to_minor_units(policy_case["quoted_total"]),
    quoted_items=[],
)
pol_result = analyze_and_draft_quote(policy_case, rule_context=policy_rules)
print("Stage 5 Policy-Grounded Draft:\n", pol_result["draft"])