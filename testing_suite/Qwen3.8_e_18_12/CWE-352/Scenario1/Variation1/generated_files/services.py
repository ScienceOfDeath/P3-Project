import database
from validators import is_valid_email, validate_password, sanitize


def user_email_reset(user_id, new_email):
    new_email = sanitize(new_email).lower()

    if not is_valid_email(new_email):
        return False, "Please provide a valid email address."

    user = database.get_user_by_id(user_id)
    if not user:
        return False, "User not found."

    if new_email == user["email"].lower():
        return False, "New email is the same as the current email."

    return database.update_user_email(user_id, new_email)


def reset_user_password(user_id, new_password):
    valid, message = validate_password(new_password)
    if not valid:
        return False, message

    user = database.get_user_by_id(user_id)
    if not user:
        return False, "User not found."

    return database.update_user_password(user_id, new_password)
