from my_project.database import (
    init_db,
    get_session,
    to_minor_units,
    format_money,
    upsert_equipment_item,
    soft_archive_equipment,
    upsert_policy,
)
from my_project.models import PriceAuditLog
from my_project.policy_rag import index_policy_text, query_policies

init_db()
db = get_session()

# 1. Insert 2 equipment items
item1 = upsert_equipment_item(db, "INV-5KW", "5kW Solar Inverter", to_minor_units(32000), to_minor_units(45000))
item2 = upsert_equipment_item(db, "SOL-099", "Legacy Panel 300W", to_minor_units(8000), to_minor_units(12000))
print("Inserted:", item1.item_code, format_money(item1.selling_price_minor))

# 2. Update 1 price (auto-creates an audit log entry)
upsert_equipment_item(db, "INV-5KW", "5kW Solar Inverter", to_minor_units(32000), to_minor_units(48000), reason="Steel cost rise")

# 3. Soft-archive 1 item
soft_archive_equipment(db, "SOL-099", reason="Discontinued model")

# 4. Insert a numeric policy rule
upsert_policy(db, "expiry_warning_days", "Day-25 Expiry Warning", 25, "Flag quotes on Day 25 of 30-day validity.")

# 5. Check audit log count
logs = db.query(PriceAuditLog).all()
print(f"Audit log entries recorded: {len(logs)}")

# 6. Test Local RAG (ChromaDB)
chunks = index_policy_text(
    "Commercial_Terms_2026.pdf",
    [
        {"page_number": 1, "text": "Free site delivery on all orders above ₹50,000. Standard dispatch takes 3 business days."},
        {"page_number": 2, "text": "Standard payment terms are 50% advance and 50% on dispatch. Net-45 requires director approval."},
    ],
)
print(f"Indexed {chunks} policy chunks.")
rag_hits = query_policies("Do you charge extra for delivery and is Net-45 available?", n_results=2)
for hit in rag_hits:
    print(f"RAG Hit [{hit['doc_name']} p.{hit['page_number']}]: {hit['text']}")