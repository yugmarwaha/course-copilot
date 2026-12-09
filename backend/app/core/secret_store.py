"""SecretStore — secure credential storage for GitLab Personal Access Tokens.

The repo-fetch code path (app/core/ingestion/repo_fetch.py) uses it.

- The raw token never appears in plaintext at rest: not in the database
  (the `credentials` table), not in config files, not in logs.
- A single stored PAT (credential_ref="gitlab-pat") is enough: GitLab PATs
  are account-scoped, so one token covers every repo the user can access.
"""

# Design, rejected options, and limits:
# docs/decisions/ADR-0003-secret-store-fernet-key-file.md

import os
import tempfile
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Credential


# Real GitLab tokens are a few dozen characters. The cap keeps the ciphertext
# well inside the column, and the character check rejects pasted junk.
MAX_TOKEN_LENGTH = 1000


class SecretStoreError(RuntimeError):
    """A saved secret is missing or unreadable.

    The message is shown to the user as the resource's ingest error, so it
    says how to fix the problem. It never contains the secret.
    """


class SecretStore:
    def __init__(self, db: Session, key_path: Path | None = None) -> None:
        self.db = db
        self.key_path = Path(key_path or get_settings().secret_key_path)

    def save(self, credential_ref: str, token: str) -> None:
        """Encrypt `token` and store it, replacing any earlier one."""
        token = token.strip()
        if not token:
            raise ValueError("the token is empty")
        if len(token) > MAX_TOKEN_LENGTH:
            raise ValueError(f"the token is longer than {MAX_TOKEN_LENGTH} characters")
        if any(char.isspace() or not char.isprintable() for char in token):
            raise ValueError("the token contains spaces or control characters")
        ciphertext = self._fernet().encrypt(token.encode())
        row = self._row(credential_ref)
        if row is None:
            row = Credential(credential_ref=credential_ref)
            self.db.add(row)
        row.encrypted_value = ciphertext
        self.db.commit()

    def get(self, credential_ref: str) -> str:
        """Decrypt and return the saved token, or raise SecretStoreError."""
        row = self._row(credential_ref)
        if row is None or not row.encrypted_value:
            raise SecretStoreError(
                "No GitLab token is saved. Save one on the Resources page, "
                "then re-ingest this repo."
            )
        try:
            return self._fernet().decrypt(row.encrypted_value).decode()
        except InvalidToken:
            raise SecretStoreError(
                "The saved GitLab token can't be decrypted, because the "
                "encryption key changed. Save the token again on the "
                "Resources page, then re-ingest this repo."
            ) from None

    def has(self, credential_ref: str) -> bool:
        """Whether a token is saved. Never reveals the token itself."""
        row = self._row(credential_ref)
        return row is not None and bool(row.encrypted_value)

    def _row(self, credential_ref: str) -> Credential | None:
        return (
            self.db.query(Credential)
            .filter(Credential.credential_ref == credential_ref)
            .one_or_none()
        )

    def _fernet(self) -> Fernet:
        try:
            return Fernet(_load_or_create_key(self.key_path))
        except ValueError:
            raise SecretStoreError(
                f"The encryption key file {self.key_path} is not a valid key. "
                "Delete it, then save the GitLab token again."
            ) from None
        except OSError as exc:
            raise SecretStoreError(
                f"The encryption key file {self.key_path} can't be read or "
                f"created ({exc.strerror}). Check that its folder exists and "
                "is writable by the app."
            ) from None


def _load_or_create_key(path: Path) -> bytes:
    """Read the key, creating it with owner-only permissions on first use.

    The backend, the worker, and threads inside each can reach this at the
    same moment. Each writes a key to its own uniquely named temporary file
    and then links it into place. The link fails if the file already exists,
    so exactly one key wins and every caller reads that one.
    """
    if path.exists():
        return path.read_bytes()
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp picks a unique name and creates the file with owner-only access.
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    temporary = Path(name)
    with os.fdopen(descriptor, "wb") as file:
        file.write(Fernet.generate_key())
    try:
        os.link(temporary, path)
    except FileExistsError:
        pass
    finally:
        temporary.unlink(missing_ok=True)
    return path.read_bytes()
