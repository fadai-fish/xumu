"""Read-only verification of the unified demo in the configured SQLite database.
Run after python -m backend.init_data. Mutation checks use a disposable temporary DB.
"""
import json
from zipfile import ZipFile
from . import db, batch_history, tools
from .init_data import DEFAULT_ARCHIVE, read_csv


def check_history_operations():
    """Mutation checks use an automatically removed temporary database only."""
    import csv
    import io
    import tempfile
    from pathlib import Path
    from fastapi.testclient import TestClient
    from .main import create_app
    from .init_data import initialize_demo

    with tempfile.TemporaryDirectory(prefix="xumu-stage51-") as folder:
        path = Path(folder) / "check.sqlite3"
        initialize_demo(path)
        route = "/api/batch_history_periods"
        first = dict(record_id="CHECK-H1", batch_id="PG-002", house_id="A02",
                     growth_stage="growing", start_date="2026-08-01", end_date="2026-08-07", cohort_id="CHECK-C1")
        second = {**first, "record_id": "CHECK-H2", "start_date": "2026-08-08", "end_date": "2026-08-15"}
        with TestClient(create_app(path)) as client:
            assert client.post(route, json=first).status_code == 201
            assert client.get(route + "/CHECK-H1").json() == first
            # Inclusive boundary: touching on August 7 overlaps; August 8 is adjacent.
            overlap = client.post(route, json={**second, "start_date": "2026-08-07"})
            assert overlap.status_code == 409 and "不能重叠" in overlap.json()["detail"]
            assert client.post(route, json=second).status_code == 201
            assert client.patch(route + "/CHECK-H2", json={"start_date": "2026-08-07"}).status_code == 409
            assert client.get(route + "/CHECK-H2").json()["start_date"] == "2026-08-08"
            filtered = client.get(route, params={"object_id": "PG-002", "start": "2026-08-05", "end": "2026-08-09"}).json()
            assert filtered["total"] == 2  # Intersection, not just start-date filtering.
            assert client.get(route, params={"q": "PG-002"}).json()["total"] == 2
            assert client.get(route, params={"q": "CHECK-C1"}).json()["total"] == 2
            assert client.get(route, params={"q": "A02"}).json()["total"] == 2
            assert batch_history.resolve("PG-002", "2026-08-01", "2026-08-15", path)["cohort_id"] == "CHECK-C1"
            assert client.put(route + "/CHECK-H2", json={**second, "cohort_id": "CHECK-C2"}).status_code == 200
            assert batch_history.resolve("PG-002", "2026-08-01", "2026-08-15", path)["cohort_conflict"]
            assert client.patch(route + "/CHECK-H2", json={"cohort_id": None}).status_code == 200
            assert batch_history.resolve("PG-002", "2026-08-01", "2026-08-15", path)["cohort_id"] is None
            assert client.patch(route + "/CHECK-H2", json={"start_date": "2026-08-09"}).status_code == 200
            assert not batch_history.resolve("PG-002", "2026-08-01", "2026-08-15", path)["covered"]
            assert db.get_batch_house("PG-002", "2026-08-01", "2026-08-15", path)["house"] is None
            assert client.put(route + "/CHECK-H2", json={**second, "house_id": "A03", "growth_stage": "fattening"}).status_code == 200
            resolved = batch_history.resolve("PG-002", "2026-08-01", "2026-08-15", path)
            assert resolved["covered"] and resolved["house_id"] is None and resolved["growth_stage"] is None
            assert client.patch(route + "/CHECK-H2", json={"house_id": "MISSING"}).status_code == 422
            assert client.patch(route + "/CHECK-H2", json={"end_date": "2026-07-31"}).status_code == 422
            assert client.delete(route + "/CHECK-H1").status_code == 204
            assert client.get(route + "/CHECK-H1").status_code == 404
            assert client.delete(route + "/CHECK-H2").status_code == 204

            def upload(rows):
                buffer = io.StringIO(newline="")
                writer = csv.DictWriter(buffer, fieldnames=first.keys())
                writer.writeheader()
                writer.writerows(rows)
                return client.post(route + "/import", files={"file": ("history.csv", buffer.getvalue().encode(), "text/csv")})

            template = client.get(route + "/template")
            assert template.status_code == 200 and "cohort_id" in template.text
            # The second line may be valid but must roll back if the next line overlaps or has a bad FK.
            for bad in ({**second, "start_date": "2026-08-07"}, {**second, "house_id": "MISSING"},
                        {**second, "batch_id": "MISSING"}, {**first}):
                response = upload([first, bad])
                assert response.status_code == 422
                assert response.json()["errors"][0]["row"] == 3
                assert not db.list_rows("batch_history_periods", object_id="PG-002", path=path)
            assert upload([first, second]).json()["inserted"] == 2
            assert upload([first]).status_code == 422
            # Reinitialization preserves user edits to seed records and user-created histories.
            history_id = db.list_rows("batch_history_periods", object_id="PG-001", path=path)[0]["record_id"]
            assert client.patch(route + "/" + history_id, json={"cohort_id": "USER-EDIT"}).status_code == 200
            repeated = initialize_demo(path)
            assert all(item["inserted"] == 0 for item in repeated["tables"].values())
            assert db.get_row("batch_history_periods", history_id, path)["cohort_id"] == "USER-EDIT"
            assert client.get(route + "/CHECK-H1").status_code == 200

        # Equal headcounts do not erase a known cohort change, even with caller confirmation.
        for table in ("feeding_records", "growth_records"):
            for row in db.list_rows(table, object_id="PG-008", path=path):
                db.update_row(table, row["record_id"], {"count": 100}, path)
        changed = tools.analyze_growth("PG-008", "2026-08-08", "2026-08-15", True, path)
        assert not changed["fixed_group"] and changed["total_gain_kg"] is None and changed["feed_gain_ratio"] is None
        assert changed["adg_kg_head_day"] is not None  # Only a descriptive change in mean weight.
        assert tools.estimate_market_days("PG-008", "2026-08-08", "2026-08-15", 110, True, path)["estimated_days"] is None
        # Historical reference context must not silently substitute the current snapshot.
        nutrition = tools.analyze_nutrition("PG-001", "2026-08-02", "2026-08-08", path=path)
        assert nutrition["reference_context"]["weight_kg"] == 65.74
        assert nutrition["reference_context"]["stage_source"] == "batch_history_periods"
        environment = tools.analyze_environment("2026-08-09 08:00:00", "2026-08-09 12:00:00", batch_id="PG-001", path=path)
        assert environment["weight_basis"]["date"] == "2026-08-08"
        assert environment["weight_kg"] == 65.74
        switched = tools.analyze_environment("2026-08-10 08:00:00", "2026-08-10 12:00:00", batch_id="PG-008", path=path)
        assert switched["weight_kg"] is None and switched["weight_basis"]["source"] is None
        db.delete_row("growth_records", "G008", path)
        missing = tools.analyze_nutrition("PG-001", "2026-08-02", "2026-08-08", path=path)
        assert missing["reference_context"]["weight_kg"] is None
        assert "weight_kg" in missing["missing_information"]
        with db.connect(path) as conn:
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    print("PASS: 历史HTTP CRUD、日期交集、闭区间重叠、双外键、CSV事务回滚、用户修改保留、群体冲突及历史体重；临时库已清理。")


def main():
    path = db.database_path()
    if not path.is_file():
        raise SystemExit(f'原业务数据库不存在：{path}；先执行 python -m backend.init_data')
    mismatches=[]
    with ZipFile(DEFAULT_ARCHIVE) as z, db.connect(path) as conn:
        manifest=json.loads(z.read('demo_manifest.json'))
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert not conn.execute('PRAGMA foreign_key_check').fetchall(), '存在外键异常'
        for table in db.TABLES:
            records, errors=read_csv(table,z.read(f'01_养殖数据/{table}.csv'))
            assert not errors, errors
            pk=db.TABLES[table]['pk']
            for _, expected in records:
                actual=conn.execute(f'SELECT * FROM {table} WHERE {pk}=?',(expected[pk],)).fetchone()
                if actual is None or any(actual[k]!=v for k,v in expected.items()):
                    mismatches.append((table,expected[pk]))
        counts={t:conn.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in db.TABLES}
        print(json.dumps({'database':str(path),'seed_expected':manifest['counts'],'actual':counts,'seed_missing_or_modified':mismatches},ensure_ascii=False,indent=2))
        assert not mismatches, '存在未导入或用户已修改的模拟记录；未自动覆盖。请检查后再演示。'
        # Explicitly check current house snapshot counts against active sow and current batch counts on this seed.
        for h in conn.execute('SELECT * FROM pig_houses'):
            batch_count=conn.execute('SELECT COALESCE(SUM(count),0) FROM pig_batches WHERE house_id=?',(h['house_id'],)).fetchone()[0]
            breeding_count=conn.execute("SELECT COUNT(*) FROM breeding_pigs WHERE house_id=? AND status IN ('在群','active')",(h['house_id'],)).fetchone()[0]
            assert h['current_count']==batch_count+breeding_count and h['current_count']<=h['capacity'], h['house_id']
        for row in conn.execute('SELECT * FROM feeding_records'):
            assert abs(row['total_feed_kg'] - row['count'] * row['feed_kg_per_head_day']) < 0.01, row['record_id']
        for row in conn.execute('SELECT * FROM pig_batches'):
            latest = conn.execute('SELECT * FROM growth_records WHERE batch_id=? AND date=?', (row['batch_id'], row['as_of_date'])).fetchone()
            if latest:
                assert latest['avg_weight_kg'] == row['avg_weight_kg'] and latest['count'] == row['count'], row['batch_id']
    start,split,end='2026-08-01','2026-08-08','2026-08-15'
    assert db.get_batch_house('PG-004',start,end,path)['house']['house_id']=='A03'
    assert db.get_batch_house('PG-002',start,end,path)['house'] is None
    assert batch_history.resolve('PG-008',start,end,path)['cohort_conflict']
    assert not batch_history.resolve('PG-008',start,'2026-08-08',path)['cohort_conflict']
    assert tools.analyze_growth('PG-008',split,end,True,path)['feed_gain_ratio'] is None
    original=tools.compare_growth_periods('PG-001',start,split,end,path=path)
    assert abs(original['previous']['adg_kg_head_day']-.82)<1e-8
    assert abs(original['current']['adg_kg_head_day']-.63)<1e-8
    for b in ['PG-003','PG-004','PG-005','PG-006','PG-007','PG-009','PG-010','PG-011','PG-012']:
        result=tools.compare_growth_periods(b,start,split,end,path=path)
        assert result['previous']['fixed_group'] and result['current']['fixed_group'],b
        assert result['current']['feed_gain_ratio'] is not None,b
    assert tools.analyze_environment(split,end,batch_id='PG-004',path=path)['house']['house_id']=='A03'
    declines = []
    for batch in db.list_rows('pig_batches', path=path):
        if batch['growth_stage'] != 'fattening':
            continue
        result = tools.compare_growth_periods(batch['batch_id'], start, split, end, path=path)
        delta = result['changes']['adg_kg_head_day']['difference']
        if result['previous']['fixed_group'] and result['current']['fixed_group'] and delta is not None and delta < 0:
            declines.append((delta, batch['batch_id']))
    assert [batch_id for _, batch_id in sorted(declines)] == ['PG-004', 'PG-005', 'PG-006', 'PG-001']
    print('PASS: 统一数据、外键、档案头数、历史覆盖、固定群体保护、原有生产指标及新增猪群专业工具。')
    check_history_operations()

if __name__=='__main__':main()
