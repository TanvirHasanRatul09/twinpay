"""Company access is separate from platform administration and account authentication."""
from app.config import get_settings

ROLES={'exporter':{'requester','verifier','approver','operator','reviewer'},'buyer':{'operator','reviewer'}}


def company_identity_allowed(user,member):
    if not user or not member or not user.active or not member.active: return False
    if user.demo_compat: return get_settings().demo_login_enabled
    return bool(user.email_verified_at and user.totp_encrypted and member.access_approved)
