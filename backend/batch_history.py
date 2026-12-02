"""Dated pig batch facts. Inclusive local dates; no inference from current profile."""
from datetime import date, timedelta

SCHEMA = '''
CREATE TABLE IF NOT EXISTS batch_history_periods (
    record_id TEXT PRIMARY KEY NOT NULL,
    batch_id TEXT NOT NULL REFERENCES pig_batches(batch_id) ON DELETE RESTRICT,
    house_id TEXT NOT NULL REFERENCES pig_houses(house_id) ON DELETE RESTRICT,
    growth_stage TEXT NOT NULL CHECK(length(trim(growth_stage))>0),
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL CHECK(end_date>=start_date),
    cohort_id TEXT CHECK(cohort_id IS NULL OR length(trim(cohort_id))>0),
    UNIQUE(batch_id,start_date)
);
CREATE INDEX IF NOT EXISTS idx_batch_history_scope ON batch_history_periods(batch_id,start_date,end_date);
CREATE INDEX IF NOT EXISTS idx_batch_history_house ON batch_history_periods(house_id,start_date,end_date);
CREATE TRIGGER IF NOT EXISTS batch_history_no_overlap_insert
BEFORE INSERT ON batch_history_periods
WHEN EXISTS (SELECT 1 FROM batch_history_periods h WHERE h.batch_id=NEW.batch_id
             AND h.start_date<=NEW.end_date AND h.end_date>=NEW.start_date)
BEGIN SELECT RAISE(ABORT,'猪群历史周期不能重叠'); END;
CREATE TRIGGER IF NOT EXISTS batch_history_no_overlap_update
BEFORE UPDATE ON batch_history_periods
WHEN EXISTS (SELECT 1 FROM batch_history_periods h WHERE h.batch_id=NEW.batch_id
             AND h.record_id<>OLD.record_id AND h.start_date<=NEW.end_date AND h.end_date>=NEW.start_date)
BEGIN SELECT RAISE(ABORT,'猪群历史周期不能重叠'); END;
'''


def resolve(batch_id, start, end, path=None):
    """Only complete coverage may establish house, stage, or cohort continuity.

    The same explicitly assigned cohort_id can span adjacent management periods.
    Different non-null identifiers are positive evidence of different membership.
    Null cohort_id means no confirmation, not a confirmed membership change.
    """
    from . import db
    start, end, _ = db.time_bounds(start, end)
    if start is None or end is None:
        raise ValueError('历史周期须提供开始和结束日期')
    db.get_batch(batch_id, path)
    with db.connect(path) as conn:
        rows = [dict(r) for r in conn.execute(
            'SELECT * FROM batch_history_periods WHERE batch_id=? AND start_date<=? AND end_date>=? ORDER BY start_date',
            (batch_id, end, start))]
    cursor = date.fromisoformat(start)
    last = date.fromisoformat(end)
    covered = bool(rows)
    for r in rows:
        lo, hi = date.fromisoformat(r['start_date']), date.fromisoformat(r['end_date'])
        if lo > cursor:
            covered = False
        if hi >= last:
            cursor = last
            break
        cursor = max(cursor, hi + timedelta(days=1))
    if not rows or rows[-1]['end_date'] < end:
        covered = False
    def unique(key):
        values = {r[key] for r in rows}
        return next(iter(values)) if covered and len(values)==1 else None
    cohorts = {r['cohort_id'] for r in rows if r['cohort_id'] is not None}
    return {'covered':covered, 'house_id':unique('house_id'), 'growth_stage':unique('growth_stage'),
            'cohort_id':unique('cohort_id'), 'cohort_conflict':len(cohorts)>1,
            'records':rows}
