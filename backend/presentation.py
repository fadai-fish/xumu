"""Bounded result selection and composition. Reads saved logs only, never SQL/files/models."""
from collections import Counter
from datetime import datetime
from typing import Annotated, Literal
import copy
import math
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .presentation_data import adapt, SUPPORTED
from .context_builder import presentation_logs

Label = Annotated[str, Field(min_length=1, max_length=100, pattern=r'^[^<>\x00-\x1f]+$')]
Column = Annotated[int, Field(ge=0, le=79)] | Annotated[str, Field(min_length=1,max_length=100)]

class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)

class DatasetRef(Strict):
    ref: Annotated[str, Field(min_length=1,max_length=80)]
    dataset: Annotated[str, Field(min_length=1,max_length=60)]

class Group(Strict):
    datasets: Annotated[list[DatasetRef], Field(min_length=1,max_length=6)]

class KeyPair(Strict):
    left: Column
    right: Column

class Source(Strict):
    mode: Literal['single','append','join']
    groups: Annotated[list[Group], Field(min_length=1,max_length=2)]
    on: Annotated[list[KeyPair], Field(min_length=1,max_length=2)] | None = None

class DisplayField(Strict):
    column: Column
    label: Label | None = None

class Series(DisplayField):
    axis: Literal[0,1] = 0

class Item(Strict):
    type: Literal['metric','table','bar','line']
    title: Label
    source: Source
    column: Column | None = None
    row: Annotated[int, Field(ge=0,le=499)] | None = None
    columns: Annotated[list[DisplayField], Field(min_length=1,max_length=30)] | None = None
    category: Column | None = None
    series: Annotated[list[Series], Field(min_length=1,max_length=6)] | None = None

    @model_validator(mode='after')
    def shape(self):
        if self.type=='metric':
            if self.column is None or self.row is None or any(x is not None for x in (self.columns,self.category,self.series)):
                raise ValueError('metric仅使用column和row')
        elif self.type=='table':
            if not self.columns or any(x is not None for x in (self.column,self.row,self.category,self.series)):
                raise ValueError('table仅使用columns')
        elif self.category is None or not self.series or any(x is not None for x in (self.column,self.row,self.columns)):
            raise ValueError('bar/line仅使用category和series')
        return self

class PresentationConfig(Strict):
    items: Annotated[list[Item], Field(max_length=7)]

    @model_validator(mode='after')
    def limits(self):
        counts=Counter(i.type for i in self.items)
        if counts['bar']+counts['line']>2 or counts['table']>1 or counts['metric']>4:
            raise ValueError('每个问题最多两张图表、一张表格、四个指标卡片；完整配置整体替换，不累积')
        return self


def position(d, column):
    if type(column) is int:
        if 0<=column<len(d['fields']):return column
    elif isinstance(column,str):
        ids=[i for i,f in enumerate(d['fields']) if f['id']==column]
        if len(ids)==1:return ids[0]
    raise ValueError(f'字段不存在或位置越界：{column}；请使用描述中的字段id或零基列位置')


def known_period(d):
    p=d['scope'].get('period')
    return isinstance(p,list) and len(p)==2 and all(isinstance(x,str) and x for x in p)


def compatible_scope(a,b,append=False):
    if a['scope'].get('temporary') or b['scope'].get('temporary'):
        raise ValueError('临时数据缺少可确认的对象/周期，只支持single')
    if a['scope'].get('basis')=='parity' and b['scope'].get('basis')=='parity':
        if a['scope'].get('parity_range')!=b['scope'].get('parity_range'):raise ValueError('胎次范围不一致')
    elif not known_period(a) or not known_period(b) or a['scope']['period']!=b['scope']['period']:
        raise ValueError('缺少明确的同周期依据或周期不一致，不能合并/关联；SQL跨来源须返回period_start/period_end')
    if not append:
        bases={a['scope'].get('basis'),b['scope'].get('basis')}
        if len(bases)>1 and not bases <= {'period_metrics','environment_samples'}:
            raise ValueError('join统计口径不兼容，请选择同粒度同周期数据集')
    if append and a['scope']!=b['scope']:raise ValueError('append统计口径不兼容')


def load_dataset(ref, logs, offset):
    found=[(i,c) for i,c in enumerate(logs) if c.get('result_ref')==ref.ref]
    if len(found)!=1 or found[0][0]<offset:raise ValueError('结果引用不存在、跨任务或不属于当前用户输入轮次：'+ref.ref)
    _,call=found[0]
    if call.get('status')!='success' or call.get('name') not in SUPPORTED:raise ValueError('只能引用成功的可展示业务结果')
    available={d['id']:d for d in adapt(call)}
    if ref.dataset not in available:raise ValueError('数据集不存在或超过适配限制：'+ref.dataset)
    d=available[ref.dataset]
    source={'ref':ref.ref,'dataset':ref.dataset,'tool_call_id':call['tool_call_id'],'tool':call['name'],
            'arguments':call['arguments'],'scope':d['scope']}
    if call.get('source_task_id'):
        source.update(source_task_id=call['source_task_id'], source_turn_index=call['source_turn_index'], read_tool_call_id=call['read_tool_call_id'], snapshot=True)
        d['notes'].append('同会话历史结果快照，未重新查询；来源Task：'+call['source_task_id'])
    d['sources']=[source]
    d['row_sources']=[[{'ref':ref.ref,'dataset':ref.dataset,'row':i}] for i in range(len(d['rows']))]
    return d


def append_group(group,logs,offset):
    refs=[(r.ref,r.dataset) for r in group.datasets]
    if len(set(refs))!=len(refs):raise ValueError('不能重复合并相同数据集')
    ds=[load_dataset(r,logs,offset) for r in group.datasets]
    base=copy.deepcopy(ds[0])
    for other in ds[1:]:
        compatible_scope(base,other,append=True)
        if len(base['fields'])!=len(other['fields']):raise ValueError('append字段结构不同')
        for f,g in zip(base['fields'],other['fields']):
            if any(f.get(k)!=g.get(k) for k in ('id','semantic','unit','unit_column')) or (f['type']!=g['type'] and 'unknown' not in (f['type'],g['type'])):
                raise ValueError('append字段语义、类型或单位不兼容')
        stages={c.get('stage') for c in base['contexts']+other['contexts']}
        if len(stages)>1:raise ValueError('append历史阶段不一致或部分阶段未知')
        base['rows']+=other['rows'];base['contexts']+=other['contexts'];base['row_sources']+=other['row_sources']
        base['sources']+=other['sources'];base['notes']+=other['notes']
    if len(base['rows'])>500:raise ValueError('合并数据超过500行，请先通过业务工具筛选')
    return base


def compose(source,logs,offset):
    if source.mode!='join':
        if len(source.groups)!=1 or source.on is not None:raise ValueError('single/append仅允许一组来源且不设置on')
        if source.mode=='single' and len(source.groups[0].datasets)!=1:raise ValueError('single只能引用一个数据集')
        return append_group(source.groups[0],logs,offset)
    if len(source.groups)!=2 or not source.on:raise ValueError('join需要两组来源及on；每组可先append同类数据')
    left,right=[append_group(g,logs,offset) for g in source.groups]
    compatible_scope(left,right)
    li=[position(left,k.left) for k in source.on];ri=[position(right,k.right) for k in source.on]
    for l,r in zip(li,ri):
        f,g=left['fields'][l],right['fields'][r]
        if f.get('unit')!=g.get('unit') or (f['type']!=g['type'] and 'unknown' not in (f['type'],g['type'])):
            raise ValueError('join键的类型或单位不兼容')
    semantics=[left['fields'][i]['semantic'] for i in li]
    if semantics!=[right['fields'][i]['semantic'] for i in ri] or not set(semantics)<= {'batch_id','house_id','pig_id','date','observed_at'}:
        raise ValueError('join键必须具有相同的对象/日期业务含义，不能仅按任意同名字段关联')
    if not set(semantics)&{'batch_id','house_id','pig_id'}:
        # A timestamp alone is safe only with one identical, verified object.
        objects=lambda d:{(c.get('batch_id'),c.get('house_id'),c.get('pig_id')) for c in d['contexts']}
        objs=objects(left)
        if len(objs)!=1 or objs!=objects(right) or next(iter(objs))==(None,None,None):raise ValueError('仅时间关联须为同一已确认对象')
    index={}
    for i,row in enumerate(right['rows']):
        key=tuple(row[j] for j in ri)
        if any(x is None for x in key):continue
        if key in index:raise ValueError('右侧关联键重复；拒绝一对多及多对多数据膨胀')
        index[key]=i
    left_keys=[tuple(row[j] for j in li) for row in left['rows']]
    many=len(set(left_keys))!=len(left_keys)
    if many and semantics!=['house_id']:raise ValueError('第一版仅允许有历史归属依据的猪群到猪舍多对一；其他关联须一对一')
    rows=[];provenance=[];missing=0
    for n,row in enumerate(left['rows']):
        key=left_keys[n];i=index.get(key) if all(x is not None for x in key) else None
        if i is None:
            rows.append(row+[None]*len(right['fields']));provenance.append(left['row_sources'][n]);missing+=1;continue
        lc,rc=left['contexts'][n],right['contexts'][i]
        if lc.get('period')!=rc.get('period'):raise ValueError('关联行统计周期不一致')
        if lc.get('stage') and rc.get('stage') and lc['stage']!=rc['stage']:raise ValueError('关联行历史阶段不一致')
        if 'house_id' in semantics and not (lc.get('house_confirmed') and rc.get('house_confirmed')):
            raise ValueError('缺少真实历史猪舍归属依据，不能以当前舍号推断关联')
        same_batch=lc.get('batch_id') and lc.get('batch_id')==rc.get('batch_id')
        if ('batch_id' in semantics or same_batch) and (not lc.get('cohort_id') or lc.get('cohort_id')!=rc.get('cohort_id')):
            raise ValueError('猪群关联缺少同周期同一群体标识依据')
        rows.append(row+right['rows'][i]);provenance.append(left['row_sources'][n]+right['row_sources'][i])
    fields=[]
    for prefix,d in [('left',left),('right',right)]:
        for f in d['fields']:
            f=copy.deepcopy(f);f['id']=prefix+'.'+f['id']
            if f.get('unit_column'):f['unit_column']=prefix+'.'+f['unit_column']
            fields.append(f)
    return {**left,'fields':fields,'rows':rows,'row_sources':provenance,'sources':left['sources']+right['sources'],
        'notes':left['notes']+right['notes']+([f'{missing}行未匹配右侧数据，保留为空。'] if missing else [])+
        (['共享猪舍数据仅用于群体对照，未按猪群数重复汇总环境指标。'] if many else [])}


def unit(d,col,indices):
    f=d['fields'][col]
    if f.get('unit_column'):
        j=position(d,f['unit_column']);values={d['rows'][i][j] for i in indices if d['rows'][i][col] is not None}
        if len(values)>1:raise ValueError('所选列包含不同单位，不能混为一条数值系列；请用表格或同单位数据集')
        return next(iter(values),None)
    return f.get('unit')


def numeric(d,col,indices,need_values=False):
    values=[d['rows'][i][col] for i in indices]
    if any(v is not None and (type(v) not in (int,float) or not math.isfinite(v)) for v in values):raise ValueError('数值字段必须为有限数或NULL')
    if need_values and not any(v is not None for v in values):raise ValueError('该系列无有效数值，不生成误导性图表')
    return values


def check_label(field, label):
    if field['semantic'].endswith('_max') and '全天最高' in label:
        raise ValueError('采样极值不能标为全天最高值')


def validate(config,logs,offset=0):
    config=PresentationConfig.model_validate(config) if not isinstance(config,PresentationConfig) else config
    items=[]
    if type(offset) is not int or not 0<=offset<=len(logs):raise ValueError('当前轮次范围无效')
    for item in config.items:
        d=compose(item.source,logs,offset);indices=list(range(len(d['rows'])))
        if len(d['rows'])>500:raise ValueError('展示数据超过500行')
        result={'type':item.type,'title':item.title,'sources':d['sources'],'notes':list(dict.fromkeys(d['notes'])),'scope':d['scope']}
        if item.type=='metric':
            col=position(d,item.column)
            check_label(d['fields'][col],item.title)
            if item.row>=len(d['rows']):raise ValueError('指标行位置越界或数据集为空')
            value=numeric(d,col,[item.row])[0]
            result.update(value=value,unit=unit(d,col,[item.row]),field=d['fields'][col],row_context=d['contexts'][item.row],row_sources=d['row_sources'][item.row])
        elif item.type=='table':
            cols=[position(d,c.column) for c in item.columns]
            for n,c in zip(cols,item.columns):check_label(d['fields'][n],item.title+(c.label or ''))
            if len(set(cols))!=len(cols):raise ValueError('表格不能重复选择同一字段')
            result.update(fields=[{**d['fields'][n],'label':c.label or d['fields'][n]['label']} for n,c in zip(cols,item.columns)],rows=[[r[n] for n in cols] for r in d['rows']],row_sources=d['row_sources'],row_contexts=d['contexts'],
                row_units=[[unit(d,n,[i]) if d['fields'][n].get('unit_column') else None for n in cols] for i in indices])
        else:
            if not d['rows']:raise ValueError('空数据集不生成图表')
            cat=position(d,item.category);categories=[r[cat] for r in d['rows']]
            if any(v is None or isinstance(v,bool) for v in categories) or len(set(categories))!=len(categories):raise ValueError('横坐标为空或重复，请先用SQL/专业工具组织到唯一粒度')
            if item.type=='line':
                try:ordered=[float(v) if type(v) in (int,float) else datetime.fromisoformat(v).timestamp() for v in categories]
                except (ValueError,TypeError,OverflowError):raise ValueError('折线横坐标须为可排序的数字或ISO日期时间') from None
                indices=sorted(indices,key=lambda i:ordered[i])
                categories=[categories[i] for i in indices]
            series=[];axes={};used=set()
            for s in item.series:
                col=position(d,s.column)
                if col in used:raise ValueError('不能重复展示同一数值列')
                used.add(col);values=numeric(d,col,indices,True);u=unit(d,col,indices)
                key=u if u else 'unknown:'+d['fields'][col]['semantic']
                if s.axis in axes and axes[s.axis]['key']!=key:raise ValueError('同一纵轴单位不一致或无法确认；请分配另一个axis或使用表格')
                axes.setdefault(s.axis,{'key':key,'unit':u,'labels':[]})['labels'].append(s.label or d['fields'][col]['label'])
                series.append({'field':d['fields'][col]['id'],'label':s.label or d['fields'][col]['label'],'axis':s.axis,'unit':u,'values':values})
                check_label(d['fields'][col],item.title+(s.label or ''))
            if set(axes) not in ({0},{0,1}):raise ValueError('纵轴从axis=0开始，最多0和1')
            result.update(category_field=d['fields'][cat],categories=categories,series=series,
                axes=[{'axis':i,'unit':a['unit'],'label':' / '.join(a['labels'])} for i,a in sorted(axes.items())],row_sources=[d['row_sources'][i] for i in indices])
            if len(axes)==2:result['notes'].append('双轴分别使用各自单位及刻度，数值高度不能直接比较大小。')
        items.append(result)
    return {'version':1,'items':items}


def set_result_presentation(*,items,logs,context):
    config=PresentationConfig(items=items)
    resolved=validate(config,presentation_logs(logs,context),context.get('presentation_offset',0))
    context['presentation']={'version':1,'offset':context.get('presentation_offset',0),'config':config.model_dump(exclude_none=True)}
    return {'valid':True,'replaced':True,'items':[{'type':i['type'],'title':i['title'],'sources':i['sources'],'rows':len(i.get('rows',i.get('categories',[None])))} for i in resolved['items']],
            'chart_count':sum(i['type'] in ('bar','line') for i in resolved['items'])}


def restore(context,logs):
    saved=context.get('presentation')
    if not saved:return None
    if saved.get('version')!=1 or saved.get('offset')!=context.get('presentation_offset',0):raise ValueError('展示方案已失效或版本不支持')
    return validate(saved['config'],presentation_logs(logs,context),saved['offset'])
