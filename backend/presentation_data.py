"""Deterministic adapters for saved results. No chart choices, queries or calculations."""
import math

# Includes retired nutrition results only to restore already saved charts; not an execution registry.
SUPPORTED = frozenset({'execute_readonly_sql', 'analyze_nutrition', 'analyze_temporary_nutrition',
    'analyze_environment', 'compare_reproduction', 'analyze_growth', 'compare_growth_periods', 'estimate_market_days'})
NUTRIENTS = {
    'feed_kg_per_head_day': ('日均采食量', 'kg/头/天'), 'crude_protein_pct': ('日粮粗蛋白', '%'),
    'total_lysine_pct': ('日粮总赖氨酸', '%'), 'digestible_energy_mj_kg': ('日粮消化能', 'MJ/kg'),
    'crude_protein_g_head_day': ('日均粗蛋白摄入', 'g/头/天'),
    'total_lysine_g_head_day': ('日均总赖氨酸摄入', 'g/头/天'),
    'digestible_energy_mj_head_day': ('日均消化能摄入', 'MJ/头/天')}
ENVIRONMENT = {'temperature_c': ('温度', '℃'), 'humidity_pct': ('相对湿度', '%'),
               'ammonia_ppm': ('氨气', 'ppm'), 'co2_ppm': ('二氧化碳', 'ppm')}
GROWTH = {'initial_weight_kg': ('起始日末均重', 'kg'), 'final_weight_kg': ('期末日末均重', 'kg'),
          'adg_kg_head_day': ('平均日增重', 'kg/头/天'), 'total_feed_kg': ('同期总耗料', 'kg'),
          'observed_total_feed_kg': ('已记录耗料', 'kg'), 'total_gain_kg': ('固定群体总增重', 'kg'),
          'feed_gain_ratio': ('料肉比', 'kg/kg'), 'feed_kg_per_head_day': NUTRIENTS['feed_kg_per_head_day']}
KEYS = {'batch_id', 'house_id', 'pig_id', 'date', 'observed_at'}
COMMON = {'batch_id': ('猪群编号', None), 'house_id': ('历史猪舍编号', None), 'pig_id': ('母猪编号', None),
          'growth_stage': ('历史阶段', None), 'date': ('日期', None), 'observed_at': ('采样时间', None),
          'start': ('自然日起点', None), 'end': ('自然日终点', None), 'count': ('头数', '头'),
          'avg_weight_kg': ('平均体重', 'kg'), 'total_feed_kg': ('总耗料', 'kg'),
          'total_born': ('总产仔', '头/胎'), 'born_alive': ('产活仔', '头/胎'), 'weaned': ('断奶', '头/胎'),
          'born_alive_rate_pct': ('产活仔率', '%'), 'record_count': ('有效记录数', '条'),
          'parity': ('胎次', '胎'), 'capacity': ('容量', '头'), 'current_count': ('当前存栏', '头')}


def field(name, label=None, unit=None, kind=None, semantic=None):
    known = (NUTRIENTS | ENVIRONMENT | COMMON).get(name)
    return {'id': name, 'label': label or (known[0] if known else name), 'unit': unit if unit is not None else (known[1] if known else None),
            'type': kind or ('text' if name in KEYS or name in {'growth_stage', 'start', 'end'} else 'number'),
            'semantic': semantic or name}


def scalar(v):
    if v is None or isinstance(v, (str, bool)): return v
    if isinstance(v, (int, float)) and math.isfinite(v): return v
    raise ValueError('展示数据包含非标量或非有限数值')


def dataset(identifier, fields, rows, scope, contexts, notes, origin=None):
    if len(rows) > 1000 or len(fields) > 80:
        return None  # Adapter bounds; raw result remains available in execution details.
    return {'id': identifier, 'fields': fields, 'rows': [[scalar(x) for x in row] for row in rows],
            'scope': scope, 'contexts': contexts, 'notes': list(dict.fromkeys(str(n) for n in notes if n)),
            'origin': origin or {}}


def period(r):
    p = r.get('period', {})
    return [p.get('feed_start', p.get('start')), p.get('feed_end', p.get('end'))]


def context(r):
    obj = r.get('object') or r.get('batch') or {}
    h = r.get('history') or {}
    return {'batch_id': obj.get('batch_id'), 'house_id': (r.get('house') or {}).get('house_id') or (h.get('house_id') if h.get('covered') else None),
            'stage': h.get('growth_stage') or r.get('stage') or r.get('reference_context', {}).get('stage'),
            'cohort_id': h.get('cohort_id'), 'period': period(r), 'house_confirmed': bool(r.get('house') or (h.get('covered') and h.get('house_id')))}


def scope(r, basis):
    return {'period': period(r), 'basis': basis, 'temporary': bool(r.get('temporary'))}


def identity(ctx):
    return {k:ctx.get(k) for k in ('batch_id', 'house_id')} | {'growth_stage': ctx.get('stage'), 'start': ctx['period'][0], 'end': ctx['period'][1]}


def notes(r):
    return list(r.get('limitations', [])) + (['缺少：' + '、'.join(r['missing_information'])] if r.get('missing_information') else [])


def table(identifier, records, specs, sc, ctxs, warnings):
    fields = [field(k, *v) for k,v in specs.items()]
    return dataset(identifier, fields, [[r.get(k) for k in specs] for r in records], sc, ctxs, warnings)


def comparison_dataset(r, ctx):
    rows = []
    for metric,c in r.get('comparisons', {}).items():
        ref=c.get('reference', {}); matched=ref.get('status')=='matched'
        matches=ref.get('matches', [])
        # A matched standard remains visible when the actual measurement is missing.
        reference=matches[0] if matched and len(matches)==1 else {}
        lower=c.get('lower',reference.get('lower')) if matched else None
        upper=c.get('upper',reference.get('upper')) if matched else None
        target=c.get('target',lower if lower==upper else None) if matched else None
        count=(r.get('metrics') or r.get('statistics') or {}).get(metric,{}).get('count')
        rows.append([metric, c.get('unit'), c.get('actual_mean'), target, lower, upper,
            c.get('difference') if matched else None, c.get('judgment'), c.get('valid_count',count),
            ', '.join(str(m.get('standard_id', m.get('id',''))) for m in matches),
            '; '.join(str(m.get('conditions',m.get('applicable_conditions',''))) for m in matches),
            c.get('reason') or ref.get('message'), c.get('difference_unit') or c.get('unit')])
    fs=[field('metric', '指标', kind='text'),field('unit','单位',kind='text')]
    for k,l in [('actual_mean','实际浓度/采样均值'),('target','适用参考目标'),('lower','参考下界'),('upper','参考上界'),('difference','差值')]:
        f=field(k,l); f['unit_column']='difference_unit' if k=='difference' else 'unit';fs.append(f)
    fs += [field('judgment','评价',kind='text'),field('valid_count','有效样本数','个'),
           field('standard_ids','参考编号',kind='text'),field('conditions','适用条件',kind='text'),field('reason','匹配说明',kind='text'),field('difference_unit','差值单位',kind='text')]
    return dataset('comparisons',fs,rows,scope(r,'reference_comparison'),[ctx]*len(rows),notes(r)+['参考目标不是法规限值；未匹配时目标为空，不代表达标。'])


def growth_sets(r, prefix=''):
    ctx=context(r);ident=identity(ctx);warnings=notes(r)
    valid=bool(r.get('fixed_group'))
    if not valid:warnings += ['固定群体条件无效：ADG、总增重、料肉比不作为有效生产指标展示，原描述值见执行详情。']
    values={k:(r.get('feed_kg_per_head_day') or {}).get('mean') if k=='feed_kg_per_head_day' else r.get(k) for k in GROWTH}
    if not valid:
        for k in ('adg_kg_head_day','total_gain_kg','feed_gain_ratio'):values[k]=None
    specs={k:(None,None,'text') for k in ident} | GROWTH | {'fixed_group':('固定群体有效',None,'boolean')}
    result=[table(prefix+'metrics',[ident|values|{'fixed_group':valid}],specs,scope(r,'period_metrics'),[ctx],warnings)]
    raw=r.get('growth_trend',[])
    result.append(table(prefix+'growth_trend',raw,{k:COMMON[k] for k in ('batch_id','date','avg_weight_kg','count')},scope(r,'end_of_day_weight'),[ctx]*len(raw),warnings))
    return result


def adapt(call):
    """Only stable, explicitly supported structures; not arbitrary JSON traversal."""
    if call.get('status')!='success' or call.get('name') not in SUPPORTED:return []
    name,r=call['name'],call['result'];out=[]
    if name=='execute_readonly_sql':
        fields=[]
        for i,col in enumerate(r['columns']):
            vals=[row[i] for row in r['rows'] if row[i] is not None]
            kind='number' if vals and all(type(v) in (int,float) for v in vals) else 'text' if vals else 'unknown'
            known=(NUTRIENTS|ENVIRONMENT|COMMON).get(col)
            unit=known[1] if known else next((u for suffix,u in [('_mj_head_day','MJ/头/天'),('_mj_kg','MJ/kg'),('_temperature_c','℃'),('_temp_c','℃'),('_kg_per_head_day','kg/头/天'),('_kg_head_day','kg/头/天'),('_g_head_day','g/头/天'),('_pct','%'),('_kg','kg'),('_ppm','ppm')] if col.endswith(suffix)),None)
            f=field('c'+str(i),col,unit,kind,col); f['position']=i;fields.append(f)
        sc={'period':[None,None],'basis':'sql','temporary':False}
        # Cross-source SQL joins require explicit real scope columns. Unknown scope
        # stays usable for single-table/chart display, never guessed from SQL prose.
        unique={c:i for i,c in enumerate(r['columns']) if r['columns'].count(c)==1}
        contexts=[]
        for row in r['rows']:
            get=lambda k:row[unique[k]] if k in unique else None
            contexts.append({'batch_id':get('batch_id'),'house_id':get('house_id'),'pig_id':get('pig_id'),
                'stage':get('growth_stage'),'period':[get('period_start'),get('period_end')],
                'cohort_id':get('cohort_id'),'house_confirmed':False})
        periods={tuple(c['period']) for c in contexts}
        if len(periods)==1:sc['period']=list(next(iter(periods)))
        warnings=['SQL来源真实不代表业务语义已自动验证；请使用最终有效查询。']
        if r.get('truncated'):warnings+=['查询结果已截断：'+str(r.get('truncation_reason') or '达到查询限制')]
        out=[dataset('rows',fields,r['rows'],sc,contexts,warnings,{'sql':r.get('sql'),'truncated':r.get('truncated',False),'row_count':r.get('row_count')})]
    elif name in ('analyze_nutrition','analyze_temporary_nutrition'):
        ctx=context(r);ident=identity(ctx)
        values={k:s.get('mean') for k,s in r['metrics'].items()}
        counts={k+'_count':s.get('count') for k,s in r['metrics'].items()}
        specs={k:(None,None,'text') for k in ident}|NUTRIENTS|{k:('有效日数：'+NUTRIENTS[k[:-6]][0],'天') for k in counts}
        out=[table('metrics',[ident|values|counts],specs,scope(r,'period_metrics'),[ctx],notes(r)),comparison_dataset(r,ctx)]
        specs={'date':COMMON['date'],'batch_id':COMMON['batch_id']}|NUTRIENTS|{'total_feed_kg':COMMON['total_feed_kg']}
        out.append(table('daily',r['daily'],specs,scope(r,'daily_feeding'),[ctx]*len(r['daily']),notes(r)))
    elif name=='analyze_environment':
        ctx=context(r);ident=identity(ctx);values={};specs={k:(None,None,'text') for k in ident}
        for metric,stat in r.get('statistics',{}).items():
            for key in ('mean','min','max','count'):
                fid=metric+'_'+key;values[fid]=stat.get(key)
                title={'mean':'采样均值','min':'采样最低','max':'采样最高','count':'有效样本数'}[key]
                specs[fid]=(ENVIRONMENT[metric][0]+title, '个' if key=='count' else stat['unit'])
        out=[table('statistics',[ident|values],specs,scope(r,'environment_samples'),[ctx],notes(r)),comparison_dataset(r,ctx)]
        specs={'house_id':COMMON['house_id'],'observed_at':COMMON['observed_at']}|ENVIRONMENT
        out.append(table('trend',r.get('trend',[]),specs,scope(r,'environment_samples'),[ctx]*len(r.get('trend',[])),notes(r)))
    elif name=='compare_reproduction':
        records=[];ctxs=[]
        for row in r['table']:
            record={'pig_id':row['pig']['pig_id'],'breed':row['pig'].get('breed'),'record_count':row['record_count'],
                'born_alive_rate_pct':row['born_alive_rate_pct'],'missing_parities':', '.join(map(str,row['missing_parities']))}
            for k in ('total_born','born_alive','weaned'):
                record[k]=row[k]['mean'];record[k+'_count']=row[k]['count']
            records.append(record);ctxs.append({'pig_id':record['pig_id'],'period':[None,None],'stage':None})
        sc={'period':[None,None],'basis':'parity','parity_range':r['parity_range'],'temporary':False}
        specs={k:COMMON[k] for k in ('pig_id','record_count','total_born','born_alive','weaned','born_alive_rate_pct')}|{'breed':('品种',None,'text'),'missing_parities':('缺失胎次',None,'text')}|{k+'_count':('有效窝次：'+COMMON[k][0],'窝') for k in ('total_born','born_alive','weaned')}
        warnings=notes(r)+[n for row in r['table'] for n in row['limitations']]
        out=[table('individuals',records,specs,sc,ctxs,warnings)]
        specs={k:COMMON[k] for k in ('pig_id','parity','total_born','born_alive','weaned')}
        out.append(table('records',r['records'],specs,sc,[{'pig_id':x['pig_id'],'period':[None,None],'stage':None} for x in r['records']],warnings))
    elif name=='analyze_growth':out=growth_sets(r)
    elif name=='compare_growth_periods':
        out=growth_sets(r['previous'],'previous_')+growth_sets(r['current'],'current_')
        ctx=context(r['current']);ctx['period']=[period(r['previous'])[0],period(r['current'])[1]]
        same_cohort=bool(r['previous'].get('fixed_group') and r['current'].get('fixed_group') and r['previous'].get('history',{}).get('cohort_id') and r['previous']['history']['cohort_id']==r['current'].get('history',{}).get('cohort_id'))
        values=identity(ctx);specs={k:(None,None,'text') for k in values}
        for key,short in [('adg_kg_head_day','adg'),('feed_gain_ratio','fcr'),('feed_kg_per_head_day','feed')]:
            for part in ('previous','current'):
                v=(r[part].get(key) or {}).get('mean') if key=='feed_kg_per_head_day' else r[part].get(key)
                values[part+'_'+short]=v if same_cohort else None
                specs[part+'_'+short]=(('前周期' if part=='previous' else '后周期')+GROWTH[key][0],GROWTH[key][1])
            values[short+'_change_pct']=r['changes'][key]['change_pct'] if same_cohort else None
            specs[short+'_change_pct']=(GROWTH[key][0]+'变化率','%')
        sc={'period':ctx['period'],'basis':'adjacent_periods','split':r['current']['period']['start_end_of_day'],'temporary':False}
        out.append(table('period_comparison',[values],specs,sc,[ctx],notes(r['previous'])+notes(r['current'])+[r['note']]+([] if same_cohort else ['两期未确认同一固定群体，不展示有效性能比较。'])))
    elif name=='estimate_market_days':
        ctx=context(r['growth_basis'])
        specs={'batch_id':COMMON['batch_id'],'current_weight_kg':('当前均重','kg'),'target_weight_kg':('目标体重','kg'),
            'recent_adg_kg_head_day':('近期日增重','kg/头/天'),'estimated_days':('预计所需天数','天'),'as_of_date':('预测起算日期',None,'text')}
        record={k:r.get(k) for k in specs}
        if not r['growth_basis'].get('fixed_group'):record['recent_adg_kg_head_day']=None
        out=[table('forecast',[record],specs,scope(r['growth_basis'],'forecast')|{'target_weight_kg':r.get('target_weight_kg')},[ctx],notes(r['growth_basis'])+[r['assumption'],r.get('reason')])]
    return [d for d in out if d is not None]


def describe(call):
    return [{k:d[k] for k in ('id','fields','scope')} | {'row_count':len(d['rows']), 'notes':d['notes']} for d in adapt(call)]
