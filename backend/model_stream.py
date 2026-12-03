"""Receive one native Chat Completions stream; never execute partial tool calls."""
from types import SimpleNamespace as NS


class SafeText:
    """Hold possible secret prefixes across chunks before publishing provisional text."""
    def __init__(self, secrets, emit):
        self.secrets = sorted(set(filter(None, secrets)), key=len, reverse=True)
        self.emit = emit
        self.pending = ''

    def feed(self, text, final=False):
        self.pending += text
        for secret in self.secrets:
            self.pending = self.pending.replace(secret, '[REDACTED]')
        keep = 0
        if not final:
            for secret in self.secrets:
                for length in range(1, min(len(secret), len(self.pending) + 1)):
                    if self.pending.endswith(secret[:length]):
                        keep = max(keep, length)
        cut = len(self.pending) - keep
        ready, self.pending = self.pending[:cut], self.pending[cut:]
        if ready and self.emit:
            self.emit(ready)


def receive(client, request, *, on_text=None, secrets=()):
    """Return the same message shape as a non-stream response, after full consumption."""
    content, calls, finish_reason = [], {}, None
    safe = SafeText(secrets, on_text)
    stream = client.chat.completions.create(**request)
    try:
        for chunk in stream:
            if not chunk.choices:  # usage-only/empty chunk
                continue
            if len(chunk.choices) != 1 or chunk.choices[0].index != 0:
                raise ValueError('流式响应包含非预期的choice索引')
            choice = chunk.choices[0]
            delta = choice.delta
            text = getattr(delta, 'content', None) or ''
            fragments = getattr(delta, 'tool_calls', None) or []
            if finish_reason is not None:
                if text or fragments or choice.finish_reason is not None:
                    raise ValueError('模型结束后仍返回响应内容')
                continue
            if text:
                content.append(text)
                safe.feed(text)
            for fragment in fragments:
                index = fragment.index
                if type(index) is not int or index < 0:
                    raise ValueError('无效的流式tool_call索引')
                call = calls.setdefault(index, {'id': '', 'type': None, 'name': '', 'arguments': ''})
                call['id'] += fragment.id or ''
                if fragment.type:
                    if call['type'] and call['type'] != fragment.type:
                        raise ValueError('流式tool_call类型不一致')
                    call['type'] = fragment.type
                if fragment.function:
                    call['name'] += fragment.function.name or ''
                    call['arguments'] += fragment.function.arguments or ''
            if choice.finish_reason is not None:
                finish_reason = choice.finish_reason
        if finish_reason not in ('stop', 'tool_calls'):
            raise ValueError(f'模型流式响应未正常结束：finish_reason={finish_reason}；未执行可能被截断的调用')
        if sorted(calls) != list(range(len(calls))):
            raise ValueError('流式tool_call索引不连续')
        safe.feed('', final=True)
        message = NS(content=''.join(content) or None, tool_calls=[
            NS(id=c['id'], type=c['type'], function=NS(name=c['name'], arguments=c['arguments']))
            for _, c in sorted(calls.items())] or None)
        return NS(choices=[NS(message=message, finish_reason=finish_reason)])
    finally:
        close = getattr(stream, 'close', None)
        if close:
            close()
