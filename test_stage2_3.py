from pathlib import Path
from my_project.email_connector import load_emails_csv
from my_project.ingestion import extract_pdf_text, load_catalog_spreadsheet, compute_fingerprint

# 1. Load 12 synthetic cases and verify deduplication fingerprints
cases = load_emails_csv(Path("sample_data/emails_12_cases.csv"))
print(f"Loaded {len(cases)} test cases.")

fps_run1 = {compute_fingerprint(c["client_email"], c["subject"], c["email_body"]) for c in cases}
fps_run2 = {compute_fingerprint(c["client_email"], c["subject"], c["email_body"]) for c in cases}
assert len(fps_run1) == 12 and fps_run1 == fps_run2, "Fingerprints must be unique and deterministic!"
print("Deduplication check passed: 12 unique fingerprints, 0 duplicates on re-run.")

# 2. Extract text from v2 Quote PDF & Policy PDF
v2_pdf = extract_pdf_text(Path("sample_data/Quote_v2_final.pdf"))
print(f"Extracted {v2_pdf['filename']} ({v2_pdf['page_count']} page): {v2_pdf['text'].splitlines()[0]}")

# 3. Parse catalog CSV without AI
catalog = load_catalog_spreadsheet(Path("sample_data/equipment_price_list.csv"))
print(f"Loaded {len(catalog)} catalog items via pandas.")