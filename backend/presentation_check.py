"""Focused 5.5 checks. Real seeded business results; protocol stand-in only for task lifecycle.

No model/network calls. Real model/browser evidence is recorded separately in docs/验收.
"""
import copy
import json
from zipfile import ZipFile
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from . import agent, db, presentation as p, presentation_data as data, tasks, tools, text_to_sql, standards
from .init_data import initialize_demo, DEFAULT_ARCHIVE


def rejected(fn):
    try: fn()
    except ValueError: return
    raise AssertionError('Expected invalid presentation rejection')


def source(*refs, mode='single', on=None):
    groups=[{'datasets':[{'ref':r,'dataset':d} for r,d in group]} for group in refs]
    return {'mode':mode,'groups':groups,**({'on':on} if on else {})}


def main():
    with tempfile.TemporaryDirectory(prefix='xumu-presentation-') as folder:
        path=Path(folder)/'app.sqlite3';initialize_demo(path)
        with ZipFile(DEFAULT_ARCHIVE) as package:
            standards.import_standards(package.read('03_参考标准/reference_standards.csv'),path)
        logs=[]
        def record(name, args):
            result=getattr(tools,name)(**args,path=path) if name!='execute_readonly_sql' else text_to_sql.execute_readonly_sql(**args,path=path)
            ref='r_check_'+str(len(logs))
            logs.append({'name':name,'arguments':args,'status':'success','tool_call_id':'call_'+ref,'result_ref':ref,'result':result})
            return ref
        def show(item):return p.validate({'items':[item]},logs)['items'][0]
        def metric(ref,dataset,column,row=0):return {'type':'metric','title':'实际指标','source':source([(ref,dataset)]),'column':column,'row':row}
        def table(ref,dataset,columns):return {'type':'table','title':'实际数据','source':source([(ref,dataset)]),'columns':[{'column':c} for c in columns]}
        def chart(src,category,series,kind='bar'):return {'type':kind,'title':'真实结果比较','source':src,'category':category,'series':series}
        sql=record('execute_readonly_sql',{'sql':'SELECT house_id AS x, current_count AS x, NULL AS missing FROM pig_houses ORDER BY house_id'})
        item=table(sql,'rows',[0,1,2]);resolved=show(item)
        assert resolved['fields'][0]['label']==resolved['fields'][1]['label']=='x'
        assert resolved['rows'][0][0]=='A01' and resolved['rows'][0][1]>0 and resolved['rows'][0][2] is None
        assert show(metric(sql,'rows',2))['value'] is None
        rejected(lambda:show(metric(sql,'rows',1,499)));rejected(lambda:show(metric(sql,'rows',80)))
        for ref in ['not-found','r_other_task','../../secret']:rejected(lambda:show(metric(ref,'rows',1)))
        rejected(lambda:p.validate({'items':[item]},logs,offset=1))
        failed=copy.deepcopy(logs[0]);failed.update(status='error',result_ref='r_failed');logs.append(failed)
        rejected(lambda:show(metric('r_failed','rows',1)))
        empty=record('execute_readonly_sql',{'sql':'SELECT house_id,current_count FROM pig_houses WHERE current_count < 0'})
        assert show(table(empty,'rows',[0,1]))['rows']==[]
        rejected(lambda:show(chart(source([(empty,'rows')]),0,[{'column':1}])))
        truncated=record('execute_readonly_sql',{'sql':'SELECT record_id, temperature_c FROM environment_records'})
        assert logs[-1]['result']['truncated'] and any('截断' in s for s in show(table(truncated,'rows',[0,1]))['notes'])
        nulls=record('execute_readonly_sql',{'sql':"SELECT date, digestible_energy_mj_kg FROM feeding_records WHERE batch_id='PG-001' ORDER BY date DESC"})
        if all(r[1] is None for r in logs[-1]['result']['rows']):
            rejected(lambda:show(chart(source([(nulls,'rows')]),0,[{'column':1}],'line')))
        line=record('execute_readonly_sql',{'sql':"SELECT date, avg_weight_kg FROM growth_records WHERE batch_id='PG-001' ORDER BY date DESC"})
        ordered=show(chart(source([(line,'rows')]),0,[{'column':1}],'line'))
        original=logs[-1]['result']['rows']
        assert list(zip(ordered['categories'],ordered['series'][0]['values']))==sorted(map(tuple,original))
        assert ordered['row_sources'][0][0]['row']==len(original)-1
        wrong=chart(source([(sql,'rows')]),0,[{'column':1}],'line');rejected(lambda:show(wrong))
        gs=[];ns=[]
        for batch in ('PG-004','PG-005','PG-006'):
            gs.append(record('analyze_growth',{'batch_id':batch,'start':'2026-08-08','end':'2026-08-15'}))
            ns.append(record('analyze_nutrition',{'batch_id':batch,'start':'2026-08-09','end':'2026-08-15'}))
        join=source([(r,'metrics') for r in gs],[(r,'metrics') for r in ns],mode='join',on=[{'left':'batch_id','right':'batch_id'}])
        combined=chart(join,'left.batch_id',[{'column':'left.adg_kg_head_day'},{'column':'right.crude_protein_g_head_day','axis':1}])
        valid=show(combined)
        assert valid['categories']==['PG-004','PG-005','PG-006'] and len(valid['axes'])==2 and len(valid['sources'])==6
        for i,(g,n) in enumerate(zip(gs,ns)):
            growth=next(c['result'] for c in logs if c.get('result_ref')==g)
            nutrition=next(c['result'] for c in logs if c.get('result_ref')==n)
            assert valid['series'][0]['values'][i]==growth['adg_kg_head_day']
            assert valid['series'][1]['values'][i]==nutrition['metrics']['crude_protein_g_head_day']['mean']
            assert len(valid['row_sources'][i])==2
        wrong=copy.deepcopy(combined);wrong['series'][1]['axis']=0;rejected(lambda:show(wrong))
        wrong=copy.deepcopy(combined);wrong['series'][1]['axis']=2;rejected(lambda:show(wrong))
        missing=copy.deepcopy(combined);missing['source']['groups'][1]['datasets'].pop()
        assert show(missing)['series'][1]['values'][-1] is None
        duplicate=record('analyze_nutrition',{'batch_id':'PG-004','start':'2026-08-09','end':'2026-08-15'})
        wrong=copy.deepcopy(combined);wrong['source']['groups'][1]['datasets'].append({'ref':duplicate,'dataset':'metrics'})
        rejected(lambda:show(wrong))
        wrong['source']['groups'][0]['datasets']*=2;rejected(lambda:show(wrong))
        prior=record('analyze_nutrition',{'batch_id':'PG-004','start':'2026-08-02','end':'2026-08-08'})
        wrong=copy.deepcopy(combined);wrong['source']['groups'][1]['datasets'][0]['ref']=prior;rejected(lambda:show(wrong))
        # Proven historical many-batches-to-one-house relationship, no aggregation.
        e=record('analyze_environment',{'house_id':'A03','start':'2026-08-09','end':'2026-08-15','stage':'fattening'})
        envjoin=source([(r,'metrics') for r in (ns[0],ns[2])],[(e,'statistics')],mode='join',on=[{'left':'house_id','right':'house_id'}])
        eh=show(chart(envjoin,'left.batch_id',[{'column':'left.crude_protein_g_head_day'},{'column':'right.temperature_c_mean','axis':1}]))
        assert len(eh['categories'])==2 and eh['series'][1]['values'][0]==eh['series'][1]['values'][1]
        assert any('共享猪舍' in s for s in eh['notes'])
        maxitem=metric(e,'statistics','temperature_c_max');maxitem['title']='全天最高温度';rejected(lambda:show(maxitem))
        maxtable=table(e,'statistics',['temperature_c_max']);maxtable['columns'][0]['label']='全天最高温度';rejected(lambda:show(maxtable))
        invalid=record('analyze_growth',{'batch_id':'PG-008','start':'2026-08-01','end':'2026-08-15'})
        assert show(metric(invalid,'metrics','adg_kg_head_day'))['value'] is None
        rejected(lambda:show(chart(source([(invalid,'metrics')]),'batch_id',[{'column':'adg_kg_head_day'}])))
        n=record('analyze_nutrition',{'batch_id':'PG-001','start':'2026-08-09','end':'2026-08-15'})
        ct=show(table(n,'comparisons',['metric','actual_mean','target','difference','difference_unit']))
        cp=next(r for r in ct['rows'] if r[0]=='crude_protein_pct');assert cp[1:]==[13,14,-1,'百分点']
        ly=next(r for r in ct['rows'] if r[0]=='total_lysine_pct');assert ly[2] is None
        energy=next(r for r in ct['rows'] if r[0]=='digestible_energy_mj_kg');assert energy[1] is None and energy[2]==13.02
        assert ct['row_units'][0][3]=='百分点'
        f1=record('estimate_market_days',{'batch_id':'PG-004','start':'2026-08-08','end':'2026-08-15','target_weight_kg':110})
        f2=record('estimate_market_days',{'batch_id':'PG-005','start':'2026-08-08','end':'2026-08-15','target_weight_kg':110})
        forecast=chart(source([(f1,'forecast'),(f2,'forecast')],mode='append'),'batch_id',[{'column':'estimated_days'}])
        assert show(forecast)['series'][0]['values']==[33,28]
        f3=record('estimate_market_days',{'batch_id':'PG-005','start':'2026-08-08','end':'2026-08-15','target_weight_kg':120})
        forecast['source']['groups'][0]['datasets'][1]['ref']=f3;rejected(lambda:show(forecast))
        # Corrupt saved metadata to exercise unit/stage/key guards, not real-model evidence.
        original_adapt=p.adapt
        def altered(call):
            datasets=original_adapt(call)
            if call.get('result_ref')==ns[1]:datasets[0]['fields'][5]['unit']='incompatible'
            return datasets
        with patch.object(p,'adapt',altered):rejected(lambda:show(combined))
        def altered_stage(call):
            datasets=original_adapt(call)
            if call.get('result_ref')==ns[1]:datasets[0]['contexts'][0]['stage']='nursery'
            return datasets
        with patch.object(p,'adapt',altered_stage):rejected(lambda:show(combined))
        # Date-only joins still require a verified common object and cohort.
        date_sql="SELECT batch_id,date,avg_weight_kg,'2026-08-09' AS period_start,'2026-08-15' AS period_end FROM growth_records WHERE batch_id='PG-004' AND date BETWEEN '2026-08-09' AND '2026-08-15'"
        d1=record('execute_readonly_sql',{'sql':date_sql});d2=record('execute_readonly_sql',{'sql':date_sql})
        datejoin=source([(d1,'rows')],[(d2,'rows')],mode='join',on=[{'left':1,'right':1}])
        rejected(lambda:show(chart(datejoin,'left.c1',[{'column':'left.c2'}],'line')))
        no_object=record('execute_readonly_sql',{'sql':"SELECT date,avg_weight_kg,'2026-08-09' AS period_start,'2026-08-15' AS period_end FROM growth_records WHERE batch_id='PG-004' AND date BETWEEN '2026-08-09' AND '2026-08-15'"})
        datejoin=source([(no_object,'rows')],[(no_object,'rows')],mode='join',on=[{'left':0,'right':0}])
        rejected(lambda:show(chart(datejoin,'left.c0',[{'column':'left.c1'}],'line')))
        for malicious in [{'values':[1,2]},{'javascript':'alert(1)'},{'option':{}},{'path':'/etc/passwd'}]:
            rejected(lambda:p.validate({'items':[item|malicious]},logs))
        rejected(lambda:p.validate({'items':[item|{'type':'pie'}]},logs))
        rejected(lambda:p.validate({'items':[item|{'title':'<script>alert(1)</script>'}]},logs))
        for items in [[combined]*3,[item]*2,[metric(n,'metrics','crude_protein_pct')]*5]:rejected(lambda:p.validate({'items':items},logs))
        context={'presentation_offset':0}
        for items in [[combined],[item],[]]:
            p.set_result_presentation(items=items,logs=logs,context=context)
            assert len(p.restore(context,logs)['items'])==len(items)
        p.set_result_presentation(items=[combined],logs=logs,context=context)
        before=copy.deepcopy(context)
        rejected(lambda:p.set_result_presentation(items=[item|{'column':90}],logs=logs,context=context));assert context==before
        with patch.object(tools,'analyze_growth',side_effect=AssertionError('must not rerun')),patch.object(text_to_sql,'execute_readonly_sql',side_effect=AssertionError('must not rerun')):
            assert p.restore(context,logs)['items'][0]==valid
        assert p.restore({},logs) is None
        context['presentation_offset']=len(logs);rejected(lambda:p.restore(context,logs))
        print('PASS: actual SQL/professional adapters, reference isolation, NULL/empty/truncation, positions, source provenance, append/join/cardinality/history/units, two axes, limits and atomic replacement.')

        # Native protocol stand-in ONLY tests the actual runtime and task persistence.
        requests=[];old_ref=None
        def completion(**kwargs):
            nonlocal old_ref
            requests.append(kwargs);step=len(requests)
            wrapped=[json.loads(m['content']) for m in kwargs['messages'] if m['role']=='tool' and 'result_ref' in m['content']]
            if step in (1,4):calls=[('analyze_nutrition',{'batch_id':'PG-001','start':'2026-08-09','end':'2026-08-15'})]
            elif step==2:
                old_ref=wrapped[-1]['result_ref'];calls=[('set_result_presentation',{'items':[metric(old_ref,'metrics','crude_protein_g_head_day')]})]
            elif step==3:calls=[('ask_user',{'question':'请确认继续'})]
            elif step==5:calls=[('set_result_presentation',{'items':[metric(old_ref,'metrics','crude_protein_g_head_day')]})]
            elif step==6:calls=[('set_result_presentation',{'items':[metric(wrapped[-1]['result_ref'],'metrics','crude_protein_g_head_day')]})]
            else:return NS(choices=[NS(finish_reason='stop',message=NS(content='依据真实计算完成报告。',tool_calls=None))])
            return NS(choices=[NS(finish_reason='tool_calls',message=NS(content=None,tool_calls=[NS(id=f'protocol-{step}-{i}',type='function',function=NS(name=n,arguments=json.dumps(a))) for i,(n,a) in enumerate(calls)]))])
        client=NS(chat=NS(completions=NS(create=completion)))
        with patch.object(agent,'llm_config',return_value=('https://unused.invalid/v1','protocol-only','not-a-key')),patch.object(agent,'OpenAI') as factory:
            factory.return_value.__enter__.return_value=client
            waiting=tasks.create_task({'question':'展示营养并等确认'},path=path)
            assert waiting['status']=='waiting_input' and waiting['presentation']['items'][0]['value']==273
            started=[]
            final=tasks.reply_task(waiting['id'],{'answer':'继续'},path=path,on_started=started.append)
            assert started[0]['presentation'] is None and final['status']=='completed' and final['report']
            assert final['id']==waiting['id'] and final['presentation']['items'][0]['value']==273
            errors=[c for c in final['tool_calls'] if c['status']=='error'];assert len(errors)==1 and errors[0]['result']['code']=='invalid_presentation'
            assert all(set(r['available_tools'])==set(agent.TOOL_REGISTRY) for r in final['round_tools'])
            with patch.object(agent,'run_agent',side_effect=AssertionError('history must not execute')):
                assert tasks.task_detail(final['id'],path)['presentation']==final['presentation']
            with db.connect(path) as conn:
                conn.execute("UPDATE decision_tasks SET context_json='{}' WHERE id=?",(final['id'],))
            assert tasks.task_detail(final['id'],path)['presentation'] is None
        print('PASS: real task paths with explicit protocol stand-in: no Skill gating, failed plan preserves report, reply invalidates old refs/config, new plan, direct history restore and legacy history.')
    print('All presentation checks passed; temporary database removed. No real-model claims in this script.')


if __name__=='__main__':main()
