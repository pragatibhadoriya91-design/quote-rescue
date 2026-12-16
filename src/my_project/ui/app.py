"""Streamlit UI for Quote Rescue - Human-in-the-Loop AI Assistant.

Three-tab interface:
1. Review Queue - Email threads awaiting human review
2. Rule Engine Results - Business rule analysis with dual checkpoints  
3. Actions & Confirmation - Final approval before email replies

Dual Human Checkpoints:
- CP1: Extractor outputs → Human validates price/policy before AI drafting
- CP2: Drafted reply → Human approves before sending via Gmail SMTP
"""

import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
import os
import json
from pathlib import Path


# Import project modules - use SQLAlchemy session infrastructure from db.py
from my_project.db.models import Product, Quote, ReviewLog
from my_project.db.db import get_session, upsert_product, archive_product
from my_project.core.rules import (
    calculate_days_elapsed,
    check_expiration_warning,
    get_expiration_status_bucket,
    run_all_business_rules,
)
from my_project.schemas.schemas import ExtractedQuote, ReplyRequest


# Configure page
st.set_page_config(
    page_title="Quote Rescue - The Closer",
    page_icon="🎯",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Custom CSS for professional look
st.markdown("""
<style>
    .main-header { font-size: 2rem; font-weight: bold; color: #1f77b4; }
    .subheader { font-size: 1.5rem; font-weight: 600; color: #333; margin-bottom: 1rem; }
    .status-badge-valid { background-color: #d4edda; color: #155724; padding: 5px 10px; border-radius: 5px; font-weight: bold; }
    .status-badge-expiring { background-color: #fff3cd; color: #856404; padding: 5px 10px; border-radius: 5px; font-weight: bold; }
    .status-badge-expired { background-color: #f8d7da; color: #721c24; padding: 5px 10px; border-radius: 5px; font-weight: bold; }
    .checkpoint-box { background-color: #e3f2fd; border-left: 4px solid #2196f3; padding: 1rem; margin: 1rem 0; border-radius: 0 5px 5px 0; }
</style>
""", unsafe_allow_html=True)


def load_pending_quotes() -> List[Dict[str, Any]]:
    """Load quotes awaiting human review (status not in ['approved', 'sent'])."""
    try:
        session = get_session()
        
        # Query pending quotes using SQLAlchemy
        from sqlalchemy import or_
        from datetime import date
        
        today = date.today()
        
        query = session.query(Quote).filter(
            (Quote.review_state == "pending") |
            ((Quote.review_state == "snoozed") & (Quote.snooze_until <= today))
        )
        
        quotes = []
        for quote in query.order_by(Quote.issue_date.desc()).all():
            quotes.append({
                "id": quote.id,
                "thread_id": quote.thread_id,
                "client_name": quote.client_name,
                "client_email": quote.client_email,
                "item_code": quote.item_code,
                "locked_price_minor": quote.locked_price_minor,
                "currency": quote.currency,
                "issue_date": str(quote.issue_date) if quote.issue_date else None,
                "expiry_date": str(quote.expiry_date) if quote.expiry_date else None,
                "status_bucket": quote.status_bucket,
                "extracted_evidence": quote.extracted_evidence or "",
                "matched_policies": quote.matched_policies or "",
                "draft_followup": quote.draft_followup or "",
                "created_at": str(quote.created_at) if quote.created_at else None,
                "updated_at": str(quote.updated_at) if quote.updated_at else None,
            })
        
        return quotes
    
    except Exception as e:
        st.error(f"Error loading quotes: {e}")
        return []
    
    finally:
        close_session()


def load_products() -> List[Dict[str, Any]]:
    """Load all products from database using SQLAlchemy."""
    try:
        session = get_session()
        
        products = []
        for product in session.query(Product).all():
            products.append({
                "id": product.id,
                "item_code": product.item_code,
                "name": product.name,
                "base_cost_minor": product.base_cost_minor,
                "selling_price_minor": product.selling_price_minor,
                "currency": product.currency,
                "default_validity_days": product.default_validity_days,
            })
        
        return products
    
    except Exception as e:
        st.error(f"Error loading products: {e}")
        return []
    
    finally:
        close_session()


def update_quote_status(thread_id: str, status: str) -> bool:
    """Update quote review state in database using SQLAlchemy."""
    try:
        session = get_session()
        
        # Map UI status to review_state
        valid_states = {"pending", "approved", "snoozed", "deleted"}
        if status not in valid_states:
            st.error(f"Invalid status. Must be one of {valid_states}")
            return False
        
        quote = session.query(Quote).filter_by(thread_id=thread_id).first()
        
        if not quote:
            st.error(f"Quote with thread_id {thread_id} not found")
            return False
        
        old_state = quote.review_state
        quote.review_state = status
        
        # Log the action using existing log_review_action function from db.py
        from my_project.db.db import log_review_action as db_log_review_action
        db_log_review_action(
            session, "quote", thread_id, f"status_changed: {old_state} -> {status}",
            old_value=None,
            new_value=""
        )
        
        session.flush()
        return True
    
    except Exception as e:
        st.error(f"Error updating quote status: {e}")
        return False


def log_review_action(thread_id: str, action: str, reviewer_notes: Optional[str] = None):
    """Log review action to database using SQLAlchemy."""
    try:
        session = get_session()
        
        from my_project.db.db import log_review_action as db_log_review_action
        
        # Extract client_name for logging context
        quote = session.query(Quote).filter_by(thread_id=thread_id).first()
        client_name = quote.client_name if quote else "Unknown"
        
        db_log_review_action(
            session, "quote", thread_id, action,
            old_value=None,
            new_value=reviewer_notes or ""
        )
        
        return True
    
    except Exception as e:
        st.error(f"Error logging review action: {e}")
        return False


# Initialize session state
if "reviewed_quotes" not in st.session_state:
    st.session_state.reviewed_quotes = set()

if "approved_drafts" not in st.session_state:
    st.session_state.approved_drafts = {}


def close_session():
    """Close and rollback the database session."""
    try:
        session = get_session()
        session.close()
    except Exception as e:
        st.error(f"Error closing session: {e}")


def main():
    """Main application."""
    # Header
    st.markdown('<div class="main-header">🎯 Quote Rescue - The Closer</div>', unsafe_allow_html=True)
    st.markdown("Human-in-the-Loop AI Assistant for Early-Stage Founders")
    
    # Sidebar with navigation and stats
    with st.sidebar:
        st.header("Navigation")
        
        tab1 = st.radio(
            "Select Tab",
            ["Review Queue", "Rule Engine Results", "Actions & Confirmation"],
            horizontal=True,
            key="nav_tab"
        )
        
        # Stats
        stats = get_stats()
        st.metric("Total Quotes", stats["total"])
        st.metric("Pending Review", stats["pending"])
        st.metric("Approved Today", stats["approved_today"])
        
        st.markdown("---")
        st.markdown("**Dual Human Checkpoints**:")
        st.info("""
        **CP1**: Extractor outputs → Validate price/policy before drafting  
        **CP2**: Drafted reply → Approve before sending via Gmail SMTP
        """)
    
    # Main content area based on selected tab
    if tab1 == "Review Queue":
        show_review_queue()
    elif tab1 == "Rule Engine Results":
        show_rule_engine_results()
    else:
        show_actions_confirmation()


def get_stats():
    """Get application statistics using SQLAlchemy."""
    try:
        session = get_session()
        
        from sqlalchemy import func, extract
        
        # Total quotes
        total = session.query(func.count(Quote.id)).scalar() or 0
        
        # Pending review (not approved or snoozed)
        today = datetime.now().date()
        pending = session.query(Quote).filter(
            ((Quote.review_state == "pending") | 
             ((Quote.review_state == "snoozed") & (Quote.snooze_until <= today)))
        ).count()
        
        # Approved today - count review_logs with 'Approved' in action
        approved_today = session.query(func.count(ReviewLog.id)).filter(
            ReviewLog.action.like('%Approved%'),
            extract('date', ReviewLog.timestamp) == today
        ).scalar() or 0
        
        return {
            "total": total,
            "pending": pending,
            "approved_today": approved_today,
        }
    
    except Exception as e:
        st.error(f"Error calculating stats: {e}")
        return {"total": 0, "pending": 0, "approved_today": 0}


def show_review_queue():
    """Display Tab 1: Review Queue."""
    st.header("📋 Review Queue")
    st.markdown("Email threads awaiting human review. Validate extracted data before proceeding.")
    
    quotes = load_pending_quotes()
    
    if not quotes:
        st.success("✅ No pending reviews. All quotes have been processed!")
        return
    
    # Display summary table
    df = pd.DataFrame(quotes)
    
    # Format dates - handle string dates from SQLAlchemy
    def parse_date(val):
        if val is None or pd.isna(val):
            return ""
        try:
            return pd.to_datetime(val).strftime("%Y-%m-%d")
        except:
            return str(val)
    
    df["issue_date"] = df["issue_date"].apply(parse_date)
    df["expiry_date"] = df["expiry_date"].apply(parse_date)
    df["created_at"] = df["created_at"].apply(lambda x: "" if pd.isna(x) else str(x))
    
    # Format status badge
    def format_status_bucket(val):
        if val == "Valid":
            return f'<span class="status-badge-valid">{val}</span>'
        elif val in ["Expiring Soon", "expiring_soon"]:
            return f'<span class="status-badge-expiring">{val}</span>'
        else:
            return f'<span class="status-badge-expired">{val}</span>'
    
    df["status_bucket"] = df["status_bucket"].apply(format_status_bucket)
    
    st.dataframe(
        df[["thread_id", "client_name", "item_code", "locked_price_minor", "currency", 
             "issue_date", "expiry_date", "status_bucket"]],
        use_container_width=True,
        hide_index=True
    )
    
    # Detail view for each quote
    st.markdown("---")
    st.subheader("Quote Details & Validation")
    
    col1, col2 = st.columns([3, 1])
    
    with col1:
        selected_thread_id = st.selectbox(
            "Select Quote",
            [q["thread_id"] for q in quotes],
            key="selected_quote_review"
        )
        
        if selected_thread_id:
            quote = next((q for q in quotes if q["thread_id"] == selected_thread_id), None)
            
            if quote:
                show_quote_detail(quote, "review")


def show_rule_engine_results():
    """Display Tab 2: Rule Engine Results."""
    st.header("⚙️ Rule Engine Results")
    st.markdown("Business rule analysis with dual checkpoint validation.")
    
    quotes = load_pending_quotes()
    
    if not quotes:
        st.success("✅ No pending quotes for rule analysis.")
        return
    
    # Process each quote through business rules
    results = []
    for quote in quotes:
        result = run_all_business_rules({
            "quote_date": quote["issue_date"],
            "validity_days": 30,
            "quoted_price_minor": quote["locked_price_minor"],
            "currency": quote.get("currency", ""),
        })
        
        results.append({
            **quote,
            "rule_results": result,
        })
    
    if not results:
        st.info("No rule engine results available.")
        return
    
    # Display results table
    df = pd.DataFrame(results)
    
    # Format status bucket
    def format_status_bucket(val):
        if val == "Valid":
            return f'<span class="status-badge-valid">{val}</span>'
        elif val in ["Expiring Soon", "expiring_soon"]:
            return f'<span class="status-badge-expiring">{val}</span>'
        else:
            return f'<span class="status-badge-expired">{val}</span>'
    
    df["status_bucket"] = df["status_bucket"].apply(format_status_bucket)
    
    st.dataframe(
        df[["thread_id", "client_name", "item_code", "locked_price_minor", 
             "issue_date", "expiry_date", "status_bucket"]],
        use_container_width=True,
        hide_index=True
    )
    
    # Detail view with rule breakdown
    st.markdown("---")
    st.subheader("Rule Analysis & Dual Checkpoint CP1")
    
    col1, col2 = st.columns([3, 1])
    
    with col1:
        selected_thread_id = st.selectbox(
            "Select Quote",
            [q["thread_id"] for q in results],
            key="selected_quote_rules"
        )
        
        if selected_thread_id:
            quote_result = next((r for r in results if r["thread_id"] == selected_thread_id), None)
            
            if quote_result and "rule_results" in quote_result:
                show_rule_detail(quote_result, "rules")


def show_actions_confirmation():
    """Display Tab 3: Actions & Confirmation."""
    st.header("✉️ Actions & Confirmation")
    st.markdown("Final approval before sending email replies via Gmail SMTP.")
    
    # Load approved drafts from session state
    approved_drafts = list(st.session_state.approved_drafts.items())
    
    if not approved_drafts:
        st.info("No approved drafts awaiting final confirmation.")
        
        st.markdown("---")
        st.subheader("Approve Draft for Final Review")
        
        quotes = load_pending_quotes()
        
        if not quotes:
            st.success("✅ All quotes processed. No actions needed.")
            return
        
        col1, col2 = st.columns([3, 1])
        
        with col1:
            selected_thread_id = st.selectbox(
                "Select Quote",
                [q["thread_id"] for q in quotes],
                key="selected_quote_actions"
            )
            
            if selected_thread_id:
                quote = next((q for q in quotes if q["thread_id"] == selected_thread_id), None)
                
                if quote and quote.get("draft_followup"):
                    st.subheader(f"Quote #{quote['id']} - {quote['client_name']}")
                    
                    col1, col2 = st.columns(2)
                    
                    with col1:
                        st.markdown("**Extracted Data**:")
                        st.json({
                            "thread_id": quote["thread_id"],
                            "item_code": quote["item_code"],
                            "locked_price_minor": quote["locked_price_minor"],
                            "currency": quote.get("currency", ""),
                        })
                    
                    with col2:
                        st.markdown("**Policy Matches**:")
                        if quote.get("matched_policies"):
                            st.info(quote["matched_policies"])
                        else:
                            st.write("No policy matches found.")
                    
                    st.markdown("---")
                    
                    # Drafting checkpoint CP1
                    st.header("📝 Checkpoint 1: Validate Extractor Output")
                    
                    col_validate, col_approve = st.columns(2)
                    
                    with col_validate:
                        validate_price = st.checkbox(
                            "✅ Price matches catalog",
                            key=f"validate_{quote['id']}"
                        )
                        
                        has_policy_violation = st.checkbox(
                            "⚠️ Policy violation detected",
                            key=f"policy_{quote['id']}"
                        )
                    
                    with col_approve:
                        if validate_price and not has_policy_violation:
                            if st.button("✓ Approve for Drafting", use_container_width=True):
                                # Store draft in session state using thread_id as key
                                st.session_state.approved_drafts[quote["thread_id"]] = {
                                    "quote": quote,
                                    "validated_at": datetime.now().isoformat(),
                                }
                                
                                st.success("Draft approved! Proceed to Checkpoint 2.")
                        else:
                            st.error("Cannot approve - fix validation issues first.")
    
    # Final confirmation section
    if st.session_state.approved_drafts:
        st.markdown("---")
        st.subheader("📤 Checkpoint 2: Final Confirmation Before Sending")
        
        for thread_id, draft_data in st.session_state.approved_drafts.items():
            quote = draft_data["quote"]
            
            with st.expander(f"Quote #{quote['id']} - Ready to Send", expanded=True):
                col1, col2 = st.columns([3, 1])
                
                with col1:
                    st.markdown("**Client Information**:")
                    st.write(f"**Name:** {quote['client_name']}")
                    st.write(f"**Email:** {quote['client_email']}")
                    st.write(f"**Thread ID:** {quote['thread_id']}")
                
                with col2:
                    if st.button("📤 Send Reply", use_container_width=True, 
                                key=f"send_{quote['id']}"):
                        send_reply(quote)


def show_quote_detail(quote: Dict[str, Any], mode: str):
    """Show detailed quote view."""
    st.subheader(f"Quote #{quote['id']} - {quote['client_name']}")
    
    # Extracted data
    col1, col2 = st.columns(2)
    
    with col1:
        st.markdown("**Extracted Information**:")
        
        issue_date = quote.get("issue_date")
        expiry_date = quote.get("expiry_date")
        
        # Handle both string and datetime objects from SQLAlchemy
        if isinstance(issue_date, str):
            issue_date_str = issue_date
        else:
            issue_date_str = issue_date.strftime("%Y-%m-%d") if issue_date else ""
            
        if isinstance(expiry_date, str):
            expiry_date_str = expiry_date
        else:
            expiry_date_str = expiry_date.strftime("%Y-%m-%d") if expiry_date else ""
        
        st.json({
            "thread_id": quote["thread_id"],
            "item_code": quote["item_code"],
            "locked_price_minor": quote["locked_price_minor"],
            "currency": quote.get("currency", ""),
            "issue_date": issue_date_str,
            "expiry_date": expiry_date_str,
        })
    
    with col2:
        st.markdown("**Evidence**:")
        if quote.get("extracted_evidence"):
            st.info(quote["extracted_evidence"])
        else:
            st.write("No evidence extracted.")
    
    # Policy matches
    if quote.get("matched_policies"):
        st.subheader("📋 Matched Policies")
        st.info(quote["matched_policies"])
    
    # Draft followup
    if quote.get("draft_followup"):
        st.subheader("✉️ Draft Reply")
        st.text_area("Draft Content", value=quote["draft_followup"], 
                    height=200, key=f"draft_{quote['id']}")


def show_rule_detail(quote_result: Dict[str, Any], mode: str):
    """Show rule engine analysis detail."""
    quote = quote_result
    
    st.subheader(f"Quote #{quote['id']} - {quote['client_name']}")
    
    # Rule results breakdown
    if "rule_results" in quote and isinstance(quote["rule_results"], dict):
        rules = quote["rule_results"]
        
        col1, col2 = st.columns(2)
        
        with col1:
            st.markdown("**Expiration Analysis**:")
            st.write(f"**Days Elapsed:** {rules.get('days_elapsed', 'N/A')}")
            st.write(f"**Status:** {rules.get('expiration_status', 'N/A')}")
            
            if rules.get("status_bucket"):
                status = rules["status_bucket"]
                if "Expiring Soon" in str(status):
                    st.warning(f"⚠️ Quote expiring soon!")
                elif "Expired" in str(status):
                    st.error(f"❌ Quote expired!")
                else:
                    st.success(f"✅ Quote valid")
        
        with col2:
            st.markdown("**Price Analysis**:")
            st.write(f"**Quoted Price:** {quote['locked_price_minor']} {quote.get('currency', '')}")
            
            if rules.get("has_catalog_match"):
                st.success("✓ Price matches catalog")
            else:
                st.error("✗ No catalog match found")
    
    # Dual checkpoint CP1
    st.markdown("---")
    st.header("📝 Checkpoint 1: Human Validation Required")
    
    col_validate, col_approve = st.columns(2)
    
    with col_validate:
        validate_price = st.checkbox(
            "✅ Price validation passed",
            key=f"validate_{quote['id']}"
        )
        
        policy_ok = st.checkbox(
            "✓ No policy violations",
            key=f"policy_{quote['id']}"
        )
    
    with col_approve:
        if validate_price and policy_ok:
            if st.button("✓ Approve & Proceed to Drafting", use_container_width=True):
                # Store in session state for next checkpoint using thread_id as key
                st.session_state.approved_drafts[quote["thread_id"]] = {
                    "quote": quote,
                    "validated_at": datetime.now().isoformat(),
                }
                
                st.success("Approved! Moving to Checkpoint 2.")
        else:
            st.error("Cannot proceed - fix validation issues first.")


def send_reply(quote: Dict[str, Any]):
    """Send email reply via Gmail SMTP."""
    try:
        # Get draft content
        draft_content = quote.get("draft_followup", "")
        
        if not draft_content:
            st.error("No draft content available.")
            return
        
        # Import send_email from ingestion module
        from my_project.ingestion.gmail_label import send_email
        
        # Send email
        success, message = send_email(
            to_address=quote["client_email"],
            subject=f"Re: {quote['subject']}",
            body=draft_content,
            from_address=os.getenv("GMAIL_FROM_ADDRESS"),
        )
        
        if success:
            st.success(f"✅ Email sent successfully!")
            
            # Update quote status using thread_id as primary key
            update_quote_status(quote["thread_id"], "sent")
            
            # Log action using thread_id
            log_review_action(quote["thread_id"], "Email Sent", f"Sent via Gmail SMTP at {datetime.now()}")
        else:
            st.error(f"❌ Failed to send email: {message}")
    
    except Exception as e:
        st.error(f"Error sending email: {e}")


if __name__ == "__main__":
    main()
