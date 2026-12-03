// Adapt saved user turns and tool offsets, never native model protocol messages.
export function taskTurns(task) {
  const inputs = task.user_inputs?.length ? task.user_inputs : [{ text: task.question || task.title, context: {}, tool_call_offset: 0 }];
  const calls = task.tool_calls || [], rounds = task.round_tools || [];
  return inputs.map((input, index) => {
    const start = input.tool_call_offset ?? 0, end = inputs[index + 1]?.tool_call_offset ?? calls.length;
    const logs = calls.slice(start, end);
    const last = index === inputs.length - 1;
    const firstRound = index ? (calls[start - 1]?.round || 0) + 1 : 0;
    const lastRound = last ? Infinity : calls[end - 1]?.round ?? firstRound;
    const turnRounds = rounds.filter(r => r.round >= firstRound && r.round <= lastRound);
    const asks = logs.filter(c => c.name === 'ask_user' && c.status === 'success');
    // ask_user ends an execution batch; later calls in that batch are marked skipped.
    const ask = asks.at(-1);
    const waiting = last && task.status === 'waiting_input';
    return {
      key: `${task.id}:${index}`, index, input, last, waiting,
      question: ask?.result?.question || (waiting ? task.pending_question?.question : '') || '',
      report: last ? task.report : null,
      status: last ? task.status : 'answered',
      trace: { ...task, tool_calls: logs, round_tools: turnRounds,
        loaded_skills: last ? task.loaded_skills : turnRounds.at(-1)?.loaded_skills || [] },
    };
  });
}

export async function readAttachments(files) {
  return Promise.all(files.map(async file => {
    if (!/\.(csv|txt)$/i.test(file.name)) throw new Error('临时附件仅支持CSV和TXT。');
    if (file.size > 200000) throw new Error(`${file.name} 超过200KB，请缩小附件。`);
    let content;
    try { content = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()); }
    catch { throw new Error(`${file.name} 须使用UTF-8编码。`); }
    return { filename: file.name, content };
  }));
}
