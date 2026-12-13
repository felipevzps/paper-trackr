"""Email secrets stay in a native keyring or in a service credential."""
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import uuid4

import questionary
import yaml

from paper_trackr.config.global_settings import ACCOUNTS_FILE, write_private

SERVICE = "paper-trackr"
CREDENTIAL = "paper-trackr-email"


def native_store():
    # Select a native backend explicitly. Never select plaintext plugin backends.
    if sys.platform.startswith("linux"):
        from keyring.backends.SecretService import Keyring
    elif sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    elif sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring as Keyring
    else:
        raise RuntimeError("Unsupported credential store")
    return Keyring()


def private_yaml(path):
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
            raise ValueError("Invalid credential file")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise ValueError("Credential file must be private")
        return yaml.safe_load(stream)


def validate(accounts):
    sender = accounts["sender"]["email"]
    password = accounts["sender"]["password"]
    receivers = accounts["receiver"]
    if not isinstance(password, str) or not password.strip():
        raise ValueError("Missing password")
    if not isinstance(receivers, list) or not receivers:
        raise ValueError("Missing recipients")
    for address in [sender, *(entry["email"] for entry in receivers)]:
        if not isinstance(address, str) or not re.fullmatch(r"[^@\s,<>]+@[^@\s,<>]+", address):
            raise ValueError("Invalid email address")
    return sender, password, receivers


def service_accounts():
    directory = Path(os.environ["CREDENTIALS_DIRECTORY"])
    if not directory.is_absolute():
        raise ValueError("Expected an absolute credential directory")
    return private_yaml(directory / CREDENTIAL)


def get_email_config(*, optional=False):
    try:
        # Only a missing account reference means alerts were never configured.
        # A missing service credential or an inaccessible store must still fail.
        try:
            ref = private_yaml(ACCOUNTS_FILE)
        except FileNotFoundError:
            if optional and not ACCOUNTS_FILE.is_symlink():
                return None
            raise
        if ref == {"provider": "service"}:
            return validate(service_accounts())
        if (ref["provider"] == "keyring" and set(ref) == {"provider", "id"}
                and re.fullmatch("[a-f0-9]{32}", ref["id"])):
            return validate(json.loads(native_store().get_password(SERVICE, ref["id"])))
    except Exception:
        # A parser error or native backend message can contain personal data.
        pass
    raise SystemExit("Email credentials unavailable. Check the credential store or run paper-trackr configure.")


def save_to_keyring(accounts):
    validate(accounts)
    identifier = uuid4().hex
    store = native_store()
    payload = json.dumps(accounts)
    store.set_password(SERVICE, identifier, payload)
    try:
        if store.get_password(SERVICE, identifier) != payload:
            raise ValueError("Credential verification failed")
        write_private(ACCOUNTS_FILE, yaml.safe_dump({"provider": "keyring", "id": identifier}))
    except Exception:
        store.delete_password(SERVICE, identifier)
        raise


def configure_email_accounts(args):
    if args.check:
        get_email_config()
        print("Local email credentials are readable. No SMTP connection attempted.")
        return
    if ACCOUNTS_FILE.exists() and not questionary.confirm("Replace email configuration?").ask():
        print("Configuration canceled.")
        return
    try:
        if args.service_credential:
            validate(service_accounts())
            write_private(ACCOUNTS_FILE, yaml.safe_dump({"provider": "service"}))
        elif args.import_legacy:
            save_to_keyring(private_yaml(args.import_legacy))
        else:
            sender = questionary.password("Sender email (hidden):").ask()
            recipients = questionary.password("Recipient emails, comma-separated (hidden):").ask()
            password = questionary.password("Google App Password:").ask()
            if not all((sender, recipients, password)):
                print("Configuration canceled.")
                return
            save_to_keyring({
                "sender": {"email": sender.strip(), "password": password},
                "receiver": [{"email": r.strip()} for r in recipients.split(",") if r.strip()],
            })
    except Exception:
        raise SystemExit("Cannot save email settings. Check private file permissions, account details "
                         "and access to the selected credential store.") from None
    print("Email configuration verified and saved.")
