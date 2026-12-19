import getpass

from app import app, db
from app import User


def create_user():
    with app.app_context():
        email = input("Email: ").strip().lower()
        if not email:
            print("Email is required.")
            return

        password = getpass.getpass("Password: ")
        if len(password) < 8:
            print("Password must be at least 8 characters.")
            return

        if User.query.filter_by(email=email).first():
            print("User already exists.")
            return

        user = User(email=email)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        print(f"Created user {email}.")


if __name__ == "__main__":
    create_user()
