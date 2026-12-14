from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from my_project.db.models import Base, init_db, Product, Quote

engine = create_engine("sqlite:///my_project/database/quote_rescue.db", echo=True)
init_db(engine)

session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session():
    """Get a new database session."""
    return session_local()


# Product CRUD Operations
def create_product(item_code: str, name: str, selling_price_minor: int = 0, 
                   currency: str = 'INR', validity_days: int = 30) -> Product:
    """Create a new product in the database."""
    session = get_session()
    try:
        product = Product(
            item_code=item_code,
            name=name,
            selling_price=selling_price_minor,
            currency=currency,
            default_validity_days=validity_days
        )
        session.add(product)
        session.commit()
        session.refresh(product)
        return product
    except Exception as e:
        session.rollback()
        raise e


def get_product_by_id(product_id: int) -> Product | None:
    """Get a product by its ID."""
    session = get_session()
    try:
        return session.get(Product, product_id)
    finally:
        session.close()


def get_product_by_item_code(item_code: str) -> Product | None:
    """Get a product by item code."""
    session = get_session()
    try:
        return session.query(Product).filter(Product.item_code == item_code).first()
    finally:
        session.close()


def update_product(product_id: int, **kwargs) -> Product | None:
    """Update an existing product. Only allowed fields: name, selling_price_minor, currency, default_validity_days."""
    session = get_session()
    try:
        product = session.get(Product, product_id)
        if not product:
            return None
        
        # Validate and update only allowed fields
        allowed_fields = {'name', 'selling_price', 'currency', 'default_validity_days'}
        for field in allowed_fields:
            if field in kwargs:
                setattr(product, field, kwargs[field])
        
        session.commit()
        session.refresh(product)
        return product
    except Exception as e:
        session.rollback()
        raise e


def deactivate_product(product_id: int) -> bool:
    """Deactivate a product by setting is_active=False (soft delete)."""
    session = get_session()
    try:
        product = session.get(Product, product_id)
        if not product:
            return False
        
        product.is_active = False
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


def reactivate_product(product_id: int) -> bool:
    """Reactivate a product by setting is_active=True."""
    session = get_session()
    try:
        product = session.get(Product, product_id)
        if not product:
            return False
        
        product.is_active = True
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


def list_products(is_active: bool | None = None) -> list[Product]:
    """List all products, optionally filtered by active status."""
    session = get_session()
    try:
        query = session.query(Product)
        if is_active is not None:
            query = query.filter(Product.is_active == is_active)
        return query.all()
    finally:
        session.close()


# Quote CRUD Operations
def create_quote(thread_id: str, client_name: str | None = None, 
                 client_email: str | None = None, item_code: str | None = None,
                 locked_price_minor: int = 0, currency: str = 'INR',
                 issue_date=None, expiry_date=None) -> Quote:
    """Create a new quote in the database."""
    session = get_session()
    try:
        from datetime import date
        if issue_date is None:
            issue_date = date.today()
        
        # Calculate expiry date if not provided (default 30 days from issue)
        if expiry_date is None and issue_date is not None:
            from datetime import timedelta
            expiry_date = issue_date + timedelta(days=30)
        
        quote = Quote(
            thread_id=thread_id,
            client_name=client_name,
            client_email=client_email,
            item_code=item_code,
            locked_price_minor=locked_price_minor,
            currency=currency,
            issue_date=issue_date,
            expiry_date=expiry_date,
            status_bucket="Needs Nudge"
        )
        session.add(quote)
        session.commit()
        session.refresh(quote)
        return quote
    except Exception as e:
        session.rollback()
        raise e


def get_quote_by_id(quote_id: int) -> Quote | None:
    """Get a quote by its ID."""
    session = get_session()
    try:
        return session.get(Quote, quote_id)
    finally:
        session.close()


def get_quote_by_thread_id(thread_id: str) -> Quote | None:
    """Get a quote by thread ID."""
    session = get_session()
    try:
        return session.query(Quote).filter(Quote.thread_id == thread_id).first()
    finally:
        session.close()


def update_quote(quote_id: int, **kwargs) -> Quote | None:
    """Update an existing quote. Allowed fields: client_name, client_email, item_code, 
           locked_price_minor, currency, issue_date, expiry_date, status_bucket, 
           extracted_evidence, matched_policies, draft_followup, policy_warning, review_state, snooze_until."""
    session = get_session()
    try:
        quote = session.get(Quote, quote_id)
        if not quote:
            return None
        
        # Validate and update only allowed fields
        allowed_fields = {
            'client_name', 'client_email', 'item_code', 'locked_price_minor', 
            'currency', 'issue_date', 'expiry_date', 'status_bucket',
            'extracted_evidence', 'matched_policies', 'draft_followup', 
            'policy_warning', 'review_state', 'snooze_until'
        }
        for field in allowed_fields:
            if field in kwargs:
                setattr(quote, field, kwargs[field])
        
        session.commit()
        session.refresh(quote)
        return quote
    except Exception as e:
        session.rollback()
        raise e


def deactivate_quote(quote_id: int) -> bool:
    """Deactivate a quote by setting is_active=False (soft delete)."""
    session = get_session()
    try:
        quote = session.get(Quote, quote_id)
        if not quote:
            return False
        
        quote.is_active = False
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


def reactivate_quote(quote_id: int) -> bool:
    """Reactivate a quote by setting is_active=True."""
    session = get_session()
    try:
        quote = session.get(Quote, quote_id)
        if not quote:
            return False
        
        quote.is_active = True
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


def list_quotes(thread_id: str | None = None, status_bucket: str | None = None, 
                review_state: str | None = None) -> list[Quote]:
    """List quotes with optional filters."""
    session = get_session()
    try:
        query = session.query(Quote)
        
        if thread_id is not None:
            query = query.filter(Quote.thread_id == thread_id)
        if status_bucket is not None:
            query = query.filter(Quote.status_bucket == status_bucket)
        if review_state is not None:
            query = query.filter(Quote.review_state == review_state)
        
        return query.all()
    finally:
        session.close()


def archive_quote(quote_id: int, reason: str | None = None) -> bool:
    """Archive a quote by setting review_state='deleted'."""
    session = get_session()
    try:
        quote = session.get(Quote, quote_id)
        if not quote:
            return False
        
        quote.review_state = 'deleted'
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


def restore_archived_quote(quote_id: int) -> bool:
    """Restore an archived quote by setting review_state='pending'."""
    session = get_session()
    try:
        quote = session.get(Quote, quote_id)
        if not quote:
            return False
        
        quote.review_state = 'pending'
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        raise e


