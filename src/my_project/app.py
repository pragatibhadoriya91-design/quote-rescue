import json
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
import streamlit as st

from my_project.database import (
    init_db,
    get_session,
    to_minor_units,
    format_money,
    upsert_equipment_item,
    soft_archive_equipment,
    upsert_policy,
)
from my_project.models import EquipmentCatalog, PricePolicy, PriceAuditLog, Quote, ReviewAction
from my_project.policy_rag import index_policy_file
from my_project.email_connector import fetch_gmail_quoterescue_emails, load_emails_csv, parse_eml_bytes
from my_project.ingestion import (
    compute_fingerprint,
    extract_pdf_text,
    load_catalog_spreadsheet,
    scrape_product_url,
    quote_exists,
)
from my_project.rules import evaluate_quote_rules
from my_project.agents_pipeline import analyze_and_draft_quote, import_catalog_from_text

st.set_page_config(page_title='Quote Rescue ("The Closer")', page_icon="💼", layout="wide")
init_db()

# ==========================================
# CUSTOM FINTECH CSS STYLING
# ==========================================
st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; padding-bottom: 2rem; }
    .hero-banner {
        background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%);
        padding: 1.4rem 1.8rem;
        border-radius: 12px;
        color: #FFFFFF;
        margin-bottom: 1.2rem;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
    }
    .hero-title { font-size: 1.75rem; font-weight: 700; margin: 0; letter-spacing: -0.02em; }
    .hero-sub { font-size: 0.92rem; color: #CBD5E1; margin-top: 0.35rem; margin-bottom: 0.7rem; }
    .hero-pill {
        display: inline-block;
        background: rgba(37, 99, 235, 0.25);
        border: 1px solid rgba(96, 165, 250, 0.4);
        color: #93C5FD;
        padding: 0.18rem 0.65rem;
        border-radius: 999px;
        font-size: 0.75rem;
        font-weight: 600;
        margin-right: 0.4rem;
    }
    div[data-testid="stMetric"] {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-top: 3px solid #2563EB;
        padding: 0.85rem 1rem;
        border-radius: 10px;
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
    }
    .status-badge {
        display: inline-block;
        padding: 0.25rem 0.75rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 700;
        letter-spacing: 0.01em;
    }
    .badge-expiring { background: #FEF3C7; color: #92400E; border: 1px solid #F59E0B; }
    .badge-discount { background: #FEE2E2; color: #991B1B; border: 1px solid #EF4444; }
    .badge-nudge { background: #DBEAFE; color: #1E40AF; border: 1px solid #3B82F6; }
    .badge-blocked { background: #450A0A; color: #FECACA; border: 1px solid #DC2626; }
    .badge-default { background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; }
</style>
""", unsafe_allow_html=True)


def status_badge_html(status: str) -> str:
    s = status.lower()
    if "expir" in s:
        cls = "badge-expiring"
    elif "discount" in s:
        cls = "badge-discount"
    elif "blocked" in s:
        cls = "badge-blocked"
    elif "nudge" in s or "response" in s:
        cls = "badge-nudge"
    else:
        cls = "badge-default"
    return f'<span class="status-badge {cls}">{status}</span>'


# ==========================================
# SIDEBAR: GUARDRAILS & SYSTEM STATUS
# ==========================================
db = get_session()
with st.sidebar:
    st.markdown("### 🛡️ Active Safety Guardrails")
    st.success("✓ Integer-Money Lock (Zero Floats)")
    st.success("✓ Human Gate #1 (Label Isolation)")
    st.success("✓ Prompt-Injection Input Shield")
    st.success("✓ Output Price & % Lock")
    st.success("✓ Human Gate #2 (Manual Approval)")
    st.divider()
    st.caption("Local RAG Store: `./local_policy_rag`")
    st.caption("SQLite Vault: `quote_rescue.db`")


# ==========================================
# HERO BANNER & 4 KPI CARDS
# ==========================================
st.markdown("""
<div class="hero-banner">
    <div class="hero-title">💼 Quote Rescue ("The Closer")</div>
    <div class="hero-sub">Founder-First Post-Quote Follow-Up Operations • Zero-Math AI • Evidence-Backed Drafts</div>
    <span class="hero-pill">SQLite Price Snapshots</span>
    <span class="hero-pill">ChromaDB Local RAG</span>
    <span class="hero-pill">Dual Human Checkpoints</span>
</div>
""", unsafe_allow_html=True)

pending_quotes_all = db.query(Quote).filter_by(review_state="pending_review").all()
pending_count = len(pending_quotes_all)
pipeline_value_minor = sum(q.locked_total_minor for q in pending_quotes_all)
approved_count = db.query(Quote).filter(Quote.review_state.in_(["approved", "edited"])).count()
catalog_count = db.query(EquipmentCatalog).filter_by(is_active=True).count()

col_m1, col_m2, col_m3, col_m4 = st.columns(4)
col_m1.metric("Pending Review (Gate #2)", pending_count)
col_m2.metric("Pipeline Value at Stake", format_money(pipeline_value_minor, "INR"))
col_m3.metric("Approved / Edited", approved_count)
col_m4.metric("Active Catalog Items", catalog_count)

tab1, tab2, tab3 = st.tabs([
    "1️⃣ Intake, Email Sync & Staging",
    "2️⃣ Business Ground (Gate #2)",
    "3️⃣ Equipment, Policies & Audit Log",
])


# ==========================================
# TAB 1: INTAKE, EMAIL SYNC & BULK STAGING
# ==========================================
with tab1:
    st.subheader("Human Gate #1: Isolated Quote & Email Intake")
    left_col, right_col = st.columns(2, gap="large")

    if "candidate_emails" not in st.session_state:
        st.session_state.candidate_emails = []
    if "staged_catalog_df" not in st.session_state:
        st.session_state.staged_catalog_df = None

    with left_col:
        with st.container(border=True):
            st.markdown("#### 📥 Path A: Gmail `QuoteRescue` Label or Demo")
            btn_col1, btn_col2 = st.columns(2)
            with btn_col1:
                if st.button("Load 12-Case Demo Dataset", use_container_width=True, type="primary"):
                    demo_path = Path("sample_data/emails_12_cases.csv")
                    if demo_path.exists():
                        st.session_state.candidate_emails = load_emails_csv(demo_path)
                        st.success(f"Loaded {len(st.session_state.candidate_emails)} candidate threads.")
                    else:
                        st.error("sample_data/emails_12_cases.csv not found.")
            with btn_col2:
                if st.button("Sync Gmail QuoteRescue", use_container_width=True):
                    try:
                        st.session_state.candidate_emails = fetch_gmail_quoterescue_emails(limit=20)
                        st.success(f"Fetched {len(st.session_state.candidate_emails)} emails.")
                    except Exception as exc:
                        st.error(str(exc))

            with st.expander("Outlook / Other Email? (1-Click Auto-Forward Hack)"):
                st.write(
                    "1. Create a Gmail label named `QuoteRescue` and a filter to auto-label quote threads.\n"
                    "2. In Outlook/Zoho, set a 1-click forwarding rule for quote threads to your dedicated Gmail intake address.\n"
                    "3. Personal inbox emails never enter Quote Rescue."
                )

    with right_col:
        with st.container(border=True):
            st.markdown("#### 📄 Path B: Upload Files or Product URL")
            uploaded_files = st.file_uploader(
                "Upload `.csv`, `.xlsx`, `.pdf`, or `.eml` files",
                type=["csv", "xlsx", "pdf", "eml"],
                accept_multiple_files=True,
            )
            product_url = st.text_input("Or paste a product/supplier web page URL:")

            u_col1, u_col2 = st.columns(2)
            with u_col1:
                if uploaded_files and st.button("Parse Uploaded Files", use_container_width=True):
                    for uf in uploaded_files:
                        ext = Path(uf.name).suffix.lower()
                        if ext == ".eml":
                            st.session_state.candidate_emails.append(parse_eml_bytes(uf.read(), uf.name))
                        elif ext == ".csv" and "email" in uf.name.lower():
                            st.session_state.candidate_emails.extend(load_emails_csv(uf))
                        elif ext in [".csv", ".xlsx"]:
                            st.session_state.staged_catalog_df = load_catalog_spreadsheet(uf, uf.name)
                            st.success(f"Staged catalog from {uf.name} below.")
                        elif ext == ".pdf":
                            pdf_info = extract_pdf_text(uf.read())
                            st.session_state.candidate_emails.append({
                                "source": uf.name,
                                "client_name": uf.name.replace(".pdf", ""),
                                "client_email": "unknown",
                                "subject": f"Uploaded Quote PDF: {uf.name}",
                                "issue_date": date.today().isoformat(),
                                "validity_days": 30,
                                "quoted_total": 0,
                                "email_body": pdf_info["text"],
                                "attachments": [],
                            })
            with u_col2:
                if product_url and st.button("Scrape URL to Catalog", use_container_width=True):
                    with st.spinner("Extracting product catalog via DataImporterAgent..."):
                        scraped = scrape_product_url(product_url)
                        if scraped:
                            rows = import_catalog_from_text(scraped)
                            st.session_state.staged_catalog_df = pd.DataFrame(rows)
                            st.success("Staged scraped items below.")
                        else:
                            st.warning("Could not extract readable text from that URL.")

    # HUMAN GATE #1: Pre-AI Email Checklist
    if st.session_state.candidate_emails:
        st.divider()
        st.markdown("### ✅ Human Gate #1: Uncheck Non-Business Emails Before AI Sees Them")
        gate1_rows = []
        for idx, item in enumerate(st.session_state.candidate_emails):
            subj_lower = item.get("subject", "").lower()
            is_likely_noise = any(w in subj_lower for w in ["newsletter", "lunch", "unsubscribe", "weekly"])
            gate1_rows.append({
                "Analyze?": not is_likely_noise,
                "Index": idx,
                "Client": item.get("client_name", "unknown"),
                "Subject": item.get("subject", ""),
                "Quoted Total": item.get("quoted_total", 0),
                "Snippet": item.get("email_body", "")[:100],
            })

        edited_gate1 = st.data_editor(
            pd.DataFrame(gate1_rows),
            column_config={"Analyze?": st.column_config.CheckboxColumn(required=True)},
            disabled=["Index", "Client", "Subject", "Quoted Total", "Snippet"],
            hide_index=True,
            use_container_width=True,
        )

        if st.button("🚀 Analyze Selected Quotes", type="primary"):
            selected_indices = edited_gate1[edited_gate1["Analyze?"]]["Index"].tolist()
            progress = st.progress(0)
            processed, skipped = 0, 0

            for step, idx in enumerate(selected_indices):
                rec = st.session_state.candidate_emails[idx]
                fp = compute_fingerprint(rec.get("client_email", ""), rec.get("subject", ""), rec.get("email_body", ""))

                if quote_exists(db, fp):
                    skipped += 1
                    progress.progress((step + 1) / max(len(selected_indices), 1))
                    continue

                pdf_text = ""
                source_hash = ""
                att_file = rec.get("attachment_file", "")
                if att_file and Path("sample_data", att_file).exists():
                    pdf_info = extract_pdf_text(Path("sample_data", att_file))
                    pdf_text = pdf_info["text"]
                    source_hash = pdf_info["file_hash"]
                elif rec.get("attachments"):
                    first_pdf = rec["attachments"][0]
                    pdf_info = extract_pdf_text(first_pdf["bytes"])
                    pdf_text = pdf_info["text"]
                    source_hash = pdf_info["file_hash"]

                prelim_rules = evaluate_quote_rules(
                    db,
                    issue_date_val=rec.get("issue_date"),
                    validity_days=rec.get("validity_days", 30),
                    quoted_total_minor=to_minor_units(rec.get("quoted_total", 0)),
                    quoted_items=[],
                )

                ai_res = analyze_and_draft_quote(rec, pdf_text=pdf_text, rule_context=prelim_rules)

                if ai_res["blocked"]:
                    quote_row = Quote(
                        quote_fingerprint=fp,
                        client_name=rec.get("client_name", "unknown"),
                        client_email=rec.get("client_email", "unknown"),
                        source_file_hash=source_hash,
                        items_json="[]",
                        locked_total_minor=to_minor_units(rec.get("quoted_total", 0)),
                        currency="INR",
                        issue_date=prelim_rules["issue_date"],
                        expiry_date=prelim_rules["expiry_date"],
                        status_bucket="Blocked (Prompt Injection)",
                        buyer_objection=ai_res["block_reason"],
                        evidence_json=json.dumps({"excerpt": rec.get("email_body", ""), "rag_hits": [], "requires_risk_ack": True}),
                        draft_message=ai_res["draft"],
                        review_state="pending_review",
                    )
                else:
                    ext = ai_res["extracted"]
                    items_list = [i.model_dump() for i in ext.quoted_items]
                    final_rules = evaluate_quote_rules(
                        db,
                        issue_date_val=ext.issue_date if ext.issue_date != "unknown" else rec.get("issue_date"),
                        validity_days=ext.validity_days or rec.get("validity_days", 30),
                        quoted_total_minor=ext.total_amount_minor,
                        quoted_items=items_list,
                        buyer_objection=ext.buyer_objection,
                        discount_requested_pct=ext.discount_requested_pct,
                    )
                    quote_row = Quote(
                        quote_fingerprint=fp,
                        client_name=ext.client_name if ext.client_name != "unknown" else rec.get("client_name", "unknown"),
                        client_email=ext.client_email if ext.client_email != "unknown" else rec.get("client_email", "unknown"),
                        source_file_hash=source_hash,
                        items_json=json.dumps(items_list),
                        locked_total_minor=ext.total_amount_minor,
                        currency=ext.currency,
                        issue_date=final_rules["issue_date"],
                        expiry_date=final_rules["expiry_date"],
                        status_bucket=final_rules["status_bucket"],
                        buyer_objection=ext.buyer_objection,
                        evidence_json=json.dumps({
                            "excerpt": ext.exact_excerpt,
                            "attachment": att_file or "Email Body",
                            "days_elapsed": final_rules["days_elapsed"],
                            "requires_risk_ack": final_rules["requires_risk_ack"],
                            "margin_notes": final_rules["margin_notes"],
                            "rag_hits": ai_res["rag_hits"],
                        }),
                        draft_message=ai_res["draft"],
                        review_state="pending_review",
                    )

                db.add(quote_row)
                db.commit()
                processed += 1
                progress.progress((step + 1) / max(len(selected_indices), 1))

            st.success(f"Analyzed {processed} new quotes ({skipped} duplicates skipped). Open Tab 2 to review!")
            st.rerun()

    # BULK CATALOG STAGING TABLE
    if st.session_state.staged_catalog_df is not None:
        st.divider()
        st.markdown("### 📦 Bulk Catalog Staging (Edit & Confirm Before Saving to SQLite)")
        edited_cat = st.data_editor(st.session_state.staged_catalog_df, num_rows="dynamic", use_container_width=True)
        if st.button("Confirm & Save Catalog to SQLite", type="primary"):
            saved = 0
            for _, row in edited_cat.iterrows():
                code = str(row.get("item_code", "")).strip()
                name = str(row.get("name", "")).strip()
                if not code or not name:
                    continue
                cost = to_minor_units(row.get("base_cost", row.get("base_cost_major", 0)))
                sell = to_minor_units(row.get("selling_price", row.get("selling_price_major", 0)))
                curr = str(row.get("currency", "INR")).strip() or "INR"
                upsert_equipment_item(db, code, name, cost, sell, curr, reason="Tab 1 bulk import")
                saved += 1
            st.session_state.staged_catalog_df = None
            st.success(f"Saved {saved} catalog items to SQLite!")
            st.rerun()


# ==========================================
# TAB 2: BUSINESS GROUND (HUMAN GATE #2)
# ==========================================
with tab2:
    top_t2_1, top_t2_2 = st.columns([3, 1])
    with top_t2_1:
        st.subheader("Human Gate #2: Business Ground Review Queue")
    with top_t2_2:
        briefing_mode = st.toggle("Daily Morning Briefing View", value=False)

    pending_quotes = db.query(Quote).filter_by(review_state="pending_review").order_by(Quote.id.asc()).all()

    if not pending_quotes:
        st.info("No quotes pending review. Load the 12-case demo or sync Gmail in Tab 1!")
    elif briefing_mode:
        brief_rows = [
            {
                "ID": q.id,
                "Client": q.client_name,
                "Locked Total": format_money(q.locked_total_minor, q.currency),
                "Status": q.status_bucket,
                "Expiry Date": str(q.expiry_date or "unknown"),
                "Objection / Note": q.buyer_objection,
            }
            for q in pending_quotes
        ]
        st.dataframe(pd.DataFrame(brief_rows), use_container_width=True, hide_index=True)
    else:
        for q in pending_quotes:
            evidence = json.loads(q.evidence_json or "{}")
            requires_ack = bool(evidence.get("requires_risk_ack", False))

            with st.container(border=True):
                hdr1, hdr2, hdr3 = st.columns([3, 2, 2])
                hdr1.markdown(f"#### {q.client_name}  \n`{q.client_email}`")
                hdr2.markdown(f"**Locked Quote**  \n### {format_money(q.locked_total_minor, q.currency)}")
                hdr3.markdown(f"**Status**  \n{status_badge_html(q.status_bucket)}", unsafe_allow_html=True)

                st.divider()
                ev_col, draft_col = st.columns([1, 1], gap="large")
                with ev_col:
                    st.markdown("**🔍 Evidence Card**")
                    st.write(f"- **Issue Date:** `{q.issue_date or 'unknown'}` | **Expiry:** `{q.expiry_date or 'unknown'}` ({evidence.get('days_elapsed', 0)} days elapsed)")
                    st.write(f"- **Source:** `{evidence.get('attachment', 'Email Body')}`")
                    st.write(f"- **Buyer Objection:** {q.buyer_objection}")
                    st.info(f"**Verbatim Excerpt:**\n\n{evidence.get('excerpt', '')}")

                    rag_hits = evidence.get("rag_hits", [])
                    if rag_hits:
                        st.markdown("**📚 Policy Citations (Local RAG):**")
                        for hit in rag_hits:
                            st.caption(f"• **[{hit['doc_name']} p.{hit['page_number']}]** {hit['text']}")

                with draft_col:
                    st.markdown("**✉️ Proposed Follow-Up Draft**")
                    edited_msg = st.text_area(
                        "Edit message before approving",
                        value=q.draft_message,
                        height=185,
                        key=f"draft_{q.id}",
                    )

                    ack_checked = True
                    if requires_ack:
                        ack_checked = st.checkbox(
                            "⚠️ I acknowledge this quote is expired / requires pricing or security review.",
                            key=f"ack_{q.id}",
                        )

                    b1, b2, b3, b4 = st.columns(4)
                    with b1:
                        if st.button("✅ Approve", key=f"app_{q.id}", disabled=not ack_checked, type="primary", use_container_width=True):
                            q.review_state = "approved"
                            q.draft_message = edited_msg
                            db.add(ReviewAction(
                                quote_id=q.id,
                                action_type="approved",
                                risk_acknowledged=ack_checked,
                                final_message=edited_msg,
                            ))
                            db.commit()
                            st.success(f"Approved quote for {q.client_name}!")
                            st.rerun()
                    with b2:
                        if st.button("✏️ Save Edit", key=f"edit_{q.id}", disabled=not ack_checked, use_container_width=True):
                            q.review_state = "edited"
                            q.draft_message = edited_msg
                            db.add(ReviewAction(
                                quote_id=q.id,
                                action_type="edited",
                                risk_acknowledged=ack_checked,
                                final_message=edited_msg,
                            ))
                            db.commit()
                            st.success("Saved edited draft!")
                            st.rerun()
                    with b3:
                        if st.button("💤 Snooze 3d", key=f"snz_{q.id}", use_container_width=True):
                            q.review_state = "snoozed"
                            db.add(ReviewAction(
                                quote_id=q.id,
                                action_type="snoozed",
                                risk_acknowledged=ack_checked,
                                snooze_until=date.today() + timedelta(days=3),
                            ))
                            db.commit()
                            st.rerun()
                    with b4:
                        if st.button("🗑️ Dismiss", key=f"del_{q.id}", use_container_width=True):
                            q.review_state = "dismissed"
                            db.add(ReviewAction(
                                quote_id=q.id,
                                action_type="dismissed",
                                risk_acknowledged=ack_checked,
                            ))
                            db.commit()
                            st.rerun()


# ==========================================
# TAB 3: EQUIPMENT, POLICIES & AUDIT LOG
# ==========================================
with tab3:
    st.subheader("Equipment Catalog, Company Policies & Immutable Audit Logs")

    t3_col1, t3_col2 = st.columns(2, gap="large")
    with t3_col1:
        with st.container(border=True):
            st.markdown("#### ➕ Add / Update Equipment Item")
            with st.form("add_equip_form"):
                i_code = st.text_input("Item Code (e.g. INV-5KW)")
                i_name = st.text_input("Item Name")
                i_cost = st.number_input("Base Cost (Major Units, e.g. 32000)", min_value=0.0, step=100.0)
                i_sell = st.number_input("Selling Price (Major Units, e.g. 45000)", min_value=0.0, step=100.0)
                i_reason = st.text_input("Reason for Change", value="Manual catalog entry")
                if st.form_submit_button("Save Item", type="primary"):
                    if i_code and i_name:
                        upsert_equipment_item(db, i_code, i_name, to_minor_units(i_cost), to_minor_units(i_sell), reason=i_reason)
                        st.success(f"Saved {i_code}.")
                        st.rerun()

            st.markdown("#### 🗄️ Soft-Archive Discontinued Item")
            arch_code = st.text_input("Item Code to Archive")
            if st.button("Archive Item (Soft Delete)"):
                res = soft_archive_equipment(db, arch_code, reason="Archived in Tab 3")
                if res:
                    st.warning(f"Archived {arch_code} (historical quotes stay intact).")
                    st.rerun()
                else:
                    st.error("Item code not found.")

    with t3_col2:
        with st.container(border=True):
            st.markdown("#### 📚 Upload Policy Document to Local RAG")
            pol_file = st.file_uploader("Upload Policy (.pdf, .md, .txt)", type=["pdf", "md", "txt"], key="pol_upload")
            if pol_file and st.button("Index Policy Document", type="primary"):
                tmp_path = Path("sample_data") / pol_file.name
                tmp_path.parent.mkdir(exist_ok=True)
                tmp_path.write_bytes(pol_file.read())
                count = index_policy_file(tmp_path)
                st.success(f"Indexed {count} policy chunks for {pol_file.name}!")

            st.markdown("#### ⚙️ Numeric Policy Rule")
            with st.form("policy_rule_form"):
                p_key = st.text_input("Policy Key", value="expiry_warning_days")
                p_name = st.text_input("Policy Name", value="Day-25 Expiry Warning")
                p_val = st.number_input("Numeric Value", value=25.0)
                p_desc = st.text_input("Rule Description", value="Flag quotes on Day 25 of 30-day validity.")
                if st.form_submit_button("Save Numeric Policy"):
                    upsert_policy(db, p_key, p_name, p_val, p_desc)
                    st.success("Policy updated!")
                    st.rerun()

    st.divider()
    st.markdown("#### 📋 Active Equipment Catalog")
    eq_rows = db.query(EquipmentCatalog).all()
    if eq_rows:
        st.dataframe(pd.DataFrame([
            {
                "Code": e.item_code,
                "Name": e.name,
                "Base Cost": format_money(e.base_cost_minor, e.currency),
                "Selling Price": format_money(e.selling_price_minor, e.currency),
                "Active": e.is_active,
            }
            for e in eq_rows
        ]), use_container_width=True, hide_index=True)

    log_col1, log_col2 = st.columns(2, gap="large")
    with log_col1:
        st.markdown("#### 🔒 Immutable `price_audit_log`")
        p_logs = db.query(PriceAuditLog).order_by(PriceAuditLog.id.desc()).limit(25).all()
        if p_logs:
            st.dataframe(pd.DataFrame([
                {"Entity": l.entity_type, "Field": l.field_changed, "Old": l.old_value, "New": l.new_value, "Reason": l.reason, "At": str(l.changed_at)[:19]}
                for l in p_logs
            ]), use_container_width=True, hide_index=True)
    with log_col2:
        st.markdown("#### 🔒 Immutable `review_actions` (Gate #2 Ledger)")
        r_logs = db.query(ReviewAction).order_by(ReviewAction.id.desc()).limit(25).all()
        if r_logs:
            st.dataframe(pd.DataFrame([
                {"Quote ID": r.quote_id, "Action": r.action_type, "Risk Ack": r.risk_acknowledged, "At": str(r.acted_at)[:19]}
                for r in r_logs
            ]), use_container_width=True, hide_index=True)