"""Fail-closed current-state classification. Access and integrity checks run before this."""

def validation_outcome(transaction_status,bound_version_id,current_version_id,current_version_status,exporter_confirmed,buyer_confirmed):
    if transaction_status!='OPEN':return 'NOT_OPEN',['TRANSACTION_NOT_OPEN']
    if not current_version_id or current_version_status!='ACTIVE':
        return 'SUSPENDED',['CURRENT_INSTRUCTION_SUSPENDED' if current_version_status=='SUSPENDED' else 'CURRENT_INSTRUCTION_UNAVAILABLE']
    if bound_version_id!=current_version_id:return 'REVALIDATION_REQUIRED',['INSTRUCTION_VERSION_CHANGED']
    missing=[]
    if not exporter_confirmed:missing.append('EXPORTER_CONFIRMATION_MISSING_OR_INVALID')
    if not buyer_confirmed:missing.append('BUYER_CONFIRMATION_MISSING_OR_INVALID')
    if missing:return 'PENDING_CONFIRMATION',missing
    return 'VALID',['CURRENT_CHECKS_PASSED']
