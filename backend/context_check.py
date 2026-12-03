"""5.6.2 focused checks; deterministic protocol only, no real model/Embedding calls."""
import copy
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from . import agent, context_builder as cb, db, presentation, sessions, tasks, tools
from .init_data import initialize_demo
from .session_check import rejected


def main():
    with tempfile.TemporaryDirectory(prefix='xumu-context-') as folder:
        path=Path(folder)/'app.sqlite3';initialize_demo(path)
        session=sessions.create_session(path=path);sid=session['id'];requests=[]
        def completion(**kwargs):
            requests.append(copy.deepcopy(kwargs));messages=kwargs['messages']
            q=[m['content'] for m in messages if m['role']=='user'][-1]
            outputs=[json.loads(m['content']) for m in messages if m['role']=='tool']
            calls=[]
            if q=='第一问' and not outputs:
                calls=[('analyze_growth',{'batch_id':b,'start':'2026-08-08','end':'2026-08-15'}) for b in ('PG-004','PG-005','PG-006')]
            elif q=='第二问' and not outputs:
                calls=[('analyze_nutrition',{'batch_id':b,'start':'2026-08-09','end':'2026-08-15'}) for b in ('PG-004','PG-005','PG-006')]
            elif q=='第三问' and not outputs:
                calls=[('get_session_result',{'result_refs':refs})]
            elif q=='第三问' and outputs[-1].get('results'):
                entries=outputs[-1]['results']
                groups=[{'datasets':[{'ref':e['result_ref'],'dataset':'metrics'} for e in entries if e['tool']==name]} for name in ('analyze_growth','analyze_nutrition')]
                calls=[('set_result_presentation',{'items':[{'type':'bar','title':'历史联合图','source':{'mode':'join','groups':groups,'on':[{'left':'batch_id','right':'batch_id'}]},'category':'left.batch_id','series':[{'column':'left.adg_kg_head_day'},{'column':'right.crude_protein_g_head_day','axis':1}]}]})]
            elif q=='暂停':calls=[('ask_user',{'question':'请确认继续'})]
            return NS(choices=[NS(finish_reason='tool_calls' if calls else 'stop',message=NS(content=None if calls else 'PG-004、PG-005、PG-006；生长端点8月8日至15日，营养自然日8月9日至15日。',tool_calls=[NS(id=f'c-{len(requests)}-{i}',type='function',function=NS(name=n,arguments=json.dumps(a))) for i,(n,a) in enumerate(calls)] or None))])
        with patch.object(agent,'llm_config',return_value=('https://unused.invalid','protocol-only','no-key')),patch.object(agent,'OpenAI') as factory:
            factory.return_value.__enter__.return_value=NS(chat=NS(completions=NS(create=completion)))
            first=sessions.create_task(sid,{'question':'第一问'},path=path)
            second=sessions.create_task(sid,{'question':'第二问'},path=path)
            assert first['status']==second['status']=='completed'
            before=[tasks.load_task(t['id'],path) for t in (first,second)]
            refs=[c['result_ref'] for t in (first,second) for c in t['tool_calls'] if c.get('result_ref')]
            third=sessions.create_task(sid,{'question':'第三问'},path=path)
            assert third['status']=='completed',third['error']
            state=tasks.load_task(third['id'],path);view=third['presentation']['items'][0]
            assert view['categories']==['PG-004','PG-005','PG-006'] and len(view['axes'])==2 and len(view['sources'])==6
            assert view['series'][0]['values']==[.54,.6,.58]
            assert view['series'][1]['values']==[t['result']['metrics']['crude_protein_g_head_day']['mean'] for t in second['tool_calls']]
            assert all(s['source_task_id'] in {first['id'],second['id']} and s['read_tool_call_id'] for s in view['sources'])
            assert [tasks.load_task(t['id'],path) for t in (first,second)]==before
            assert all(c['name'] in ('get_session_result','set_result_presentation') for c in third['tool_calls'])
            assert not any('同一会话历史资料' in (m.get('content') or '') for m in state['messages'])
            third_requests=[r for r in requests if [m['content'] for m in r['messages'] if m['role']=='user'][-1]=='第三问']
            assert all(sum('同一会话历史资料' in (m.get('content') or '') for m in r['messages'])==1 for r in third_requests)
            assert all(r['messages'][1]['role']=='user' for r in third_requests)
            with patch.object(tools,'analyze_growth',side_effect=AssertionError('history cannot rerun')),patch.object(agent,'run_agent',side_effect=AssertionError('history cannot rerun')):
                assert tasks.task_detail(third['id'],path)['presentation']==third['presentation']
            # Grant removal/reply offset means raw historical refs cannot bypass normal isolation.
            plan=state['context']['presentation']['config']['items']
            rejected(lambda:presentation.set_result_presentation(items=plan,logs=state['tool_calls'],context={'presentation_offset':0}))
            old=copy.deepcopy(state['context']);old['presentation_offset']=len(state['tool_calls'])
            rejected(lambda:presentation.set_result_presentation(items=plan,logs=state['tool_calls'],context=old))
            foreign=sessions.create_session(path=path)
            foreign_task=sessions.create_task(foreign['id'],{'question':'外部'},path=path)
            rejected(lambda:cb.get_session_result(result_refs=refs[:1],current_task_id=foreign_task['id'],path=path))
            rejected(lambda:cb.get_session_result(result_refs=['missing'],current_task_id=third['id'],path=path))
            rejected(lambda:cb.get_session_result(result_refs=[],task_id=first['id'],current_task_id=foreign_task['id'],path=path))
            index=cb.get_session_result(result_refs=[],task_id=first['id'],current_task_id=third['id'],path=path)
            assert len(index['index'])==3 and not state['tool_calls'][0]['result'].get('result_ref')
            assert not any('rows' in d for e in index['index'] for d in e['datasets'])
            with patch.object(cb,'READ_MAX_BYTES',10):rejected(lambda:cb.get_session_result(result_refs=refs,current_task_id=third['id'],path=path))
            rejected(lambda:cb.SessionResultInput(result_refs=['x']*2))
            rejected(lambda:cb.SessionResultInput(result_refs=[str(i) for i in range(7)]))
            # Explicit stale/failed/partial task checks. Restore rows afterwards.
            with db.connect(path) as c:c.execute("UPDATE decision_tasks SET status='failed' WHERE id=?",(first['id'],))
            rejected(lambda:cb.get_session_result(result_refs=refs[:1],current_task_id=third['id'],path=path))
            with db.connect(path) as c:c.execute("UPDATE decision_tasks SET status='completed' WHERE id=?",(first['id'],))
            ctx=copy.deepcopy(before[0]['context']);ctx['limited_conclusion']=True
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET context_json=? WHERE id=?',(json.dumps(ctx),first['id']))
            rejected(lambda:cb.get_session_result(result_refs=refs[:1],current_task_id=third['id'],path=path))
            ctx['limited_conclusion']=False;ctx['presentation_offset']=len(first['tool_calls'])
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET context_json=? WHERE id=?',(json.dumps(ctx),first['id']))
            rejected(lambda:cb.get_session_result(result_refs=refs[:1],current_task_id=third['id'],path=path))
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET context_json=? WHERE id=?',(json.dumps(before[0]['context']),first['id']))
            broken=copy.deepcopy(before[0]['tool_calls']);broken[0]['status']='error'
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET tool_calls_json=? WHERE id=?',(json.dumps(broken),first['id']))
            rejected(lambda:cb.get_session_result(result_refs=refs[:1],current_task_id=third['id'],path=path))
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET tool_calls_json=? WHERE id=?',(json.dumps(before[0]['tool_calls']),first['id']))
            # Old citation IDs cannot overwrite the current catalog; only actual source snapshots register.
            source={'standard_id':'REF-CHECK','metric':'crude_protein_pct','unit':'%','source_url':'https://example.org/standard','lower':14,'upper':14,'citation_id':91,'citation_label':'[91]'}
            imported=cb.without_citations(source);catalog=[{'id':1,'label':'[1]','kind':'other'}]
            agent.number_sources(imported,catalog)
            assert imported['citation_id']==2 and len(catalog)==2 and source['citation_id']==91
            print('PASS: three isolated Tasks, real professional values, explicit historical reads, six-source join/two axes, original refs/tasks, restore without execution, grants/offset/session isolation and size caps.')

            # Sliding window uses complete Tasks, never rewrites history, no historical source IDs.
            with db.connect(path) as c:c.execute('UPDATE decision_tasks SET report=? WHERE id=?',('历史回答[1]及[2,3]',second['id']))
            for i in range(6):sessions.create_task(sid,{'question':f'近期问题{i}'},path=path)
            waiting=sessions.create_task(sid,{'question':'暂停'},path=path)
            before_resume=tasks.load_task(waiting['id'],path)
            older=cb.get_session_result(result_refs=refs[:1],current_task_id=waiting['id'],path=path)
            assert older['results'][0]['task_id']==first['id']
            paged=cb.get_session_result(result_refs=[],offset=5,current_task_id=waiting['id'],path=path)
            assert any(e['result_ref'] in refs for e in paged['index'])
            history=before_resume['context']['session_history'];assert len(history['blocks'])==5
            original_rows=[]
            with db.connect(path) as c:original_rows=[tuple(r) for r in c.execute('SELECT * FROM decision_tasks')]
            cfg=cb.limits()
            with patch.object(cb,'limits',return_value=cfg|{'HISTORY_TASK_WINDOW':20,'HISTORY_TEXT_BYTES':400}):
                small=cb.build(waiting['id'],path);assert cb.size(small['blocks'])<=400
            wide=cb.build(third['id'],path)
            assert '[1]' not in json.dumps(wide['blocks'],ensure_ascii=False) and '历史来源编号已隔离' in json.dumps(wide['blocks'],ensure_ascii=False)
            with db.connect(path) as c:assert [tuple(r) for r in c.execute('SELECT * FROM decision_tasks')]==original_rows
            resumed=tasks.reply_task(waiting['id'],{'answer':'继续'},path)
            assert tasks.load_task(resumed['id'],path)['context']['session_history']==history
            last=requests[-1];assert sum('同一会话历史资料' in (m.get('content') or '') for m in last['messages'])==1
            assert tasks.load_task(resumed['id'],path)['messages'][:len(before_resume['messages'])]==before_resume['messages']
            base={'model':'test','messages':[{'role':'system','content':'system'},{'role':'user','content':'current'},{'role':'assistant','tool_calls':[{'id':'x'}]},{'role':'tool','tool_call_id':'x','content':'完整工具响应'}]}
            with patch.object(cb,'limits',return_value=cfg|{'LLM_REQUEST_MAX_BYTES':cb.size(base)+10}):
                request,usage=cb.model_request(base,history);assert request==base and usage['history_tasks']==0
            with patch.object(cb,'limits',return_value=cfg|{'LLM_REQUEST_MAX_BYTES':10}):
                count=len(requests);failed=sessions.create_task(sid,{'question':'超限'},path=path)
                assert failed['status']=='failed' and '安全预算' in failed['error'] and len(requests)==count
            clean=cb.without_citations({'citation_id':7,'nested':[{'citation_label':'[7]','value':2}]})
            assert clean=={'nested':[{'value':2}]} and cb.without_citations(clean)==clean
            print('PASS: five-Task sliding window, complete-block UTF-8 trimming, unchanged database, source-number isolation, resume no duplicate injection, whole-request cap and no split tool batches.')
    print('All context checks passed; protocol stand-in only; temporary database removed.')


if __name__=='__main__':main()
