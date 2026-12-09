"""Save and check the GitLab token. No endpoint ever returns the token.

The token travels only in a request body, never in a URL, because URLs land in
access logs. Design: docs/decisions/ADR-0003-secret-store-fernet-key-file.md
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.secret_store import SecretStore, SecretStoreError
from app.database import get_db
from app.schemas.api import CredentialSave, CredentialStatus

router = APIRouter(prefix="/api", tags=["credentials"])

# One account-scoped GitLab PAT covers every repo (T4).
SUPPORTED_REFS = {"gitlab-pat"}


def _check_ref(credential_ref: str) -> None:
    if credential_ref not in SUPPORTED_REFS:
        raise HTTPException(404, f"unknown credential {credential_ref!r}")


@router.get("/credentials/{credential_ref}")
def credential_status(
    credential_ref: str, db: Session = Depends(get_db)
) -> CredentialStatus:
    _check_ref(credential_ref)
    return CredentialStatus(
        credential_ref=credential_ref,
        saved=SecretStore(db).has(credential_ref),
    )


@router.put("/credentials/{credential_ref}", status_code=204)
def save_credential(
    credential_ref: str, body: CredentialSave, db: Session = Depends(get_db)
) -> None:
    _check_ref(credential_ref)
    try:
        SecretStore(db).save(credential_ref, body.token.get_secret_value())
    except ValueError as exc:
        # The reason names the problem (empty, too long, bad characters),
        # never the token itself.
        raise HTTPException(422, str(exc)) from None
    except SecretStoreError as exc:
        # The message says how to fix the key problem and never holds the token.
        raise HTTPException(500, str(exc)) from None
