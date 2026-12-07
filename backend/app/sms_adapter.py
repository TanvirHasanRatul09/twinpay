"""Documented AppLink SMS MT contract. Never logs credentials, bodies or phone numbers."""
from dataclasses import dataclass
import re
import httpx
from app.config import get_settings

ENDPOINT='https://api.applink.com.bd/sms/send'

class SmsConfigurationError(RuntimeError):pass

@dataclass(frozen=True)
class SmsResult:
    status: str
    code: str
    request_id: str | None = None
    message_id: str | None = None


def normalize_address(value):
    value=value.strip()
    if value.startswith('tel:'):value=value[4:]
    if value.startswith('880'):value='+'+value
    if not re.fullmatch(r'\+8801[3-9][0-9]{8}',value):raise ValueError('Supported-format Bangladesh number required')
    return 'tel:'+value


def allowed_addresses(settings):
    values=settings.applink_allowed_numbers.get_secret_value()
    try:return {normalize_address(v) for v in values.split(',') if v.strip()}
    except ValueError:raise SmsConfigurationError('Recipient allowlist contains an invalid address')


def provider_id(value):
    return value if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,120}',value) else None


def parse_response(response,address):
    if response.status_code==429:return SmsResult('RETRY_WAIT','HTTP_429')
    if response.status_code>=500:return SmsResult('UNKNOWN','HTTP_SERVER_AMBIGUOUS')
    if response.status_code!=200:return SmsResult('FAILED','HTTP_REJECTED')
    try:body=response.json()
    except ValueError:return SmsResult('UNKNOWN','INVALID_PROVIDER_JSON')
    if not isinstance(body,dict):return SmsResult('UNKNOWN','INVALID_PROVIDER_RESPONSE')
    top=body.get('statusCode')
    if top=='S1000':
        destinations=body.get('destinationResponses')
        if not isinstance(destinations,list):return SmsResult('UNKNOWN','MISSING_DESTINATION_RESPONSE')
        matched=[]
        for destination in destinations:
            if not isinstance(destination,dict):continue
            try:same=normalize_address(destination.get('address',''))==address
            except (ValueError,AttributeError):same=False
            if same:matched.append(destination)
        if len(matched)!=1:return SmsResult('UNKNOWN','DESTINATION_RESPONSE_MISMATCH')
        destination=matched[0]
        if destination.get('statusCode')!='S1000':return SmsResult('UNKNOWN','INCONSISTENT_PROVIDER_RESPONSE')
        request_id=provider_id(body.get('requestId'));message_id=provider_id(destination.get('messageId'))
        if not request_id or not message_id:return SmsResult('UNKNOWN','MISSING_PROVIDER_REFERENCE')
        return SmsResult('API_ACCEPTED','S1000',request_id,message_id)
    if top=='E1318':return SmsResult('RETRY_WAIT','E1318')
    if top in ('E1601','E1603'):return SmsResult('UNKNOWN',top)
    if isinstance(top,str) and re.fullmatch(r'E[0-9]{4}',top):return SmsResult('FAILED',top)
    return SmsResult('UNKNOWN','UNRECOGNIZED_PROVIDER_RESPONSE')


class AppLinkSmsAdapter:
    def __init__(self,settings=None,transport=None):
        self.settings=settings or get_settings();self.transport=transport
        if not self.settings.applink_application_id or not re.fullmatch(r'APP_[0-9]+',self.settings.applink_application_id) or not self.settings.applink_password or not self.settings.applink_password.get_secret_value():
            raise SmsConfigurationError('Approved AppLink application ID and API password are required')
        if not allowed_addresses(self.settings):raise SmsConfigurationError('Host-supported recipient allowlist is required')

    def send(self,address,message):
        address=normalize_address(address)
        if address not in allowed_addresses(self.settings):return SmsResult('PORTAL_ONLY','RECIPIENT_NOT_ALLOWLISTED')
        if not message.isascii() or not 1<=len(message)<=160:raise ValueError('Single-part ASCII message required')
        body={'version':'1.0','applicationId':self.settings.applink_application_id,'password':self.settings.applink_password.get_secret_value(),'message':message,
              'destinationAddresses':[address],'encoding':'0','deliveryStatusRequest':'1' if self.settings.applink_callback_enabled else '0'}
        if self.settings.applink_source_address:body['sourceAddress']=self.settings.applink_source_address
        try:
            with httpx.Client(timeout=self.settings.applink_timeout_seconds,verify=True,follow_redirects=False,trust_env=False,transport=self.transport) as client:
                response=client.post(ENDPOINT,json=body,headers={'Content-Type':'application/json;charset=utf-8'})
        except (httpx.ConnectError,httpx.ConnectTimeout,httpx.PoolTimeout):return SmsResult('RETRY_WAIT','CONNECT_FAILED')
        except httpx.HTTPError:return SmsResult('UNKNOWN','REQUEST_OUTCOME_UNCERTAIN')
        return parse_response(response,address)


class MockSmsAdapter:
    def send(self,address,message):
        # No network, credentials or real recipient required. Never says delivered.
        return SmsResult('MOCK_ACCEPTED','SIMULATED_NO_SMS')


def get_adapter(settings):
    if settings.applink_mode=='mock':return MockSmsAdapter()
    if settings.applink_mode=='live':return AppLinkSmsAdapter(settings)
    raise SmsConfigurationError('SMS integration is disabled')
