"""Regression tests for the defects fixed in 2.1.0-rc3 (see CHANGELOG.md)."""
import json
import subprocess
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.api import create_app
from app.config import Settings
from app.db import initialize, transaction
from app.runner import convert_value
from app.security import create_user
from app.worker import Worker
from tests.conftest import PASSWORD, csv_file, project, submit


# ---------- accounts and workspace membership ----------

def test_disabled_owner_can_be_removed_and_redisabled(env):
    a = env['clients']['admin']; ws = env['ws']; outside = env['ids']['outside']
    assert a.put(f'/api/workspaces/{ws}/members', json={'email': 'outside@example.test', 'role': 'owner'}).status_code == 200
    assert a.patch(f'/api/admin/users/{outside}', json={'active': False}).status_code == 200
    # Disabling again is a no-op, not a "last owner" conflict.
    assert a.patch(f'/api/admin/users/{outside}', json={'active': False}).status_code == 200
    assert a.delete(f'/api/workspaces/{ws}/members/{outside}').status_code == 200


def test_redisabling_an_admin_is_allowed(env):
    with transaction(env['settings'], True) as db:
        other = create_user(db, 'admin2@example.test', 'Second admin', PASSWORD, True)
    a = env['clients']['admin']
    assert a.patch(f'/api/admin/users/{other}', json={'active': False}).status_code == 200
    assert a.patch(f'/api/admin/users/{other}', json={'active': False}).status_code == 200


def test_blank_names_are_rejected_and_names_are_trimmed(env):
    a = env['clients']['admin']
    assert a.post('/api/workspaces', json={'name': '   '}).status_code == 422
    r = a.post('/api/workspaces', json={'name': '  Finance  '})
    assert r.status_code == 201 and r.json()['name'] == 'Finance'
    e = env['clients']['editor']
    assert e.post(f"/api/workspaces/{env['ws']}/projects", json={'name': ' ', 'document': {}}).status_code == 422


def _no_raise(env, role):
    c = env['clients'][role]
    other = TestClient(env['app'], base_url=env['settings'].origin, raise_server_exceptions=False)
    other.cookies = c.cookies; other.headers['X-CSRF-Token'] = c.headers['X-CSRF-Token']
    return other


def test_oversized_integers_return_422_not_500(env):
    a = _no_raise(env, 'admin')
    assert a.get(f"/api/workspaces/{env['ws']}/audit?before=99999999999999999999").status_code == 422
    p = project(env)
    e = _no_raise(env, 'editor')
    r = e.post(f"/api/workspaces/{env['ws']}/projects/{p['id']}/restore", json={'revision': 1, 'restore_revision': 2**70})
    assert r.status_code == 422


# ---------- jobs ----------

def test_replay_returns_stored_job_after_source_deleted(env):
    f = csv_file(env)
    body = dict(sql='SELECT * FROM t', sources=[{'file_id': f['id'], 'table': 't'}], key='replay-key-01')
    first = submit(env, **body); assert first.status_code == 201
    jid = first.json()['job']['id']
    with transaction(env['settings'], True) as db: db.execute("UPDATE jobs SET status='succeeded' WHERE id=?", (jid,))
    assert env['clients']['admin'].delete(f"/api/workspaces/{env['ws']}/files/{f['id']}").status_code == 200
    again = submit(env, **body)
    assert again.status_code == 200 and again.json()['job']['id'] == jid and again.json()['created'] is False


def test_retry_rejects_the_original_jobs_key(env):
    r = submit(env, sql='SELECT nope FROM nothing', key='same-key-0001'); jid = r.json()['job']['id']
    with transaction(env['settings'], True) as db: db.execute("UPDATE jobs SET status='failed' WHERE id=?", (jid,))
    r = env['clients']['editor'].post(f"/api/workspaces/{env['ws']}/jobs/{jid}/retry", headers={'Idempotency-Key': 'same-key-0001'})
    assert r.status_code == 409


def test_full_queue_skips_a_schedule_run_without_pausing_it(env):
    c = env['clients']['editor']; ws = env['ws']
    s = c.post(f'/api/workspaces/{ws}/schedules', json={'name': 's', 'job': {'sql': 'SELECT 1 AS v', 'sources': []},
                                                        'interval_seconds': 60, 'enabled': True}).json()
    for i in range(100):
        assert submit(env, key='fill-key-%04d' % i).status_code == 201
    with transaction(env['settings'], True) as db: db.execute('UPDATE schedules SET next_at=0 WHERE id=?', (s['id'],))
    Worker(env['settings']).tick()
    row = next(x for x in c.get(f'/api/workspaces/{ws}/schedules').json() if x['id'] == s['id'])
    assert row['enabled'] == 1 and row['next_at'] > time.time()


# ---------- sessions and origins ----------

def test_mfa_pending_user_can_revoke_other_sessions(tmp_path):
    s = Settings(tmp_path / 'd', require_mfa=True); initialize(s)
    with transaction(s, True) as db: create_user(db, 'u@example.test', 'U', PASSWORD)
    app = create_app(s)
    c1 = TestClient(app, base_url=s.origin); c2 = TestClient(app, base_url=s.origin)
    r1 = c1.post('/api/auth/login', json={'email': 'u@example.test', 'password': PASSWORD}); c1.headers['X-CSRF-Token'] = r1.json()['csrf']
    c2.post('/api/auth/login', json={'email': 'u@example.test', 'password': PASSWORD})
    other = next(x for x in c1.get('/api/auth/sessions').json() if not x['current'])['id']
    assert c1.delete(f'/api/auth/sessions/{other}').status_code == 200


def test_idle_sessions_are_not_listed(env):
    s = env['settings']; c = env['clients']['viewer']
    c2 = TestClient(env['app'], base_url=s.origin)
    c2.post('/api/auth/login', json={'email': 'viewer@example.test', 'password': PASSWORD})
    with transaction(s, True) as db:
        db.execute('UPDATE sessions SET last_seen=? WHERE user_id=? AND last_seen=(SELECT max(last_seen) FROM sessions WHERE user_id=?)',
                   (time.time() - s.idle_seconds - 60, env['ids']['viewer'], env['ids']['viewer']))
    assert len(c.get('/api/auth/sessions').json()) == 1


def test_ipv6_loopback_origin_is_served(tmp_path):
    s = Settings(tmp_path / 'd', origin='http://[::1]:8080'); initialize(s)
    assert TestClient(create_app(s), base_url=s.origin).get('/health/live').status_code == 200


def test_origin_is_normalised(monkeypatch, tmp_path):
    monkeypatch.setenv('DATAFORGE_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('DATAFORGE_ORIGIN', 'HTTPS://Data.Example.COM:443')
    assert Settings.from_env().origin == 'https://data.example.com'


# ---------- typed CSV runner ----------

def test_runner_rejects_python_only_number_forms():
    for value, kind in [('1_000', 'REAL'), ('nan', 'REAL'), ('\u0661\u0662', 'INTEGER'), ('\uff11.5', 'REAL')]:
        try: convert_value(value, kind)
        except ValueError: continue
        raise AssertionError(f'{value!r} was accepted as {kind}')
    assert convert_value(' 1.5 ', 'REAL') == 1.5 and convert_value('.5', 'REAL') == 0.5 and convert_value('1e3', 'REAL') == 1000.0


def test_runner_normalises_timestamps_for_sorting():
    assert convert_value('20240101T0900', 'TIMESTAMP') == '2024-01-01 09:00:00'
    assert convert_value('2024-01-01T10:00', 'TIMESTAMP') == '2024-01-01 10:00:00'


def _run_isolated(payload):
    # The runner sets CPU and memory limits on its own process, so run it the way the worker does.
    runner = Path(__file__).resolve().parent.parent / 'app' / 'runner.py'
    proc = subprocess.run([sys.executable, '-I', '-B', str(runner)], input=json.dumps(payload), capture_output=True, text=True, timeout=60)
    return json.loads(proc.stdout)


def test_runner_names_the_row_and_column_of_a_bad_value():
    import base64
    payload = {'sql': 'SELECT * FROM t', 'sources': [{'table': 't', 'types': {'v': 'REAL'},
               'content_base64': base64.b64encode(b'id,v\n1,2\n2,abc\n').decode()}]}
    out = _run_isolated(payload)
    assert out['ok'] is False and "Row 3, column 'v'" in out['error']


def test_runner_explains_a_stopped_query():
    payload = {'sql': 'WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT count(*) FROM r', 'sources': [], 'timeout': 1}
    out = _run_isolated(payload)
    assert out['ok'] is False and 'Query stopped' in out['error']


# ---------- pipeline compiler ----------

def _node(nid, kind, config=None, ports=None):
    return {'id': nid, 'type': kind, 'name': nid, 'position': {'x': 0, 'y': 0}, 'config': config or {}, 'ports': {'in': [], 'out': ports or []}}


def _compile(env, nodes, links, files, target='out'):
    bindings = {nid: csv_file(env, content, name=nid + '.csv')['id'] for nid, content in files.items()}
    doc = {'projectVersion': '1.0', 'project': {'id': 'x', 'name': 'P'},
           'mappings': [{'mapping': {'id': 'm1', 'name': 'M'}, 'nodes': nodes, 'links': links}], 'workflows': []}
    p = project(env, doc)
    root = f"/api/workspaces/{env['ws']}/projects/{p['id']}"
    body = {'revision': p['revision'], 'mapping_id': 'm1', 'target_id': target, 'bindings': bindings}
    return root, body


PORTS = [{'name': 'id', 'type': 'INTEGER'}, {'name': 'grp', 'type': 'VARCHAR'}, {'name': 'v', 'type': 'INTEGER'}]
SOURCE = 'id,grp,v\n1,a,10\n2,a,30\n3,b,20\n4,b,5\n'


def test_malformed_node_config_is_a_clear_422(env):
    nodes = [_node('s', 'csv_source', {}, PORTS), _node('x', 'sorter', {'keys': ['v']}), _node('out', 'csv_target')]
    root, body = _compile(env, nodes, [{'from': 's', 'to': 'x'}, {'from': 'x', 'to': 'out'}], {'s': SOURCE})
    r = env['clients']['editor'].post(root + '/compile', json=body)
    assert r.status_code == 422 and 'wrong shape' in r.json()['detail']


def test_sort_order_survives_a_join_before_the_preview_limit(env):
    nodes = [_node('s', 'csv_source', {}, PORTS),
             _node('d', 'csv_source', {}, [{'name': 'grp2', 'type': 'VARCHAR'}, {'name': 'label', 'type': 'VARCHAR'}]),
             _node('srt', 'sorter', {'keys': [{'column': 'v', 'direction': 'DESC'}]}),
             _node('j', 'joiner', {'conditions': [{'master': 'grp', 'detail': 'grp2'}]}),
             _node('out', 'preview_target', {'limit': 2})]
    links = [{'from': 's', 'to': 'srt'}, {'from': 'srt', 'to': 'j', 'toPort': 'master'}, {'from': 'd', 'to': 'j', 'toPort': 'detail'}, {'from': 'j', 'to': 'out'}]
    root, body = _compile(env, nodes, links, {'s': SOURCE, 'd': 'grp2,label\nb,B\na,A\n'})
    c = env['clients']['editor']
    r = c.post(root + '/run', json=body, headers={'Idempotency-Key': 'order-key-0001'})
    assert r.status_code == 201, r.text
    Worker(env['settings']).once()
    job = c.get(f"/api/workspaces/{env['ws']}/jobs/{r.json()['job']['id']}").json()
    assert job['status'] == 'succeeded'
    assert [row[2] for row in job['result']['rows']] == [30, 20]
