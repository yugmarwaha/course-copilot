# ADR-0003: Encrypt the GitLab token with Fernet and keep the key in its own volume

- **Date:** 2026-11-04
- **Status:** accepted
- **Code:** `backend/app/core/secret_store.py`

## Problem

Private repos need the user's GitLab token, and the worker uses it later in a
background job. The token must never sit in plaintext on disk: not in the
database, config files, logs, or repo clones.

## Decision

`SecretStore.save` encrypts the token with Fernet from the `cryptography` package
and stores only the ciphertext in the `credentials` table. Fernet adds a tamper
check, so a changed ciphertext fails to decrypt.

The key is a random Fernet key in `/data/secrets/secret_store.key`, on a `secrets`
volume that only the `backend` and `worker` services mount. The first process
that needs the key creates it with owner-only permissions. A second process that
starts at the same moment reads the first one's key instead of writing its own.

`SecretStore.get` raises `SecretStoreError` with a message that says how to fix
the problem when no token is saved or the saved token can't be decrypted.

The token reaches the backend only in a request body, never in a URL, and no
endpoint returns it.

`save` rejects a token that is empty, longer than 1,000 characters, or contains
spaces or control characters. Real GitLab tokens are short and plain, and the cap
keeps the ciphertext well inside the column. Key file errors from the operating
system become `SecretStoreError` messages that say how to fix them.

When git reports a refused login, `clone_or_pull` replaces git's text with a
message that says to replace the token, and git never waits for a typed password.

## Rejected

| Option | Why not |
|---|---|
| Hash the token | Hashing is one-way. git needs the real token to log in to GitLab. |
| Base64 or other encoding | Anyone can reverse it without a key. It is not encryption. |
| Custom encryption code | Easy to get subtly wrong. Fernet is a vetted recipe. |
| Store the key in the database | One database dump would leak both the ciphertext and its key. |
| Store the key in `.env` | Needs a manual setup step. A missing key breaks private repos. |
| Derive the key from a passphrase | The background worker can't ask the user to type it. |
| A temporary key file named by process id | Threads in one process share the name, so two first saves can end with different keys. `mkstemp` gives each attempt its own file. |
| A delete endpoint for the token | Revoking the token on GitLab is the real delete. Replace covers the rest. |

## Consequences

- A leaked database dump or backup alone does not reveal the token.
- Someone with full access to the machine can read both volumes. Encryption at
  rest does not protect against that.
- Deleting the key file makes the saved token unreadable. The user enters the
  token again.
- Create the GitLab token with only the `read_repository` scope and an expiry
  date, so a stolen token can do little.
