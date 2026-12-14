from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from my_project.database.models import Base, init_db

engine = create_engine("sqlite:///my_project/database/quote_rescue.db", echo=True)
init_db(engine)

session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)




