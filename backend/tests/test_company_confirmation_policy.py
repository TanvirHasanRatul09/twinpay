"""Transport constraints without network or database access."""

def test_company_alert_template_fits_applink_transport():
    from app.notifications import template
    message=template('COMPANY_CONFIRMATION_REQUESTED','CC-'+'a'*36)
    assert message.isascii() and len(message)<=160
    assert 'Confirm or Deny' in message and 'not verification' in message
