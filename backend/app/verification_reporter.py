"""Opt-in pytest reporter; stores counters and source hashes, never environment secrets."""
from datetime import datetime,timezone
from pathlib import Path
import hashlib
import json
import pytest

_stats={'passed':set(),'failed':set(),'skipped':set(),'module5_database_passed':set(),'module5_database_collected':set()}

def pytest_addoption(parser):
    parser.addoption('--verification-summary',default=None)
    parser.addoption('--verification-run-id',default=None)
    parser.addoption('--require-module5-database',action='store_true',default=False)

def pytest_collection_modifyitems(items):
    for item in items:
        if 'test_validation_postgres.py::' in item.nodeid:
            _stats['module5_database_collected'].add(item.nodeid)

def pytest_runtest_logreport(report):
    if report.failed:_stats['failed'].add(report.nodeid)
    if report.skipped:_stats['skipped'].add(report.nodeid)
    if report.when=='call' and report.passed:
        _stats['passed'].add(report.nodeid)
        if 'test_validation_postgres.py::' in report.nodeid:_stats['module5_database_passed'].add(report.nodeid)

def pytest_sessionfinish(session,exitstatus):
    expected=_stats['module5_database_collected']
    database_verified=bool(expected) and expected==_stats['module5_database_passed']
    if session.config.getoption('--require-module5-database'):
        if not database_verified or _stats['skipped'] or _stats['failed'] or not _stats['passed']:
            session.exitstatus=pytest.ExitCode.TESTS_FAILED
    target=session.config.getoption('--verification-summary')
    if target:
        backend=Path(__file__).resolve().parents[1]
        source_hash=hashlib.sha256()
        for folder in ('app','migrations','tests'):
            for path in sorted((backend/folder).rglob('*.py')):
                source_hash.update(str(path.relative_to(backend)).replace('\\','/').encode())
                source_hash.update(path.read_bytes())
        result={'scope':'module_5','run_id':session.config.getoption('--verification-run-id'),'status':'passed' if int(session.exitstatus)==0 and database_verified and not _stats['skipped'] else 'failed','checked_at':datetime.now(timezone.utc).isoformat(),'exit_code':int(session.exitstatus),
                'passed':len(_stats['passed']),'failed':len(_stats['failed']),'skipped':len(_stats['skipped']),
                'module5_database_tests_collected':len(expected),'module5_database_tests_passed':len(_stats['module5_database_passed']),
                'module5_database_verified':database_verified,'source_sha256':source_hash.hexdigest()}
        destination=Path(target)
        destination.parent.mkdir(parents=True,exist_ok=True)
        destination.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
