// Presentation selection only: saved tool calls are never modified or discarded.
export const professional = ["analyze_nutrition", "analyze_temporary_nutrition", "analyze_environment", "compare_reproduction", "analyze_growth", "compare_growth_periods", "estimate_market_days"];
const stable = value => JSON.stringify(value, (_, v) => v && !Array.isArray(v) && typeof v === "object" ? Object.fromEntries(Object.keys(v).sort().map(k => [k, v[k]])) : v);
const family = c => c.name.includes("nutrition") ? "nutrition" : ["analyze_growth", "compare_growth_periods"].includes(c.name) ? "production" : c.name;
function scope(c) {
  const r = c.result.current || c.result.growth_basis || c.result;
  const a = c.arguments || {}, p = r.period || {};
  return {
    batch: r.object?.batch_id || r.batch?.batch_id || c.result.batch_id || a.batch_id,
    // Only use a house association actually returned by the environment analysis.
    house: r.house?.house_id || a.house_id,
    pigs: a.pig_ids?.slice().sort(),
    start: p.feed_start || p.start || a.start,
    end: p.feed_end || p.end || a.end,
  };
}
function sameObject(a, b) {
  if (a.batch && b.batch) return a.batch === b.batch;
  if (a.house && b.house) return a.house === b.house;
  return a.pigs?.length && b.pigs?.length && stable(a.pigs) === stable(b.pigs);
}
function compatible(old, current) {
  const a = scope(old), b = scope(current);
  if (!sameObject(a,b)) return false;
  for (const key of ["start", "end"]) if (a[key] && b[key] && a[key] !== b[key]) return false;
  for (const key of ["stage", "weight_kg", "conditions", "fixed_group"]) {
    const x = old.arguments?.[key], y = current.arguments?.[key];
    if (x != null && y != null && stable(x) !== stable(y)) return false;
  }
  return true;
}
export function selectResults(task) {
  const logs = task.tool_calls || [];
  const all = logs.map((c,index) => ({...c,index})).filter(c => c.status === "success" && professional.includes(c.name) && c.result);
  // Older histories without offsets can still display individually labelled results.
  const inputs = task.user_inputs?.length && task.user_inputs.every(i => Number.isInteger(i.tool_call_offset)) ? task.user_inputs : [{tool_call_offset:0,context:{}}];
  let active = [], context = {};
  inputs.forEach((input, turn) => {
    const offset = input.tool_call_offset, end = inputs[turn+1]?.tool_call_offset ?? logs.length;
    const newest = all.filter(c => c.index >= offset && c.index < end);
    const patch = input.context || {};
    const changed = ["objects", "period", "conditions", "temporary_data"].some(key => key in patch && stable(patch[key]) !== stable(context[key]));
    context = {...context, ...patch};
    // Confirm earlier scopes against this turn's actual calculations. Unknown scope or
    // text-only condition changes stay separately available in historical details.
    const retained = changed ? [] : active.filter(c => !newest.some(n => family(n) === family(c))
      && newest.some(n => compatible(c,n))
      && newest.every(n => !sameObject(scope(c),scope(n)) || compatible(c,n)));
    const latest = new Map();
    for (const c of [...retained, ...newest]) latest.set(c.name + stable(c.arguments), c);
    active = [...latest.values()];
  });
  active = active.filter(c => c.name !== "analyze_growth" || !active.some(x => x.name === "compare_growth_periods" && [x.result.previous, x.result.current].some(r => r?.object?.batch_id === c.result.object?.batch_id && stable(r.period) === stable(c.result.period))));
  const indices = new Set(active.map(c => c.index));
  const offset = inputs.at(-1).tool_call_offset;
  return {active: active.map(c => ({...c,retained:c.index < offset})), historical: all.filter(c => !indices.has(c.index))};
}
