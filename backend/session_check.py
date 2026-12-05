"""5.6.1 isolated SQLite + deterministic native-protocol checks; NOT real LLM acceptance."""
import copy
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from types import SimpleNamespace as NS
from unittest.mock import patch
from fastapi.testclient import TestClient
from . import agent, db, sessions, tasks
from .init_data import initialize_demo
from .main import create_app


def rejected(fn, kind=ValueError):
    try:
        fn()
    except kind:
        return
    raise AssertionError('Expected rejection')


def dump_tasks(path):
    with db.connect(path) as conn:
        return [dict(r) for r in conn.execute('SELECT * FROM decision_tasks ORDER BY id')]


class Protocol:
    """Only substitutes OpenAI responses; real Task/Runtime/tools/persistence execute."""
    def __init__(self):
        self.requests = []
        self.lock = Lock()
        self.blocked = Event()
        self.release = Event()
        self.block_question = None

    def create(self, **kwargs):
        with self.lock:
            self.requests.append(copy.deepcopy(kwargs))
            serial = len(self.requests)
        messages = kwargs['messages']
        question = [m['content'] for m in messages if m['role'] == 'user'][-1]
        if question == self.block_question:
            self.blocked.set()
            assert self.release.wait(15), 'concurrency release timeout'
        calls = None
        if question == '等待补充':
            calls = [('ask_user', {'question':'请提供采食量','missing_information':['日采食量']})]
        elif question == '首问含图表':
            outputs = [json.loads(m['content']) for m in messages if m['role']=='tool']
            if not outputs:
                calls = [('execute_readonly_sql', {'sql':"SELECT batch_id,count FROM pig_batches WHERE batch_id='PG-001'"})]
            elif 'result_ref' in outputs[-1]:
                calls = [('set_result_presentation', {'items':[{'type':'metric','title':'存栏数量',
                    'source':{'mode':'single','groups':[{'datasets':[{'ref':outputs[-1]['result_ref'],'dataset':'rows'}]}]},'column':1,'row':0}]})]
        message = NS(content=None if calls else '确定性协议回答：'+question,
                     tool_calls=[NS(id=f'protocol-{serial}-{i}',type='function',function=NS(name=n,arguments=json.dumps(a))) for i,(n,a) in enumerate(calls)] if calls else None)
        if kwargs.get('stream'):
            fragments = [NS(index=i, id=c.id, type=c.type, function=c.function)
                         for i, c in enumerate(message.tool_calls or [])]
            return iter([NS(choices=[NS(index=0, finish_reason=None,
                         delta=NS(content=message.content, tool_calls=fragments))]),
                         NS(choices=[NS(index=0, finish_reason='tool_calls' if calls else 'stop', delta=NS())])])
        return NS(choices=[NS(finish_reason='tool_calls' if calls else 'stop',message=message)])


def legacy_migration(folder):
    path=folder/'legacy.sqlite3'
    # Construct the exact old task columns, including untouched arbitrary historical JSON.
    with sqlite3.connect(path) as c:
        c.execute("""CREATE TABLE decision_tasks (
          id TEXT PRIMARY KEY NOT NULL,title TEXT NOT NULL,status TEXT NOT NULL,
          created_at TEXT NOT NULL,updated_at TEXT NOT NULL,messages_json TEXT NOT NULL DEFAULT '[]',
          context_json TEXT NOT NULL DEFAULT '{}',loaded_skills_json TEXT NOT NULL DEFAULT '[]',
          tool_calls_json TEXT NOT NULL DEFAULT '[]',report TEXT,citations_json TEXT NOT NULL DEFAULT '[]')""")
        for i,status in enumerate(('completed','waiting_input','failed','running')):
            c.execute('INSERT INTO decision_tasks VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (f'old-{i}',f'原任务{i}',status,'2025-01-01','2025-01-02','[{"role":"user","content":"保留原消息"}]',
                 '{"presentation":{"version":1,"offset":0,"config":{"items":[]}},"presentation_offset":0}',
                 '["legacy_skill"]','[]','保留报告','[{"id":1,"content":"原引用"}]'))
    before=dump_tasks(path)
    db.init_db(path);after=dump_tasks(path)
    for old,new in zip(before,after):
        assert all(new[k]==v for k,v in old.items())
        assert new['session_id'] and new['turn_index']==1
    assert len({r['session_id'] for r in after})==4
    db.init_db(path);assert dump_tasks(path)==after and sessions.list_sessions(path=path)['total']==4
    # Initialization alone does not recover even legacy running tasks.
    assert tasks.load_task('old-3',path)['status']=='running'
    rejected(lambda:tasks.reply_task('old-1',{'answer':'继续'},path),ValueError)
    assert dump_tasks(path)==after
    with patch.object(agent,'run_agent',side_effect=AssertionError('history cannot execute')):
        assert sessions.session_detail(after[0]['session_id'],path)['tasks'][0]['report']=='保留报告'
    with db.connect(path) as c:
        assert not c.execute('PRAGMA foreign_key_check').fetchall()
        rejected(lambda:c.execute("INSERT INTO decision_tasks(id,title,status,created_at,updated_at) VALUES('orphan','x','completed','x','x')"),sqlite3.IntegrityError)
        rejected(lambda:c.execute("UPDATE decision_tasks SET session_id='missing' WHERE id='old-0'"),sqlite3.IntegrityError)
        rejected(lambda:c.execute("UPDATE decision_tasks SET turn_index=2 WHERE id='old-0'"),sqlite3.IntegrityError)
    print('PASS: additive old-task migration, exact old payloads retained, idempotency, FK/immutable membership, legacy compatibility and no initialization recovery.')


def main():
    with tempfile.TemporaryDirectory(prefix='xumu-session-') as folder:
        folder=Path(folder);legacy_migration(folder)
        path=folder/'app.sqlite3';initialize_demo(path)
        denied=agent.execute_tool('execute_readonly_sql',json.dumps({'sql':'SELECT * FROM decision_sessions'}),allowed_tools=agent.TOOL_REGISTRY,path=path)
        assert denied['status']=='error'
        # Removed input fields must be rejected before creating or resuming a Task.
        for key, value in (('attachments', [{'filename':'data.csv','content':'a\\n1'}]), ('temporary_data', {'weight_kg':70})):
            rejected(lambda:tasks._input({'question':'查询',key:value}))
            rejected(lambda:tasks._input({'answer':'补充',key:value},reply=True))
        protocol=Protocol()
        with patch.object(agent,'llm_config',return_value=('https://unused.invalid/v1','protocol-only','not-a-key')),patch.object(agent,'OpenAI') as factory:
            factory.return_value.__enter__.return_value=NS(chat=NS(completions=NS(create=protocol.create)))
            empty=sessions.create_session(path=path)
            assert empty['title']=='新会话' and not sessions.session_detail(empty['id'],path)['tasks'] and not protocol.requests
            first=sessions.create_task(empty['id'],{'question':'首问含图表'},path=path)
            assert first['turn_index']==1 and first['session_id']==empty['id'] and first['presentation']['items'][0]['value']==120
            snapshot=tasks.load_task(first['id'],path)
            second=sessions.create_task(empty['id'],{'question':'独立第二问'},path=path)
            assert second['id']!=first['id'] and second['turn_index']==2 and second['status']=='completed'
            assert tasks.load_task(first['id'],path)==snapshot
            internal=tasks.load_task(second['id'],path)
            assert internal['context']['runtime']['rounds']==1 and internal['context']['runtime']['tool_call_count']==0
            assert not internal['context'].get('presentation') and not internal['tool_calls']
            assert [m['content'] for m in internal['messages'] if m['role']=='user']==['独立第二问']
            assert '首问含图表' in json.dumps(protocol.requests[-1],ensure_ascii=False)  # 5.6.2 bounded historical dialogue only
            assert '首问含图表' not in json.dumps(internal['messages'],ensure_ascii=False)
            assert [t['turn_index'] for t in sessions.session_detail(empty['id'],path)['tasks']]==[1,2]
            assert sessions.session_detail(empty['id'],path)['title']=='首问含图表'
            for task in (first,second):rejected(lambda:tasks.reply_task(task['id'],{'answer':'不能覆盖'},path),sessions.SessionConflict)
            manual=sessions.create_session(path=path)
            sessions.rename_session(manual['id'],{'title':'新会话'},path)
            sessions.create_task(manual['id'],{'question':'不能覆盖手动标题'},path=path)
            assert sessions.session_detail(manual['id'],path)['title']=='新会话'
            sessions.rename_session(empty['id'],{'title':'长期会话'},path)
            assert sessions.list_sessions(q='长期会话',path=path)['total']==1
            assert len(sessions.list_sessions(limit=1,offset=1,path=path)['items'])==1
            assert sessions.list_sessions(path=path)['items'][0]['id']==empty['id']
            rejected(lambda:sessions.rename_session(empty['id'],{'title':'  '},path))
            rejected(lambda:sessions.create_task('missing',{'question':'不存在'},path),LookupError)
            rejected(lambda:sessions.create_task(empty['id'],{'question':'伪造归属','session_id':'other'},path))
            with patch.object(agent,'run_agent',side_effect=AssertionError('no history execution')):
                restored=sessions.session_detail(empty['id'],path)
                assert restored['tasks'][0]['presentation']==first['presentation']
            print('PASS: empty session, two independent Tasks/budgets, separate native messages with bounded historical context, preserved report/chart/logs, title ownership, search/order/pagination and read-only history.')

            waiting=tasks.create_task({'question':'等待补充'},path=path)
            saved=tasks.load_task(waiting['id'],path)
            assert waiting['status']=='waiting_input' and waiting['turn_index']==1
            rejected(lambda:sessions.create_task(waiting['session_id'],{'question':'绕过追问'},path),sessions.SessionConflict)
            resumed=tasks.reply_task(waiting['id'],{'answer':'补充完成'},path)
            assert resumed['id']==waiting['id'] and resumed['turn_index']==1 and resumed['status']=='completed'
            internal=tasks.load_task(resumed['id'],path)
            assert internal['messages'][:len(saved['messages'])]==saved['messages']
            assert internal['tool_calls'][:len(saved['tool_calls'])]==saved['tool_calls']
            assert internal['context']['skill_snapshot']==saved['context']['skill_snapshot']
            assert internal['context']['runtime']['rounds']==saved['context']['runtime']['rounds']+1

            # Block only the model request, proving the transaction ended before LLM work.
            def concurrent_call(create):
                protocol.blocked.clear();protocol.release.clear()
                if create:
                    sid=sessions.create_session(path=path)['id'];protocol.block_question='并发首问'
                    invoke=lambda:sessions.create_task(sid,{'question':'并发首问'},path=path)
                else:
                    current=tasks.create_task({'question':'等待补充'},path=path);sid=current['session_id'];protocol.block_question='并发补充'
                    invoke=lambda:tasks.reply_task(current['id'],{'answer':'并发补充'},path=path)
                with ThreadPoolExecutor(max_workers=3) as pool:
                    winner=pool.submit(invoke)
                    assert protocol.blocked.wait(10)
                    try:
                        rejected(invoke,sessions.SessionConflict)
                        rejected(lambda:sessions.create_task(sid,{'question':'重复新任务'},path),sessions.SessionConflict)
                        rejected(lambda:sessions.delete_session(sid,path),sessions.SessionConflict)
                        # Independent session can be written while model is waiting.
                        unrelated=sessions.create_session({'title':'并发独立会话'},path)
                        sessions.delete_session(unrelated['id'],path)
                    finally:protocol.release.set()
                    result=winner.result(timeout=15)
                assert result['status']=='completed'
                detail=sessions.session_detail(sid,path);assert len(detail['tasks'])==1
                assert sum([m['content'] for m in r['messages'] if m['role']=='user'][-1]==protocol.block_question for r in protocol.requests)==1
                protocol.block_question=None
            concurrent_call(True);concurrent_call(False)
            abandoned=tasks.create_task({'question':'等待补充'},path=path)
            sessions.delete_session(abandoned['session_id'],path)
            rejected(lambda:tasks.task_detail(abandoned['id'],path),LookupError)
            sessions.delete_session(empty['id'],path)
            rejected(lambda:tasks.task_detail(first['id'],path),LookupError)
            print('PASS: resume same Task/context, running/waiting guards, concurrent create/reply executes once, no model-held SQLite write lock, transactional session deletion.')

            waiting=tasks.create_task({'question':'等待补充'},path=path)
            # Real child processes, but no model calls: exit/block at on_started after persistence.
            code="""import os,sys
from backend import tasks
result=tasks.create_task({'question':'进程中断测试'},path=sys.argv[1],on_started=lambda t:(print(t['id'],flush=True),sys.stdin.read() if sys.argv[2]=='live' else None,os._exit(23)))
"""
            child=subprocess.run([sys.executable,'-c',code,str(path),'dead'],cwd=db.PROJECT_ROOT,capture_output=True,text=True)
            assert child.returncode==23,child.stderr
            dead_id=child.stdout.strip()
            # Add already-persisted log to prove recovery does not erase traces.
            with db.connect(path) as c:
                c.execute("UPDATE decision_tasks SET tool_calls_json=?,report=? WHERE id=?",('[{"name":"saved","result":{"value":7}}]','中断前已保存',dead_id))
            db.init_db(path);assert tasks.load_task(dead_id,path)['status']=='running'
            alive=subprocess.Popen([sys.executable,'-c',code,str(path),'live'],cwd=db.PROJECT_ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                live_id=alive.stdout.readline().strip();assert live_id
                with TestClient(create_app(path)) as client:
                    assert client.get('/api/health').status_code==200
                    assert tasks.load_task(dead_id,path)['status']=='failed'
                    assert tasks.load_task(live_id,path)['status']=='running'
                    assert tasks.load_task(waiting['id'],path)['status']=='waiting_input'
                    interrupted=tasks.load_task(dead_id,path)
                    assert interrupted['report']=='中断前已保存' and interrupted['tool_calls'][0]['result']['value']==7
                    assert '执行中断' in interrupted['context']['runtime']['error']
                    recovered=sessions.create_task(interrupted['session_id'],{'question':'中断后新问'},path=path)
                    assert recovered['turn_index']==2
                    rejected(lambda:tasks.reply_task(dead_id,{'answer':'不允许覆盖失败任务'},path),sessions.SessionConflict)
                    assert tasks.reply_task(waiting['id'],{'answer':'重启后补充'},path)['status']=='completed'
                    # A second worker/server for this DB cannot acquire the lifespan lock.
                    with sessions.server_lock(folder/'different.sqlite3'):pass
                    rejected(lambda:enter_lock(path),RuntimeError)
                    lock_probe=subprocess.run([sys.executable,'-c','from backend import sessions; import sys\nwith sessions.server_lock(sys.argv[1]): pass',str(path)],cwd=db.PROJECT_ROOT,capture_output=True,text=True)
                    assert lock_probe.returncode!=0 and '单worker' in lock_probe.stderr
                    api_checks(client,path)
            finally:
                alive.terminate();alive.wait(timeout=5)
            with TestClient(create_app(path)):
                assert tasks.load_task(live_id,path)['status']=='failed'
            # Unknown ownership must not be guessed dead even at startup.
            with TestClient(create_app(folder/'legacy.sqlite3')) as client:
                assert tasks.load_task('old-3',folder/'legacy.sqlite3')['status']=='running'
            print('PASS: real exited-process recovery only at startup, saved traces retained, live process protected, waiting survives restart, single-server lock, legacy unknown owners preserved.')
        with db.connect(path) as c:
            assert not c.execute('PRAGMA foreign_key_check').fetchall()
            assert c.execute("SELECT COUNT(*) FROM decision_tasks WHERE session_id IS NULL OR turn_index IS NULL").fetchone()[0]==0
    print('All session checks passed. Temporary databases removed; no real LLM/Embedding calls or formal database changes.')


def enter_lock(path):
    with sessions.server_lock(path):pass


def api_checks(client,path):
    session=client.post('/api/decision/sessions').json();sid=session['id']
    assert session['title']=='新会话'
    first=client.post(f'/api/decision/sessions/{sid}/tasks',json={'question':'API首问'});assert first.status_code==201
    task=first.json();assert task['session_id']==sid and task['turn_index']==1
    stream=client.post(f'/api/decision/sessions/{sid}/tasks/stream',json={'question':'API第二问'})
    assert stream.status_code==200 and 'event: task_started' in stream.text and 'event: completed' in stream.text
    assert f'"session_id": "{sid}"' in stream.text
    detail=client.get(f'/api/decision/sessions/{sid}').json();assert [t['turn_index'] for t in detail['tasks']]==[1,2]
    assert client.patch(f'/api/decision/sessions/{sid}',json={'title':'HTTP重命名'}).status_code==200
    assert client.get('/api/decision/sessions',params={'q':'HTTP重命名','limit':1}).json()['total']==1
    assert client.post('/api/decision/sessions/missing/tasks',json={'question':'无对象'}).status_code==404
    assert client.post(f'/api/decision/sessions/{sid}/tasks',json={'question':'伪造','turn_index':99}).status_code==422
    assert client.post(f"/api/decision/tasks/{task['id']}/reply",json={'answer':'覆盖'}).status_code==409
    legacy=client.post('/api/decision/tasks',json={'question':'旧接口'});assert legacy.status_code==201
    assert client.get('/api/decision/tasks').status_code==200
    assert client.get('/api/decision/tasks/'+legacy.json()['id']).json()['session_id']
    wait=client.post('/api/decision/tasks',json={'question':'等待补充'}).json()
    assert client.post(f"/api/decision/sessions/{wait['session_id']}/tasks",json={'question':'绕过'}).status_code==409
    stream=client.post(f"/api/decision/tasks/{wait['id']}/reply/stream",json={'answer':'HTTP补充'})
    assert 'event: completed' in stream.text and wait['id'] in stream.text
    old_stream=client.post('/api/decision/tasks/stream',json={'question':'旧SSE'});assert 'event: completed' in old_stream.text
    assert client.delete(f'/api/decision/sessions/{sid}').status_code==204
    assert client.get('/api/decision/tasks/'+task['id']).status_code==404
    assert client.get(f'/api/decision/sessions/{sid}').status_code==404
    print('PASS: Session HTTP create/list/search/detail/rename/delete/tasks/SSE, 404/409/422, original Task/list/detail/reply/SSE compatibility.')


if __name__=='__main__':main()
