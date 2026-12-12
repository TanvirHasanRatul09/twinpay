"""Run the full suite against a fresh loopback-only portable PostgreSQL cluster.
Usage: .venv/Scripts/python scripts/verify-upgrade3.py --postgres-bin <bin directory>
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
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--postgres-bin', type=Path, required=True)
args = parser.parse_args()
bin_dir = args.postgres_bin.resolve()
for name in ('initdb.exe', 'pg_ctl.exe', 'postgres.exe'):
    if not (bin_dir / name).is_file(): parser.error('Missing PostgreSQL executable: '+name)
work_root = root / '.verification'
work_root.mkdir(exist_ok=True)
report = root / 'docs/verification/upgrade3-results.json'
xml_path = work_root / 'upgrade3-pytest.xml'
with tempfile.TemporaryDirectory(prefix='upgrade3-', dir=work_root) as temp:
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
        result = subprocess.run([sys.executable,'-m','pytest','-q','--tb=short','-p','no:cacheprovider',
                                 '--junitxml',str(xml_path)],cwd=root/'backend',env=env)
        suites = ET.parse(xml_path).getroot()
        cases = list(suites.iter('testcase'))
        failures = sum(case.find('failure') is not None for case in cases)
        errors = sum(case.find('error') is not None for case in cases)
        skipped = sum(case.find('skipped') is not None for case in cases)
        summary = {'scope':'upgrade_3','verified_at_utc':datetime.now(timezone.utc).isoformat(),
                   'database':'isolated loopback PostgreSQL','postgres_version':subprocess.check_output([str(bin_dir/'postgres.exe'),'--version'],text=True).strip(),
                   'passed':len(cases)-failures-errors-skipped,'failed':failures,'errors':errors,'skipped':skipped,
                   'exit_code':result.returncode,'status':'passed' if result.returncode==0 and skipped==0 else 'not_passed',
                   'upgrade3_database_cases':sum('test_governance_postgres' in case.get('classname','') for case in cases),
                   'hosted_migrations_applied':False,'real_messages_sent':False}
        source_hash=hashlib.sha256()
        for folder in ('app','migrations','tests'):
            for source in sorted((root/'backend'/folder).rglob('*.py')):
                source_hash.update(source.relative_to(root/'backend').as_posix().encode())
                source_hash.update(source.read_bytes())
        summary['backend_source_sha256']=source_hash.hexdigest()
        summary['database_cases']=sum('_postgres' in case.get('classname','') for case in cases)
        report.write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
        xml_path.unlink()  # Keep counters, never archive traceback/fixture data.
        print(json.dumps(summary,indent=2))
        exit_code = result.returncode or (1 if skipped else 0)
    finally:
        if started:
            subprocess.run([str(bin_dir/'pg_ctl.exe'),'-D',str(data),'-m','immediate','-w','stop'],env=env,check=True)
        print('Disposable PostgreSQL stopped; temporary cluster removed on exit.')
sys.exit(exit_code)
