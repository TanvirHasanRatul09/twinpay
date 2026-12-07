import json
import httpx
import pytest
from app.config import Settings
from app.sms_adapter import AppLinkSmsAdapter, MockSmsAdapter, SmsConfigurationError, normalize_address, parse_response
from app.notifications import SMS_EVENTS, template
from app.sms_callback import trusted_peer, delivery_state

ADDRESS='tel:+8801912345678'
def settings(**extra):
    return Settings(_env_file=None,applink_mode='live',applink_application_id='APP_123',applink_password='private-api-key',applink_allowed_numbers=ADDRESS,**extra)

def accepted():
    return {'statusCode':'S1000','requestId':'req-1','destinationResponses':[{'address':ADDRESS,'statusCode':'S1000','messageId':'msg-1'}]}

def test_real_contract_and_acceptance_is_not_delivery():
    captured=[]
    def handler(request):
        assert str(request.url)=='https://api.applink.com.bd/sms/send'
        captured.append(json.loads(request.content));return httpx.Response(200,json=accepted())
    result=AppLinkSmsAdapter(settings(),httpx.MockTransport(handler)).send(ADDRESS,'TWINPAY test')
    assert result.status=='API_ACCEPTED' and result.message_id=='msg-1' and result.request_id=='req-1'
    body=captured[0]
    assert body['destinationAddresses']==[ADDRESS] and body['password']=='private-api-key'
    assert body['version']=='1.0' and body['encoding']=='0' and body['deliveryStatusRequest']=='0'
    assert 'Authorization' not in body

@pytest.mark.parametrize('status,body,expected',[(200,{'statusCode':'E1318'},'RETRY_WAIT'),(200,{'statusCode':'E1303'},'FAILED'),
    (200,{'statusCode':'E1313'},'FAILED'),(200,{'statusCode':'E1601'},'UNKNOWN'),(503,{},'UNKNOWN'),(429,{},'RETRY_WAIT'),
    (200,{},'UNKNOWN'),(403,{},'FAILED')])
def test_provider_status_controls_result(status,body,expected):
    assert parse_response(httpx.Response(status,json=body),ADDRESS).status==expected

def test_http_200_and_wrong_recipient_do_not_imply_success():
    body=accepted();body['destinationResponses'][0]['address']='tel:+8801812345678'
    assert parse_response(httpx.Response(200,json=body),ADDRESS).status=='UNKNOWN'
    assert parse_response(httpx.Response(200,text='<html>error</html>'),ADDRESS).status=='UNKNOWN'

@pytest.mark.parametrize('exception,expected',[(httpx.ConnectTimeout,'RETRY_WAIT'),(httpx.ReadTimeout,'UNKNOWN'),(httpx.WriteError,'UNKNOWN')])
def test_ambiguous_failures_are_not_retried_in_adapter(exception,expected):
    calls=[]
    def handler(request):calls.append(1);raise exception('private contents must not escape')
    result=AppLinkSmsAdapter(settings(),httpx.MockTransport(handler)).send(ADDRESS,'Test')
    assert result.status==expected and len(calls)==1
    assert 'private' not in repr(result)

def test_allowlist_blocks_before_network_and_mock_never_calls_provider():
    def handler(request):pytest.fail('Unexpected network')
    assert AppLinkSmsAdapter(settings(),httpx.MockTransport(handler)).send('tel:+8801812345678','Test').status=='PORTAL_ONLY'
    assert MockSmsAdapter().send(None,'Test').status=='MOCK_ACCEPTED'
    with pytest.raises(SmsConfigurationError):AppLinkSmsAdapter(Settings(_env_file=None))

@pytest.mark.parametrize('value',['tel:all','+14155551234','01712345678','tel:+88019123456789','+88019123'])
def test_no_broadcast_or_unsupported_addresses(value):
    with pytest.raises(ValueError):normalize_address(value)

def test_templates_are_single_part_and_no_private_payment_data():
    for event in SMS_EVENTS:
        message=template(event,'a'*36)
        assert message.isascii() and len(message)<=160 and 'not verification' in message
    with pytest.raises(ValueError):template('TRANSACTION_CREATED','x')

def test_callback_requires_enabled_confirmed_peer_and_optional_token():
    s=settings(applink_callback_enabled=True,applink_callback_cidrs='192.0.2.0/24',applink_callback_token='shared')
    assert trusted_peer('192.0.2.1',s,'shared')
    assert not trusted_peer('203.0.113.1',s,'shared')
    assert not trusted_peer('192.0.2.1',s,'wrong')
    s.applink_callback_cidrs='';assert not trusted_peer('192.0.2.1',s,'shared')
    s.applink_callback_enabled=False;assert not trusted_peer('192.0.2.1',s,'shared')

def test_delivery_receipts_never_regress_or_treat_accepted_as_delivered():
    assert delivery_state('API_ACCEPTED','ACCEPTED')=='API_ACCEPTED'
    assert delivery_state('DELIVERED','UNDELIVERABLE')=='DELIVERED'
    assert delivery_state('UNDELIVERABLE','ACCEPTED')=='UNDELIVERABLE'
    assert delivery_state('UNDELIVERABLE','DELIVERED')=='DELIVERED'
