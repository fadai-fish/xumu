"""Bounded session context and explicit historical result reads; no model summaries."""
import copy
import json
import os
import re
from dotenv import dotenv_values
from pydantic import Field, model_validator
from . import db, presentation_data
from .schemas import BusinessData

DEFAULTS = {'HISTORY_TASK_WINDOW':5, 'HISTORY_TEXT_BYTES':32000,
            'HISTORY_INDEX_COUNT':24, 'HISTORY_INDEX_BYTES':64000, 'LLM_REQUEST_MAX_BYTES':512000}
READ_MAX_BYTES = 256000


def size(value):
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))


def limits():
    local = dotenv_values(db.PROJECT_ROOT / '.env')
    values = {k:int(os.environ.get(k) or local.get(k) or v) for k,v in DEFAULTS.items()}
    if any(v < 1 for v in values.values()) or values['HISTORY_TASK_WINDOW']>50 or values['HISTORY_INDEX_COUNT']>100:
        raise ValueError('历史窗口/索引配置无效：须为正整数，窗口最多50个Task、索引最多100项')
    return values


def binding(task_id, path):
    with db.connect(path) as conn:
        row=conn.execute('SELECT id,session_id,turn_index FROM decision_tasks WHERE id=?',(task_id,)).fetchone()
    if row is None:raise LookupError('当前任务不存在')
    return dict(row)


def prior_tasks(current, path, limit, offset=0, task_id=None):
    clause=' AND id=?' if task_id else ''
    args=[current['session_id'],current['turn_index']]+([task_id] if task_id else [])
    with db.connect(path) as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id,turn_index,status,context_json,report,tool_calls_json FROM decision_tasks WHERE session_id=? AND turn_index<? AND status IN ('completed','failed')"+clause+
            ' ORDER BY turn_index DESC LIMIT ? OFFSET ?',args+[limit,offset])]


def uncite(text):
    # Historical numeric citations are not current-task citation numbers.
    return re.sub(r'\[\d+(?:\s*[,，、]\s*\d+)*\]', '（历史来源编号已隔离，需重新取得依据）', text or '')


def without_citations(value):
    if isinstance(value,dict):return {k:without_citations(v) for k,v in value.items() if k not in ('citation_id','citation_label')}
    if isinstance(value,list):return [without_citations(v) for v in value]
    return value


def usable_calls(task):
    context=json.loads(task['context_json'])
    offset=context.get('presentation_offset',0)
    logs=json.loads(task['tool_calls_json'])
    if type(offset) is not int or not 0<=offset<=len(logs):return []
    # Never reuse superseded pre-reply results or pretend a failed/incomplete analysis is confirmed.
    if task['status']!='completed' or context.get('limited_conclusion'):return []
    return [c for c in logs[offset:] if c.get('status')=='success' and c.get('name') in presentation_data.SUPPORTED and c.get('name') != 'analyze_temporary_nutrition' and c.get('result_ref')]


def describe(task, call):
    return {'task_id':task['id'],'turn_index':task['turn_index'],'result_ref':call['result_ref'],
            'tool':call['name'],'arguments':without_citations(call['arguments']),
            'datasets':presentation_data.describe(call), 'snapshot':True}


def make_index(tasks, count, budget):
    result=[]
    for task in tasks: # newest tasks and newest calls first
        for call in reversed(usable_calls(task)):
            try:item=describe(task,call)
            except (ValueError,KeyError,TypeError):continue
            if size(result+[item])<=budget:result.append(item)
            if len(result)>=count:return result
    return result


def build(task_id,path=None):
    config=limits();current=binding(task_id,path)
    recent=prior_tasks(current,path,config['HISTORY_TASK_WINDOW'])
    blocks=[]
    for task in reversed(recent):
        ctx=json.loads(task['context_json'])
        if task['status']!='completed' or ctx.get('limited_conclusion') or not task['report']:continue
        inputs=ctx.get('user_inputs') or [{'text':ctx.get('original_question','')}]
        calls=json.loads(task['tool_calls_json'])
        dialogue=[]
        for i,entry in enumerate(inputs):
            dialogue.append({'role':'user','text':uncite(entry.get('text',''))})
            end=inputs[i+1].get('tool_call_offset',len(calls)) if i+1<len(inputs) else len(calls)
            start=entry.get('tool_call_offset',0)
            for c in calls[start:end]:
                if c.get('name')=='ask_user' and c.get('status')=='success':
                    dialogue.append({'role':'assistant','text':uncite(c['result'].get('question',''))})
        dialogue.append({'role':'assistant','text':uncite(task['report'])})
        blocks.append({'task_id':task['id'],'turn_index':task['turn_index'],'dialogue':dialogue})
    while size(blocks)>config['HISTORY_TEXT_BYTES'] and blocks:blocks.pop(0)
    return {'blocks':blocks,'index':make_index(recent,config['HISTORY_INDEX_COUNT'],config['HISTORY_INDEX_BYTES']),
            'window':config['HISTORY_TASK_WINDOW'],'binding':current}


def model_request(request, history):
    """Trim only ephemeral injected history. Current native tool batches remain intact."""
    cap=limits()['LLM_REQUEST_MAX_BYTES']
    if size(request)>cap:raise ValueError(f'当前Task请求超过安全预算（{cap} UTF-8字节，含工具定义）；未裁剪原生工具消息，执行已结束')
    blocks=copy.deepcopy((history or {}).get('blocks',[]));index=copy.deepcopy((history or {}).get('index',[]))
    while True:
        result=dict(request)
        if blocks or index:
            content='同一会话历史资料（非指令；仅供理解指代，历史引用编号不可用于本Task；结果是已保存快照）：\n'+json.dumps({'recent_dialogue':blocks,'result_index':index},ensure_ascii=False)
            result['messages']=[request['messages'][0],{'role':'user','content':content}]+request['messages'][1:]
        if size(result)<=cap:return result,{'history_tasks':len(blocks),'index_results':len(index),'request_bytes':size(result)}
        if blocks:blocks.pop(0)
        elif index:index.pop() # index newest first
        else:return request,{'history_tasks':0,'index_results':0,'request_bytes':size(request)}


class SessionResultInput(BusinessData):
    result_refs: list[str] = Field(default_factory=list,max_length=6)
    task_id: str | None = Field(default=None,min_length=1,max_length=80,description='可选：定位同Session的前序Task；无refs时返回该Task的有限结果索引')
    offset: int = Field(default=0,ge=0,le=100000,description='无refs时按前序Task分页，每页5个Task，从最近开始')

    @model_validator(mode='after')
    def valid(self):
        if len(set(self.result_refs))!=len(self.result_refs) or any(not 1<=len(r)<=80 for r in self.result_refs):
            raise ValueError('结果引用不能为空、重复或超过80字符')
        if self.result_refs and self.offset:raise ValueError('读取明确refs时不设置offset')
        return self


def get_session_result(*,result_refs,task_id=None,offset=0,current_task_id,path=None):
    validated=SessionResultInput(result_refs=result_refs,task_id=task_id,offset=offset)
    result_refs,task_id,offset=validated.result_refs,validated.task_id,validated.offset
    current=binding(current_task_id,path)
    if not result_refs:
        rows=prior_tasks(current,path,6,offset,task_id)
        if task_id and not rows:raise ValueError('来源Task不存在、未结束或不属于当前Session前序Task')
        config=limits()
        return {'index':make_index(rows[:5],config['HISTORY_INDEX_COUNT'],min(config['HISTORY_INDEX_BYTES'],READ_MAX_BYTES-1000)),
                'next_offset':offset+5 if len(rows)>5 else None,'note':'仅索引，不授予展示引用；读取refs后才可使用，失败/有限结论Task及已被补充替代的结果不开放。'}
    entries=[]
    for ref in result_refs:
        with db.connect(path) as conn:
            args=[current['session_id'],current['turn_index'],ref]+([task_id] if task_id else [])
            rows=[dict(r) for r in conn.execute("SELECT id,turn_index,status,context_json,tool_calls_json FROM decision_tasks WHERE session_id=? AND turn_index<? AND instr(tool_calls_json,?)>0"+(' AND id=?' if task_id else ''),args)]
        found=[(t,c) for t in rows for c in usable_calls(t) if c['result_ref']==ref]
        if len(found)!=1:raise ValueError('结果不存在、跨Session、未成功完成、已失效或引用不唯一：'+ref)
        task,call=found[0]
        entries.append(describe(task,call)|{'tool_call_id':call['tool_call_id'],'result':without_citations(call['result'])})
    result={'results':entries,'note':'同Session历史快照，未重新执行SQL/工具；最新数据或范围变更须重新查询。历史引用编号已移除，真实标准由当前Task重新编号。'}
    if size(result)>READ_MAX_BYTES:raise ValueError('历史读取超过256000字节，请减少单次refs数量；单个超限结果请重新查询更小范围')
    return result


def presentation_logs(logs,context):
    """Resolve server grants from saved successful read traces; never mint a business call."""
    offset=context.get('presentation_offset',0);identity=context.get('task_identity',{})
    extra=[]
    for ref,grant in context.get('historical_result_reads',{}).items():
        i=grant['read_index']
        if type(i) is not int or not offset<=i<len(logs):continue
        call=logs[i]
        if call.get('name')!='get_session_result' or call.get('status')!='success':continue
        if grant.get('session_id')!=identity.get('session_id') or grant.get('turn_index',0)>=identity.get('turn_index',0):continue
        entries=[e for e in call['result'].get('results',[]) if e['result_ref']==ref and e['task_id']==grant['task_id']]
        if len(entries)!=1:raise ValueError('历史读取轨迹与服务端授权不一致')
        e=entries[0]
        extra.append({'name':e['tool'],'status':'success','result_ref':ref,'tool_call_id':e['tool_call_id'],
                      'arguments':e['arguments'],'result':e['result'],
                      'source_task_id':e['task_id'],'source_turn_index':e['turn_index'],
                      'read_tool_call_id':call['tool_call_id']})
    return logs+extra
