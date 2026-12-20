"""The owner runs this on the server, alone, to choose the owner passphrase (see ``owner.py``)::

    python -m app.modules.tag_print.owner_setup

It asks for the owner's username and the passphrase (not shown while typing) and prints the two lines to put in
``backend/.env``. It changes no file and no database; the passphrase itself is never stored or printed. Restart
the API afterwards.
"""
import getpass

from app.core.security import hash_password
from app.modules.tag_print.owner import MAX_LENGTH, MIN_LENGTH


def problem(passphrase: str) -> str | None:
    """Plain ASCII only: the passphrase is sent in an HTTP header."""
    if not MIN_LENGTH <= len(passphrase) <= MAX_LENGTH:
        return f"Use {MIN_LENGTH} to {MAX_LENGTH} characters."
    if passphrase != passphrase.strip() or not (passphrase.isascii() and passphrase.isprintable()):
        return "Use English letters, digits, spaces and signs only, with no space at either end."
    return None


def main() -> None:
    print("Choose a passphrase that only you, the owner, know. Do not reuse the login password.")
    username = input("Owner's username in Silvix: ").strip()
    passphrase = getpass.getpass("Owner passphrase: ")
    wrong = "Enter the username." if not username else problem(passphrase)
    if wrong is None and getpass.getpass("Type it again: ") != passphrase:
        wrong = "The two passphrases are different."
    if wrong:
        raise SystemExit(wrong)
    print("\nPut these two lines in backend/.env, then restart the API:\n")
    print(f"TAG_PRINT_OWNER_USERNAME={username}")
    print(f"TAG_PRINT_OWNER_PASSPHRASE_HASH='{hash_password(passphrase)}'")


if __name__ == "__main__":
    main()
