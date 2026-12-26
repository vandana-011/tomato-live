"""Demo accounts. Run: ADMIN_PASSWORD=... python -m scripts.seed_data (safe to re-run)."""
import os

from sqlalchemy import select

from app.core.security import hash_password
from app.database import SessionLocal
from app.models import Restaurant, Rider, User

DEMO_PASSWORD = "DemoPass123!"


def main():
    accounts = [("customer@demo.example.com", "CUSTOMER"),
                ("restaurant@demo.example.com", "RESTAURANT"),
                ("rider@demo.example.com", "RIDER")]
    if admin_password := os.getenv("ADMIN_PASSWORD"):
        accounts.append(("admin@demo.example.com", "ADMIN"))
    with SessionLocal() as db:
        for email, role in accounts:
            if db.scalar(select(User).where(User.email == email)):
                continue
            password = admin_password if role == "ADMIN" else DEMO_PASSWORD
            user = User(email=email, name=f"Demo {role.title()}", role=role,
                        password_hash=hash_password(password))
            db.add(user)
            db.flush()
            if role == "RIDER":
                db.add(Rider(id=user.id, capacity=2))
            if role == "RESTAURANT":
                db.add(Restaurant(id=user.id, name="Demo Kitchen", latitude=13.0827,
                                  longitude=80.2707, prep_minutes=15))
            print("created", email)
        db.commit()


if __name__ == "__main__":
    main()
