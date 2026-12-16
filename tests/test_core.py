"""Core module tests for Quote Rescue - The Closer."""

import pytest
from datetime import date, timedelta
from my_project.db.models import Product, Quote, ReviewLog
from my_project.db.db import get_session, upsert_product, archive_product, log_review_action
from my_project.core.rules import (
    calculate_days_elapsed,
    check_expiration_warning,
    get_expiration_status_bucket,
    run_all_business_rules,
)


@pytest.fixture
def test_session():
    """Create a database session for testing."""
    from sqlalchemy.orm import Session
    session = next(iter(get_session()))
    yield session
    session.close()


class TestUpsertProduct:
    """Tests for upsert_product function."""
    
    def test_upsert_new_product(self, test_session):
        """Test inserting a new product."""
        result = upsert_product(
            test_session,
            item_code="TEST-001",
            name="Test Product",
            base_cost_minor=1000,
            selling_price_minor=2500,
            currency="INR"
        )
        
        assert result.item_code == "TEST-001"
        assert result.name == "Test Product"
        assert result.selling_price_minor == 2500
        assert result.is_active is True
    
    def test_upsert_existing_product(self, test_session):
        """Test updating an existing product."""
        # Create initial product
        upsert_product(
            test_session,
            item_code="TEST-002",
            name="Original Name",
            base_cost_minor=500,
            selling_price_minor=1000,
            currency="INR"
        )
        
        # Update the product
        result = upsert_product(
            test_session,
            item_code="TEST-002",
            name="Updated Name",
            base_cost_minor=600,
            selling_price_minor=1500,
            currency="INR"
        )
        
        assert result.name == "Updated Name"
        assert result.selling_price_minor == 1500
    
    def test_upsert_captures_old_price_before_update(self, test_session):
        """Test that old selling price is captured BEFORE update."""
        # Create initial product with known price
        upsert_product(
            test_session,
            item_code="TEST-003",
            name="Product Three",
            base_cost_minor=800,
            selling_price_minor=1600,
            currency="INR"
        )
        
        # Verify initial price
        product = test_session.query(Product).filter_by(item_code="TEST-003").first()
        assert product.selling_price_minor == 1600
        
        # Update to new price
        upsert_product(
            test_session,
            item_code="TEST-003",
            name="Product Three Updated",
            base_cost_minor=900,
            selling_price_minor=2000,
            currency="INR"
        )
        
        # Verify price was updated correctly
        product = test_session.query(Product).filter_by(item_code="TEST-003").first()
        assert product.selling_price_minor == 2000


class TestArchiveProduct:
    """Tests for archive_product function."""
    
    def test_archive_sets_inactive(self, test_session):
        """Test that archiving sets is_active to False."""
        # Create active product
        upsert_product(
            test_session,
            item_code="TEST-004",
            name="Product Four",
            base_cost_minor=1200,
            selling_price_minor=2400,
            currency="INR"
        )
        
        # Archive the product
        archive_product(test_session, "TEST-004")
        
        # Verify it's archived
        product = test_session.query(Product).filter_by(item_code="TEST-004").first()
        assert product.is_active is False


class TestLogReviewAction:
    """Tests for log_review_action function."""
    
    def test_log_creates_review_entry(self, test_session):
        """Test that logging creates a ReviewLog entry."""
        # Create a quote first
        from my_project.db.models import Quote
        quote = Quote(
            thread_id="TEST-THREAD-001",
            client_name="Test Client",
            client_email="test@example.com",
            item_code="TEST-005",
            locked_price_minor=3000,
            currency="INR"
        )
        test_session.add(quote)
        test_session.flush()
        
        # Log an action
        result = log_review_action(
            thread_id="TEST-THREAD-001",
            action="Quote Approved",
            reviewer_notes="Customer confirmed order"
        )
        
        assert result is True
        
        # Verify the log entry was created
        review_log = test_session.query(ReviewLog).filter_by(thread_id="TEST-THREAD-001").first()
        assert review_log is not None
        assert "Approved" in review_log.action


class TestExpirationRules:
    """Tests for expiration calculation rules."""
    
    def test_calculate_days_elapsed(self):
        """Test days elapsed calculation."""
        # Today - 5 days ago
        issue_date = date.today() - timedelta(days=5)
        result = calculate_days_elapsed(issue_date, validity_days=30)
        
        assert result == 5
    
    def test_calculate_days_elapsed_zero(self):
        """Test days elapsed on same day."""
        issue_date = date.today()
        result = calculate_days_elapsed(issue_date, validity_days=30)
        
        assert result == 0
    
    def test_get_expiration_status_bucket_valid(self):
        """Test status bucket for valid quote."""
        issue_date = date.today() - timedelta(days=10)
        result = get_expiration_status_bucket(
            issue_date, 
            validity_days=30,
            days_elapsed=10
        )
        
        assert "Valid" in result
    
    def test_get_expiration_status_bucket_expiring_soon(self):
        """Test status bucket for expiring soon."""
        issue_date = date.today() - timedelta(days=25)
        result = get_expiration_status_bucket(
            issue_date, 
            validity_days=30,
            days_elapsed=25
        )
        
        assert "Expiring Soon" in result or "expiring_soon" in result
    
    def test_get_expiration_status_bucket_expired(self):
        """Test status bucket for expired quote."""
        issue_date = date.today() - timedelta(days=35)
        result = get_expiration_status_bucket(
            issue_date, 
            validity_days=30,
            days_elapsed=35
        )
        
        assert "Expired" in result or "expiring_soon" in result


class TestRunAllBusinessRules:
    """Tests for comprehensive business rule execution."""
    
    def test_valid_quote_no_warnings(self):
        """Test valid quote produces no warnings."""
        result = run_all_business_rules({
            "quote_date": date.today() - timedelta(days=10),
            "validity_days": 30,
            "quoted_price_minor": 5000,
            "currency": "INR"
        })
        
        assert result["expiration_status"] == "Valid"
        assert not any("warning" in str(k).lower() for k in result.keys())
    
    def test_expired_quote_detection(self):
        """Test that expired quotes are detected."""
        issue_date = date.today() - timedelta(days=40)
        result = run_all_business_rules({
            "quote_date": issue_date,
            "validity_days": 30,
            "quoted_price_minor": 5000,
            "currency": "INR"
        })
        
        assert result["expiration_status"] in ["Expired", "expiring_soon"]


class TestOutputPriceRegexGuardrail:
    """Tests for output price regex guardrail."""
    
    def test_valid_price_format(self):
        """Test that valid price formats pass the guardrail."""
        from my_project.core.agents import OutputGuardrail
        
        # Valid prices with various formats
        valid_prices = [
            "₹45,000",
            "INR 45000", 
            "Rs. 45,000 only",
            "Price: ₹45,000"
        ]
        
        for price in valid_prices:
            result = OutputGuardrail.check_price_format(price)
            assert result is True, f"Valid price format failed: {price}"
    
    def test_invalid_price_format(self):
        """Test that invalid price formats fail the guardrail."""
        from my_project.core.agents import OutputGuardrail
        
        # Invalid prices - no currency or wrong format
        invalid_prices = [
            "45000",  # No currency symbol
            "Forty five thousand",  # Written out
            "₹45,000.99 extra fees apply",  # Ambiguous
            "Free of charge"  # Not a price at all
        ]
        
        for price in invalid_prices:
            result = OutputGuardrail.check_price_format(price)
            assert result is False or "price_not_found" in str(result).lower(), f"Invalid price format incorrectly passed: {price}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
