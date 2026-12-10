"""Single native credential mutation boundary. Callers retain authentication,
credential validation, locks and external confirmation responsibilities.
Does not issue tokens, admit patients or enable the E1.6 witness.
"""
from django.db import transaction
from core.native_auth import revoke_native_tokens


@transaction.atomic
def apply_native_revocation(user, *, new_password=None) -> int:
    """Atomically replace a previously validated password, if supplied, and revoke."""
    if new_password is not None:
        user.set_password(new_password)
        user.save(update_fields=["password"])
    return revoke_native_tokens(user)
