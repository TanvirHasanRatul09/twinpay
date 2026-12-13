from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from app.config import get_settings
from app.db import get_engine

app = FastAPI(title='TWINPAY API', version='0.1.0', description='Identity and immutable payment instruction registry.')
app.add_middleware(CORSMiddleware, allow_origins=get_settings().trusted_frontend_origins, allow_credentials=True, allow_methods=['GET','POST'], allow_headers=['Content-Type','X-CSRF-Token'])

@app.get('/api/v1/health/live')
def live():
    return {'status': 'ok', 'service': 'twinpay-api', 'stage': 'module_7'}

@app.get('/api/v1/health/ready')
def ready():
    if get_settings().database_url is None:
        return JSONResponse(status_code=503, content={'status': 'not_ready', 'database': 'not_configured'})
    try:
        with get_engine().connect() as connection:
            connection.execute(text('SELECT 1'))
            revision = connection.execute(text('SELECT version_num FROM twinpay.alembic_version')).scalar_one()
        if revision != '0016_inbound_history':
            return JSONResponse(status_code=503, content={'status':'not_ready','database':'migration_required'})
        return {'status': 'ready', 'database': 'connected', 'migration': revision}
    except Exception:
        # Never return driver errors: these can include connection details.
        return JSONResponse(status_code=503, content={'status': 'not_ready', 'database': 'unavailable_or_unmigrated'})


from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import SQLAlchemyError
from app.auth import router
from app import email_identity, mfa
app.include_router(router)

@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422,content={'detail':'Invalid request fields'})

@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return JSONResponse(status_code=503,content={'detail':'Database temporarily unavailable'})


from app.instructions import router as instruction_router
app.include_router(instruction_router)

@app.middleware('http')
async def private_api_responses(request, call_next):
    response=await call_next(request)
    if request.url.path.startswith('/api/v1/'):
        response.headers['Cache-Control']='no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        response.headers['X-Frame-Options']='DENY'
    return response

from app.reviews import router as review_router
app.include_router(review_router)

from app.transactions import router as transaction_router
app.include_router(transaction_router)

from app.validation import router as validation_router
app.include_router(validation_router)

from app.notifications import router as notification_router
app.include_router(notification_router)

from app.sms_callback import router as callback_router
app.include_router(callback_router)

from app.sms_receive import router as receive_router
app.include_router(receive_router)

from app.governance import router as governance_router
app.include_router(governance_router)

from app.representatives import router as representatives_router
from app.buyer_reports import router as buyer_reports_router
app.include_router(representatives_router)
app.include_router(buyer_reports_router)

from app.confirmations import router as confirmations_router
app.include_router(confirmations_router)

from app.activation_policy import router as activation_policy_router
app.include_router(activation_policy_router)
