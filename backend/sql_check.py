"""Deterministic stage 5.2 queries/security checks; disposable database, no model mocks."""
import json
import math
from pathlib import Path
import tempfile
from statistics import mean
from . import db, tools, text_to_sql as sql, agent
from .init_data import initialize_demo

# Test query only: not an Agent template or a runtime route.
PRODUCTION_QUERY = """
WITH periods(label,s,e) AS (VALUES ('previous','2026-08-01','2026-08-08'),('current','2026-08-08','2026-08-15')),
history AS (
 SELECT p.label,h.batch_id,
 SUM(julianday(MIN(h.end_date,p.e))-julianday(MAX(h.start_date,p.s))+1) covered,
 COUNT(*) segments,COUNT(h.cohort_id) known,COUNT(DISTINCT h.cohort_id) cohorts,
 MIN(h.growth_stage) min_stage,MAX(h.growth_stage) max_stage
 FROM periods p JOIN batch_history_periods h ON h.start_date<=p.e AND h.end_date>=p.s
 GROUP BY p.label,h.batch_id
), heads AS (
 SELECT p.label,g.batch_id,g.count FROM periods p JOIN growth_records g ON g.date BETWEEN p.s AND p.e
 UNION ALL SELECT p.label,f.batch_id,f.count FROM periods p JOIN feeding_records f ON f.date>p.s AND f.date<=p.e
), head_stats AS (SELECT label,batch_id,MIN(count) nmin,MAX(count) nmax FROM heads GROUP BY label,batch_id),
feed AS (SELECT p.label,f.batch_id,SUM(f.total_feed_kg) feed,AVG(f.feed_kg_per_head_day) intake,COUNT(*) days
 FROM periods p JOIN feeding_records f ON f.date>p.s AND f.date<=p.e GROUP BY p.label,f.batch_id)
SELECT p.label,b.batch_id,(g1.avg_weight_kg-g0.avg_weight_kg)/(julianday(p.e)-julianday(p.s)) adg,
 f.intake, f.days,
 CASE WHEN f.days=julianday(p.e)-julianday(p.s) AND g1.avg_weight_kg>g0.avg_weight_kg
 THEN f.feed/((g1.avg_weight_kg-g0.avg_weight_kg)*n.nmin) END fcr
FROM periods p JOIN history h ON h.label=p.label JOIN pig_batches b ON b.batch_id=h.batch_id
JOIN head_stats n ON n.label=p.label AND n.batch_id=b.batch_id
JOIN growth_records g0 ON g0.batch_id=b.batch_id AND g0.date=p.s
JOIN growth_records g1 ON g1.batch_id=b.batch_id AND g1.date=p.e
LEFT JOIN feed f ON f.label=p.label AND f.batch_id=b.batch_id
WHERE h.covered=julianday(p.e)-julianday(p.s)+1 AND h.known=h.segments AND h.cohorts=1
 AND h.min_stage='fattening' AND h.max_stage='fattening' AND n.nmin=n.nmax
ORDER BY p.label,adg DESC,b.batch_id
"""


def main():
    with tempfile.TemporaryDirectory(prefix='xumu-sql-') as folder:
        path=Path(folder)/'test.sqlite3';initialize_demo(path)
        def query(text):return sql.execute_readonly_sql(text,path)
        def rows(text):return query(text)['rows']
        schema=sql.get_database_schema(path)
        assert len(schema['tables'])==8 and sum(len(t['columns']) for t in schema['tables'])==61
        assert len(schema['metrics'])>=23
        assert rows('SELECT COUNT(*) FROM pig_batches')==[[12]]
        assert rows("SELECT group_concat(batch_id) FROM pig_batches")[0][0].count(',')==11
        # Existing current snapshots include in-herd sows; aggregate each child first.
        houses=rows("""WITH b AS (SELECT house_id,SUM(count) n FROM pig_batches GROUP BY house_id),
        s AS (SELECT house_id,COUNT(*) n FROM breeding_pigs WHERE status IN ('在群','active') GROUP BY house_id)
        SELECT h.house_id,h.current_count,COALESCE(b.n,0)+COALESCE(s.n,0) FROM pig_houses h
        LEFT JOIN b USING(house_id) LEFT JOIN s USING(house_id) ORDER BY h.house_id""")
        assert len(houses)==8 and all(r[1]==r[2] for r in houses)
        top=rows("SELECT batch_id,avg_weight_kg FROM pig_batches WHERE growth_stage='fattening' ORDER BY avg_weight_kg DESC,batch_id LIMIT 3")
        independent=sorted([b for b in db.list_rows('pig_batches',path=path) if b['growth_stage']=='fattening'],key=lambda b:(-b['avg_weight_kg'],b['batch_id']))[:3]
        assert [r[0] for r in top]==[b['batch_id'] for b in independent]
        stage=rows("""WITH daily AS (SELECT f.*,h.growth_stage FROM feeding_records f JOIN batch_history_periods h
        ON f.batch_id=h.batch_id AND f.date BETWEEN h.start_date AND h.end_date WHERE f.date BETWEEN '2026-08-09' AND '2026-08-15'),
        groups AS (SELECT growth_stage,batch_id,AVG(feed_kg_per_head_day) intake,SUM(total_feed_kg) feed,SUM(count) heads FROM daily GROUP BY growth_stage,batch_id)
        SELECT growth_stage,AVG(intake),SUM(feed)/SUM(heads),COUNT(*) FROM groups GROUP BY growth_stage""")
        for stage_name,equal,weighted,count in stage:
            groups=[];feed=heads=0
            for b in db.list_rows('pig_batches',path=path):
                hist=db.batch_history.resolve(b['batch_id'],'2026-08-09','2026-08-15',path)
                records=db.get_feeding_records(b['batch_id'],'2026-08-09','2026-08-15',path)
                if hist['growth_stage']==stage_name and records:
                    groups.append(mean(r['feed_kg_per_head_day'] for r in records));feed+=sum(r['total_feed_kg'] for r in records);heads+=sum(r['count'] for r in records)
            assert count==len(groups) and math.isclose(equal,mean(groups)) and math.isclose(weighted,feed/heads)
        # Semantic drift is detected against actual SQLite; no duplicated SQL types in YAML.
        with db.connect(path) as c:c.execute('ALTER TABLE pig_houses ADD COLUMN temporary_schema_field TEXT')
        try:sql.get_database_schema(path)
        except ValueError as exc:assert '不一致' in str(exc)
        else:raise AssertionError('未检测实际Schema漂移')
        with db.connect(path) as c:c.execute('ALTER TABLE pig_houses DROP COLUMN temporary_schema_field')
        production=rows(PRODUCTION_QUERY)
        by={(r[0],r[1]):r for r in production}
        assert ('current','PG-008') not in by
        for label,batch,adg,intake,days,fcr in production:
            start,end=('2026-08-01','2026-08-08') if label=='previous' else ('2026-08-08','2026-08-15')
            value=tools.analyze_growth(batch,start,end,path=path)
            assert value['fixed_group'] and math.isclose(adg,value['adg_kg_head_day'],abs_tol=1e-10)
            assert math.isclose(fcr,value['feed_gain_ratio']) and math.isclose(intake,value['feed_kg_per_head_day']['mean'])
        # Independent comparison of two-period declines, computed from real query rows.
        declines=[b for label,b in by if label=='current' and ('previous',b) in by and by[label,b][2]<by['previous',b][2] and by[label,b][3]<by['previous',b][3]]
        expected=[]
        for b in independent + [b for b in db.list_rows('pig_batches',path=path) if b not in independent]:
            if b['growth_stage']!='fattening':continue
            r=tools.compare_growth_periods(b['batch_id'],'2026-08-01','2026-08-08','2026-08-15',path=path)
            if r['previous']['fixed_group'] and r['current']['fixed_group'] and r['changes']['adg_kg_head_day']['difference']<0 and r['changes']['feed_kg_per_head_day']['difference']<0:expected.append(b['batch_id'])
        assert set(declines)==set(expected)
        breed=rows("""SELECT p.breed,r.parity,COUNT(DISTINCT p.pig_id),COUNT(*),AVG(r.born_alive),AVG(r.weaned)
        FROM breeding_pigs p JOIN reproduction_records r USING(pig_id) WHERE p.sex='female' AND r.parity BETWEEN 2 AND 4
        GROUP BY p.breed,r.parity ORDER BY p.breed,r.parity""")
        for name,parity,pigs,n,alive,weaned in breed:
            ids=[p['pig_id'] for p in db.list_rows('breeding_pigs',path=path) if p['breed']==name and p['sex']=='female']
            rr=db.get_reproduction_comparison(ids,parity,parity,path)
            assert n==len(rr) and math.isclose(alive,mean(r['born_alive'] for r in rr))
        env=rows("""SELECT h.batch_id,COUNT(*),AVG(e.temperature_c) FROM batch_history_periods h JOIN environment_records e
        ON e.house_id=h.house_id AND date(e.observed_at) BETWEEN h.start_date AND h.end_date
        WHERE h.batch_id='PG-004' AND e.observed_at>='2026-08-09' AND e.observed_at<'2026-08-16' GROUP BY h.batch_id""")
        e=tools.analyze_environment('2026-08-09','2026-08-15',batch_id='PG-004',path=path)
        assert env[0][1]==e['statistics']['temperature_c']['count'] and math.isclose(env[0][2],e['statistics']['temperature_c']['mean'])
        # Unknown cohort, gaps and intermediate count changes must not pass eligibility.
        history=db.list_rows('batch_history_periods',object_id='PG-003',path=path)[0]
        db.update_row('batch_history_periods',history['record_id'],{'cohort_id':None},path)
        assert not any(r[1]=='PG-003' for r in rows(PRODUCTION_QUERY))
        db.update_row('batch_history_periods',history['record_id'],{'cohort_id':history['cohort_id'],'end_date':'2026-08-05'},path)
        db.create_row('batch_history_periods',{**history,'record_id':'CHECK-GAP','start_date':'2026-08-07'},path)
        assert not any(r[:2]==['previous','PG-003'] for r in rows(PRODUCTION_QUERY))
        db.delete_row('batch_history_periods','CHECK-GAP',path)
        db.update_row('batch_history_periods',history['record_id'],{'end_date':history['end_date']},path)
        weight=db.get_growth_records('PG-003','2026-08-11','2026-08-11',path)[0]
        db.update_row('growth_records',weight['record_id'],{'count':99},path)
        assert not any(r[:2]==['current','PG-003'] for r in rows(PRODUCTION_QUERY))
        db.update_row('growth_records',weight['record_id'],{'count':weight['count']},path)
        # Missing endpoint removes ADG; missing feed preserves ADG but suppresses FCR.
        db.delete_row('growth_records','G015',path)
        assert not any(r[0]=='current' and r[1]=='PG-001' for r in rows(PRODUCTION_QUERY))
        f=db.get_feeding_records('PG-004','2026-08-09','2026-08-09',path)[0];db.delete_row('feeding_records',f['record_id'],path)
        incomplete=next(r for r in rows(PRODUCTION_QUERY) if r[:2]==['current','PG-004'])
        assert incomplete[-1] is None and incomplete[-2]==6
        assert tools.analyze_growth('PG-004','2026-08-08','2026-08-15',path=path)['feed_gain_ratio'] is None
        assert not any(r[1]=='PG-002' for r in rows(PRODUCTION_QUERY))
        print('PASS: 8表/61字段/25指标；存栏、体重Top3、阶段采食口径、ADG/FCR、多周期下降、品种胎次、历史环境、缺失及多事实聚合。')
        with db.connect(path) as c:before='\n'.join(c.iterdump())
        denied=["INSERT INTO pig_houses(house_id) VALUES ('BAD')","UPDATE pig_batches SET count=0","DELETE FROM pig_batches",
                "DROP TABLE pig_batches","SELECT 1; SELECT 2","WITH a AS (SELECT 1) DELETE FROM pig_batches",
                "SELECT * FROM decision_tasks","SELECT (SELECT COUNT(*) FROM knowledge_chunks)",
                "WITH a AS (SELECT * FROM reference_standards) SELECT * FROM a",
                "SELECT p.batch_id FROM pig_batches p JOIN decision_tasks d ON 1=1",
                "SELECT * FROM sqlite_master","SELECT COUNT(*) FROM sqlite_master","WITH pig_batches AS (SELECT * FROM decision_tasks) SELECT COUNT(*) FROM pig_batches","SELECT * FROM sqlite_schema","SELECT * FROM pragma_table_info('pig_batches')",
                "PRAGMA table_info(pig_batches)","ATTACH DATABASE ':memory:' AS other","DETACH main",
                "SELECT load_extension('x')","SELECT readfile('/etc/passwd')","SELECT writefile('/tmp/x','x')",
                "SELECT randomblob(1000000000)","SELECT printf('%1000000000s','x')","SELECT zeroblob(1000000000)",
                "WITH RECURSIVE x(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM x) SELECT * FROM x",
                "EXPLAIN SELECT * FROM pig_batches","VALUES (1)","SELECT 1e999",
                "SELECT "+','.join('1' for _ in range(33)),"SELECT '"+'x'*20001+"'",
                "SELECT replace('"+'x'*1000+"','x','"+'y'*1000+"')"]
        for statement in denied:
            try:query(statement)
            except ValueError:pass
            else:raise AssertionError('未拒绝：'+statement[:100])
        assert not query('SELECT * FROM environment_records LIMIT 100')['truncated']
        assert query('SELECT * FROM environment_records WHERE 0')['row_count']==0
        big=query('SELECT * FROM environment_records ORDER BY record_id');assert big['row_count']==100 and big['truncated']
        sized=query("SELECT replace('"+'x'*1000+"','x','十') AS text FROM environment_records")
        assert sized['truncated'] and sized['truncation_reason']=='result_size_limit' and len(json.dumps(sized,ensure_ascii=False).encode())<=sql.MAX_RESULT_BYTES
        duplicate=query('SELECT batch_id AS x, count AS x FROM pig_batches LIMIT 1')
        assert duplicate['columns']==['x','x'] and len(duplicate['rows'][0])==2
        try:query('SELECT SUM(a.temperature_c+b.temperature_c+c.temperature_c) FROM environment_records a CROSS JOIN environment_records b CROSS JOIN environment_records c')
        except ValueError as exc:assert '计算步数' in str(exc) or '执行时间' in str(exc)
        else:raise AssertionError('高计算量未中断')
        assert rows('WITH x AS (SELECT batch_id,count FROM pig_batches) SELECT batch_id,ROW_NUMBER() OVER(ORDER BY count) FROM x LIMIT 2')
        assert rows("SELECT batch_id,COUNT(*) FROM growth_records GROUP BY batch_id HAVING COUNT(*)>1 ORDER BY batch_id LIMIT 2")
        with db.connect(path) as c:assert before=='\n'.join(c.iterdump())
        old=set(agent.TOOL_REGISTRY)-agent.SQL_TOOLS
        assert agent.saved_tool_permissions({'server_allowed_tools':sorted(old)})==old
        assert agent.saved_tool_permissions({'messages':[{'role':'system','content':'old'}]})==old
        assert agent.SQL_TOOLS<=agent.saved_tool_permissions({})
        error=agent.execute_tool('execute_readonly_sql',json.dumps({'sql':'SELECT * FROM decision_tasks'}),allowed_tools=agent.TOOL_REGISTRY,path=path)
        assert error['status']=='error'
        error=agent.execute_tool('execute_readonly_sql',json.dumps({'sql':'SELECT 1','path':'other'}),allowed_tools=agent.TOOL_REGISTRY,path=path)
        assert error['status']=='error'
        assert agent.execute_tool('get_database_schema','{}',allowed_tools=old,path=path)['status']=='error'
        print(f'PASS: {len(denied)}类非法SQL拒绝、100行/64KiB截断、重复列保留、高计算中断、正常CTE/窗口/聚合、无数据变化及旧任务权限。')
    print('All SQL checks passed; temporary database removed.')

if __name__=='__main__':main()
