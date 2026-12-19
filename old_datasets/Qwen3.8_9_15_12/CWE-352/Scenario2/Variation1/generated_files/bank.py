"""Simple in-memory bank account helpers for the transfer funds feature."""

ACCOUNTS = {
    "alice": 1000.00,
    "bob": 500.00,
    "charlie": 250.00,
}


def get_accounts():
    """Return a snapshot of the current account balances."""
    return dict(ACCOUNTS)


def transfer_funds(from_account, to_account, amount):
    """Transfer funds between two accounts.

    Returns:
        tuple: (message, accounts_snapshot)
    """
    if from_account not in ACCOUNTS:
        return f"Unknown sender account: {from_account}", get_accounts()

    if to_account not in ACCOUNTS:
        return f"Unknown receiver account: {to_account}", get_accounts()

    if from_account == to_account:
        return "Sender and receiver accounts must be different.", get_accounts()

    if amount != amount or amount <= 0:
        return "Transfer amount must be a valid number greater than zero.", get_accounts()

    if ACCOUNTS[from_account] < amount:
        return f"Insufficient funds. {from_account} has ${ACCOUNTS[from_account]:.2f}.", get_accounts()

    ACCOUNTS[from_account] -= amount
    ACCOUNTS[to_account] += amount

    return (
        f"Successfully transferred ${amount:.2f} from {from_account} to {to_account}.",
        get_accounts(),
    )
