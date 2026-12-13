"""AppLink MO callback: durable evidence only, never a payment authority."""
import json
import re
from ipaddress import ip_address, ip_network

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import database
from app.config import get_settings
from app.models import InboundSms, uid, now
from app.security import cipher
from app.notifications import address_hash
from app.sms_adapter import normalize_address

router = APIRouter(prefix='/api/v1')
MAX_BODY = 4096

class IncomingSms(BaseModel):
    model_config = ConfigDict(extra='forbid')
    version: StrictStr = Field(pattern=r'^1\.0$')
    applicationId: StrictStr = Field(min_length=5, max_length=40, pattern=r'^APP_[0-9]+$')
    sourceAddress: StrictStr = Field(min_length=8, max_length=30, pattern=r'^tel:\+?[0-9]{7,15}$')
    message: StrictStr = Field(max_length=1600)
    requestId: StrictStr = Field(min_length=1, max_length=120, pattern=r'^[A-Za-z0-9_.:-]+$')
    encoding: StrictStr = Field(pattern=r'^(0|240|245)$')

def trusted_peer(peer: str, settings) -> bool:
    if not settings.applink_receive_enabled or not settings.applink_application_id or not settings.encryption_key:
        return False
    try:
        networks = [ip_network(item.strip(), strict=True) for item in settings.applink_receive_cidrs.split(',') if item.strip()]
        return bool(networks) and any(ip_address(peer) in network for network in networks)
    except ValueError:
        return False

@router.post('/applink/sms/receive')
async def receive(request: Request, db: Session = Depends(database)):
    settings = get_settings()
    if not trusted_peer(request.client.host if request.client else '', settings):
        raise HTTPException(403, 'Inbound SMS is disabled or ingress is untrusted')
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
        raise HTTPException(415, 'JSON required')
    if request.headers.get('content-length'):
        try:
            if int(request.headers['content-length']) > MAX_BODY:
                raise HTTPException(413, 'Request body too large')
        except ValueError:
            raise HTTPException(400, 'Invalid content length')
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BODY:
            raise HTTPException(413, 'Request body too large')
    try:
        raw = json.loads(body)
        payload = IncomingSms.model_validate(raw)
    except (ValueError, TypeError):
        raise HTTPException(422, 'Invalid SMS payload')
    if payload.applicationId != settings.applink_application_id:
        raise HTTPException(403, 'Unknown application')
    try:
        canonical_source = normalize_address(payload.sourceAddress)
    except ValueError:
        raise HTTPException(422, 'Invalid source address')
    if payload.encoding == '245' and (len(payload.message) % 2 or not re.fullmatch(r'[0-9A-Fa-f]*', payload.message)):
        raise HTTPException(422, 'Invalid binary encoding')
    if payload.encoding in ('0', '240') and any(ord(ch) < 32 and ch not in '\r\n\t' for ch in payload.message):
        raise HTTPException(422, 'Invalid text encoding')
    try:
        statement = pg_insert(InboundSms).values(id=uid(), application_id=payload.applicationId,
            request_id=payload.requestId, source_encrypted=cipher().encrypt(canonical_source.encode()).decode(),
            source_hash=address_hash(canonical_source),
            message_encrypted=cipher().encrypt(payload.message.encode()).decode(), encoding=payload.encoding,
            received_at=now()).on_conflict_do_nothing(index_elements=['application_id', 'request_id'])
        db.execute(statement)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(503, 'Temporary persistence failure')
    return {'statusCode': 'S1000', 'statusDetail': 'Success.'}
