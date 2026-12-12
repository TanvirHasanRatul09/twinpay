"""Run the full suite against a fresh loopback-only portable PostgreSQL cluster.
Usage: .venv/Scripts/python scripts/verify-upgrade7.py --postgres-bin <bin directory>
Does not load a hosted database URL or send email/SMS. Requires existing binaries.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

root = Path(__file__).resolve().parents[1]
def source_digest():
    value=hashlib.sha256()
    for folder in ('app','migrations','tests'):
        for source in sorted((root/'backend'/folder).rglob('*.py')):
            value.update(source.relative_to(root/'backend').as_posix().encode())
            value.update(source.read_bytes())
    return value.hexdigest()

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--postgres-bin', type=Path, required=True)
parser.add_argument('--test-path',default=None,help='Optional focused diagnostic test path; full suite is the default')
args = parser.parse_args()
bin_dir = args.postgres_bin.resolve()
for name in ('initdb.exe', 'pg_ctl.exe', 'postgres.exe'):
    if not (bin_dir / name).is_file(): parser.error('Missing PostgreSQL executable: '+name)
work_root = root / '.verification'
work_root.mkdir(exist_ok=True)
report = root / ('docs/verification/upgrade7-focused-results.json' if args.test_path else 'docs/verification/upgrade7-results.json')
xml_path = work_root / 'upgrade7-pytest.xml'
with tempfile.TemporaryDirectory(prefix='upgrade7-', dir=work_root) as temp:
    directory = Path(temp)
    data = directory / 'data'
    password = secrets.token_hex(32)
    pwfile = directory / 'init-password'
    pwfile.write_text(password, encoding='ascii')
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    env = os.environ.copy()
    env['PGPASSWORD'] = password
    env['PGHOST'] = '127.0.0.1'
    env['PGPORT'] = str(port)
    env['PGUSER'] = 'postgres'
    started = False
    try:
        subprocess.run([str(bin_dir/'initdb.exe'), '-D',str(data),'-U','postgres','--pwfile',str(pwfile),
                        '--auth=scram-sha-256','--encoding=UTF8','--locale=C'],env=env,check=True)
        pwfile.unlink()
        subprocess.run([str(bin_dir/'pg_ctl.exe'),'-D',str(data),'-l',str(directory/'postgres.log'),'-w','start',
                        '-o',f'-h 127.0.0.1 -p {port} -c log_statement=none -c log_min_error_statement=panic -c log_parameter_max_length_on_error=0'],env=env,check=True)
        started = True
        import psycopg
        with psycopg.connect(host='127.0.0.1',port=port,user='postgres',password=password,dbname='postgres',autocommit=True) as connection:
            connection.execute('CREATE DATABASE twinpay_test')
        # Isolate every setting that could enable a provider; fixture uses fresh test keys.
        env.update(TEST_DATABASE_URL=f'postgresql+psycopg://postgres:{password}@127.0.0.1:{port}/twinpay_test',
                   EMAIL_MODE='disabled',APPLINK_MODE='disabled')
        source_before=source_digest()
        result = subprocess.run([sys.executable,'-m','pytest','-q','--tb=short','-p','no:cacheprovider',
                                 '--junitxml',str(xml_path)]+([args.test_path] if args.test_path else []),cwd=root/'backend',env=env)
        suites = ET.parse(xml_path).getroot()
        cases = list(suites.iter('testcase'))
        failures = sum(case.find('failure') is not None for case in cases)
        errors = sum(case.find('error') is not None for case in cases)
        skipped = sum(case.find('skipped') is not None for case in cases)
        summary = {'scope':'upgrade_7','verified_at_utc':datetime.now(timezone.utc).isoformat(),
                   'test_scope':args.test_path or 'full_backend_suite','database':'isolated loopback PostgreSQL','postgres_version':subprocess.check_output([str(bin_dir/'postgres.exe'),'--version'],text=True).strip(),
                   'passed':len(cases)-failures-errors-skipped,'failed':failures,'errors':errors,'skipped':skipped,
                   'exit_code':result.returncode,'status':'passed' if result.returncode==0 and skipped==0 else 'not_passed',
                   'upgrade7_database_cases':sum('test_integration_postgres' in case.get('classname','') for case in cases),
                   'hosted_migrations_applied':False,'real_messages_sent':False}
        matrix_ok=True
        if not args.test_path:
            matrix_path=root/'docs/verification/upgrade7-requirements.json'
            matrix_bytes=matrix_path.read_bytes()
            matrix=json.loads(matrix_bytes)
            matrix_rows=[]
            for requirement in matrix['requirements']:
                matched=set();missing=[]
                for reference in requirement['tests']:
                    module,test=reference.split('::');module=Path(module).stem
                    found={i for i,case in enumerate(cases) if case.get('classname','').split('.')[-1]==module and (case.get('name')==test or case.get('name','').startswith(test+'['))}
                    if not found:missing.append(reference)
                    matched.update(found)
                bad=sum(cases[i].find('failure') is not None or cases[i].find('error') is not None for i in matched)
                omitted=sum(cases[i].find('skipped') is not None for i in matched)
                status='passed' if matched and not missing and not bad and not omitted else 'not_passed'
                matrix_rows.append({'id':requirement['id'],'status':status,'matched_cases':len(matched),'failed_or_error_cases':bad,'skipped_cases':omitted,'missing_tests':missing})
            matrix_ok=all(row['status']=='passed' for row in matrix_rows)
            summary['requirement_rows']=len(matrix_rows)
            summary['requirement_rows_passed']=sum(row['status']=='passed' for row in matrix_rows)
            summary['requirement_matrix_sha256']=hashlib.sha256(matrix_bytes).hexdigest()
            (root/'docs/verification/upgrade7-matrix-results.json').write_text(json.dumps({'status':'passed' if matrix_ok else 'not_passed','coverage_claim':matrix['coverage_claim'],'requirements':matrix_rows},indent=2)+'\n')
            if not matrix_ok:summary['status']='not_passed'
        source_after=source_digest()
        summary['backend_source_sha256']=source_before
        summary['source_changed_during_run']=source_before!=source_after
        if source_before!=source_after: summary['status']='not_passed'
        summary['database_cases']=sum('_postgres' in case.get('classname','') for case in cases)
        report.write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
        xml_path.unlink()  # Keep counters, never archive traceback/fixture data.
        print(json.dumps(summary,indent=2))
        exit_code = result.returncode or (1 if skipped or source_before!=source_after or not matrix_ok else 0)
    finally:
        if started:
            subprocess.run([str(bin_dir/'pg_ctl.exe'),'-D',str(data),'-m','immediate','-w','stop'],env=env,check=True)
        print('Disposable PostgreSQL stopped; temporary cluster removed on exit.')
sys.exit(exit_code)
