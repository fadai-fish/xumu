"""5.6.3 focused protocol checks in temporary SQLite; no real LLM calls."""
import json
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from fastapi.testclient import TestClient
from . import agent, tasks, model_stream
from .init_data import initialize_demo
from .main import create_app


def chunk(text=None, calls=None, finish=None):
    return NS(choices=[NS(index=0, delta=NS(content=text, tool_calls=calls), finish_reason=finish)])


def fragment(index, name=None, arguments=None, id=None, type=None):
    return NS(index=index, id=id, type=type, function=NS(name=name, arguments=arguments))


class Protocol:
    def __init__(self, rounds, events):
        self.rounds = iter(rounds)
        self.events = events
        self.closed = 0
        self.requests = 0

    def create(self, **kwargs):
        assert kwargs['stream'] is True
        self.requests += 1
        parts = next(self.rounds)
        def receive():
            starts = sum(e == 'tool_started' for e, _ in self.events)
            try:
                for part in parts:
                    # No dispatch while tool JSON is still arriving (even a terminal chunk).
                    assert sum(e == 'tool_started' for e, _ in self.events) == starts
                    if isinstance(part, Exception):
                        raise part
                    yield part
            finally:
                self.closed += 1
        return receive()


def run(path, rounds, **options):
    events = []
    protocol = Protocol(rounds, events)
    callbacks = {f'on_{name}': (lambda record, name=name: events.append((name, record)))
                 for name in ('tool_started', 'tool', 'answer_delta', 'answer_reset')}
    with patch.object(agent, 'llm_config', return_value=('https://unused.invalid', 'protocol', 'not-a-key')), patch.object(agent, 'OpenAI') as factory:
        factory.return_value.__enter__.return_value = NS(chat=NS(completions=NS(create=protocol.create)))
        result = tasks.create_task({'question': '流式协议检查'}, path=path, stream=True, **callbacks, **options)
    assert protocol.closed == protocol.requests
    assert tasks.task_detail(result['id'], path) == result
    assert all(record['task_id'] == result['id'] for _, record in events)
    return result, events


def main():
    with tempfile.TemporaryDirectory(prefix='xumu-stream-') as folder:
        path = Path(folder) / 'app.sqlite3'
        initialize_demo(path)
        # Actual business functions with fragmented IDs/names/JSON and interleaved indices.
        calls = [chunk('先查询档案。'), chunk(calls=[
            fragment(1, 'get_object_', '{"object_type":"house",', 'house-', 'function'),
            fragment(0, 'find_', '{"keyword":"PG-', 'batch-', 'function')]),
            chunk(calls=[fragment(0, 'objects', '001"}', '1'),
                         fragment(1, 'details', '"identifier":"A01"}', '2')]),
            chunk(finish='tool_calls'), NS(choices=[])]
        final = [chunk('PG-001'), chunk('当前存栏120头，'), chunk('所属猪舍为A01。'), chunk(finish='stop')]
        result, events = run(path, [calls, final])
        assert result['status'] == 'completed' and result['report'] == 'PG-001当前存栏120头，所属猪舍为A01。'
        logs = result['tool_calls']
        assert [r['tool_call_id'] for r in logs] == ['batch-1', 'house-2']
        assert [r['status'] for r in logs] == ['success', 'success']
        assert logs[0]['arguments'] == {'keyword': 'PG-001'}
        assert [e for e, _ in events][:3] == ['answer_delta', 'answer_reset', 'tool_started']
        assert ''.join(r['text'] for e, r in events if e == 'answer_delta' and r['round'] == 2) == result['report']
        for log in logs:
            start = next(i for i, (e, r) in enumerate(events) if e == 'tool_started' and r['tool_call_id'] == log['tool_call_id'])
            end = next(i for i, (e, r) in enumerate(events) if e == 'tool' and r['tool_call_id'] == log['tool_call_id'])
            assert start < end and events[start][1]['round'] == log['round']
        native = tasks.load_task(result['id'], path)['messages']
        assert [m['tool_call_id'] for m in native if m['role'] == 'tool'] == ['batch-1', 'house-2']
        print('PASS: real business dispatch after full stream, interleaved calls, provisional reset, deltas and saved final answer.')

        # Interrupted model rounds must not execute buffered calls or save partial answers.
        for ending in ([], [chunk(finish='length')], [RuntimeError('stream interrupted')]):
            result, events = run(path, [[chunk('尚未完成'), chunk(calls=[fragment(0, 'find_objects', '{"keyword":', 'c', 'function')]), *ending]])
            assert result['status'] == 'failed' and result['report'] is None and not result['tool_calls']
            assert not any(e == 'tool_started' for e, _ in events)
            assert events[-1][0] == 'answer_reset'
        result, events = run(path, [calls, [chunk('部分回答'), RuntimeError('network interrupted')]])
        assert result['status'] == 'failed' and result['report'] is None and len(result['tool_calls']) == 2
        assert all(r['status'] == 'success' for r in tasks.load_task(result['id'], path)['tool_calls'])
        result, events = run(path, [[chunk('未取得的引用[99]'), chunk(finish='stop')]])
        assert result['status'] == 'failed' and events[-1][0] == 'answer_reset'
        print('PASS: truncated/missing terminal/exception streams fail without partial dispatch/completion; prior saved tools retained; citation validation retained.')

        # Denied, invalid and skipped calls never receive a false start event.
        invalid = [fragment(0, 'find_objects', '{"keyword":', 'bad-json', 'function'),
                   fragment(1, 'get_object_details', '{}', 'denied', 'function'),
                   fragment(2, 'find_objects', '{"keyword":3}', 'bad-type', 'function')]
        result, events = run(path, [[chunk(calls=invalid), chunk(finish='tool_calls')], final], allowed_tools={'find_objects'})
        assert not any(e == 'tool_started' for e, _ in events)
        assert all(r['status'] == 'error' for r in result['tool_calls'])
        waiting = [fragment(0, 'ask_user', '{"question":"请补充"}', 'ask', 'function'),
                   fragment(1, 'find_objects', '{"keyword":"PG-001"}', 'skip', 'function')]
        result, events = run(path, [[chunk(calls=waiting), chunk(finish='tool_calls')]])
        assert result['status'] == 'waiting_input'
        assert [r['tool_call_id'] for e, r in events if e == 'tool_started'] == ['ask']
        assert result['tool_calls'][1]['status'] == 'skipped'
        result, events = run(path, [calls, final], max_tool_calls=1)
        assert result['status'] == 'completed' and result['limited_conclusion']
        assert sum(e == 'tool_started' for e, _ in events) == 1
        print('PASS: authorization, JSON/schema validation, waiting_input and tool budget precede dispatch; no false starts.')

        # All boundaries of a configured secret, including one-character chunks.
        secret = 'sk-protocol-only-secret'
        for cut in range(1, len(secret)):
            output = []
            safe = model_stream.SafeText([secret], output.append)
            safe.feed('前文' + secret[:cut]); assert ''.join(output) == '前文'
            safe.feed(secret[cut:] + '后文'); safe.feed('', final=True)
            assert ''.join(output) == '前文[REDACTED]后文'
        with patch.object(agent, '_secrets', return_value=[secret]):
            result, events = run(path, [[*[chunk(c) for c in secret], chunk(finish='stop')]])
            assert result['report'] == '[REDACTED]'
            assert ''.join(r['text'] for e, r in events if e == 'answer_delta') == result['report']
        print('PASS: configured secrets split across chunks are withheld/redacted before emission and persistence.')

        # Exercise the actual SSE endpoint, task IDs, terminal payload and failure event.
        for response, status in (([calls, final], 'completed'), ([[chunk('部分文字'), RuntimeError('断流')]], 'failed')):
            events = []
            protocol = Protocol(response, events)
            with patch.object(agent, 'llm_config', return_value=('https://unused.invalid', 'protocol', 'not-a-key')), patch.object(agent, 'OpenAI') as factory:
                factory.return_value.__enter__.return_value = NS(chat=NS(completions=NS(create=protocol.create)))
                with TestClient(create_app(path)) as client:
                    resp = client.post('/api/decision/tasks/stream', json={'question': 'SSE协议检查'})
                    frames = [(block.splitlines()[0][7:], json.loads(block.splitlines()[1][6:])) for block in resp.text.strip().split('\n\n')]
                    assert frames[-1][0] == status
                    final_task = frames[-1][1]
                    assert final_task == tasks.task_detail(final_task['id'], path)
                    assert all(data['task_id'] == final_task['id'] for event, data in frames if event in ('tool_started', 'tool', 'answer_delta', 'answer_reset'))
                    if status == 'failed':
                        assert not any(e == 'completed' for e, _ in frames) and final_task['report'] is None
                    else:
                        assert any(e == 'tool_started' for e, _ in frames) and any(e == 'answer_delta' for e, _ in frames)
        print('PASS: HTTP SSE events correlate with saved Task; failed stream never emits completed.')
    print('All streaming checks passed; temporary database removed; no real model requests.')


if __name__ == '__main__':
    main()
