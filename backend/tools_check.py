"""Small calculation smoke check using original ZIP data in a temporary database.

Run: python -m backend.tools_check. No model calls and no formal demo data writes.
"""

import csv
import io
import json
import math
import tempfile
from pathlib import Path
from statistics import mean
from zipfile import ZipFile

from . import db, standards, tools
from .init_data import DEFAULT_ARCHIVE, initialize_demo


def main():
    with tempfile.TemporaryDirectory(prefix="xumu-tools-check-") as folder:
        path = Path(folder) / "test.sqlite3"
        initialize_demo(path)
        with ZipFile(DEFAULT_ARCHIVE) as package:
            expected = json.loads(package.read("expected_results.json"))
            standards.import_standards(package.read("03_参考标准/reference_standards.csv"), path)
            original_sows = list(csv.DictReader(io.StringIO(package.read("01_养殖数据/reproduction_records.csv").decode("utf-8-sig"))))
        n = tools.analyze_nutrition("PG-001", "2026-08-09", "2026-08-15", path=path)
        e = tools.analyze_environment("2026-08-09", "2026-08-15", house_id="A01", stage="fattening", conditions="高温天气管理", path=path)
        r = tools.compare_reproduction(["S001", "S002", "S003"], 2, 4, path)
        g = tools.compare_growth_periods("PG-001", "2026-08-01", "2026-08-08", "2026-08-15", path=path)
        m = tools.estimate_market_days("PG-001", "2026-08-08", "2026-08-15", 110, path=path)
        previous, current, stats = g["previous"], g["current"], e["statistics"]
        actual = {
            "feed_prev": previous["feed_kg_per_head_day"]["mean"], "feed_current": n["metrics"]["feed_kg_per_head_day"]["mean"],
            "adg_prev_kg": previous["adg_kg_head_day"], "adg_current_kg": current["adg_kg_head_day"],
            "fcr_prev": previous["feed_gain_ratio"], "fcr_current": current["feed_gain_ratio"],
            "current_feed_total_kg": current["total_feed_kg"], "current_gain_total_kg": current["total_gain_kg"],
            "cp_g_head_day": n["metrics"]["crude_protein_g_head_day"]["mean"],
            "lysine_g_head_day": n["metrics"]["total_lysine_g_head_day"]["mean"],
            "current_temp_mean": stats["temperature_c"]["mean"], "current_temp_max": stats["temperature_c"]["max"],
            "current_humidity_mean": stats["humidity_pct"]["mean"], "current_humidity_max": stats["humidity_pct"]["max"],
            "current_nh3_max": stats["ammonia_ppm"]["max"], "current_co2_max": stats["co2_ppm"]["max"],
            "current_temp_above_22_count": e["comparisons"]["temperature_c"]["above_count"],
            "days_to_110": m["estimated_days"],
        }
        for key, value in expected.items():
            assert math.isclose(actual[key], value, rel_tol=0, abs_tol=0.00005), (key, actual[key], value)
        cp = n["comparisons"]["crude_protein_pct"]
        assert (cp["actual_mean"], cp["target"], cp["difference"]) == (13, 14, -1)
        assert current["final_weight_kg"] == 70.15
        for row in r["table"]:
            records = [s for s in original_sows if s["pig_id"] == row["pig"]["pig_id"]]
            assert row["record_count"] == 3
            for field in ("total_born", "born_alive", "weaned"):
                assert row[field]["mean"] == mean(int(s[field]) for s in records)
            assert math.isclose(row["born_alive_rate_pct"], 100 * sum(int(s["born_alive"]) for s in records) / sum(int(s["total_born"]) for s in records))
        assert max(r["table"], key=lambda row: row["born_alive"]["mean"])["pig"]["pig_id"] == "S001"
        print("PASS: all expected_results.json metrics and three-sow means; exact feeding date boundaries")

        assert tools.find_objects("夏季", path=path)[0]["details"]["batch_id"] == "PG-001"
        assert tools.find_objects("大白", "pig", path=path)
        assert tools.get_object_details("batch", "PG-001", path)["house"]["house_id"] == "A01"
        assert tools.analyze_environment("2026-08-09", "2026-08-15", batch_id="PG-001", conditions="高温天气管理", path=path)["statistics"] == stats
        unknown = tools.analyze_environment("2026-08-09", "2026-08-15", batch_id="PG-002", path=path)
        assert unknown["house"] is None and unknown["missing_information"]
        no_context = tools.analyze_environment("2026-08-09", "2026-08-15", house_id="A01", path=path)
        assert no_context["statistics"] == stats
        assert no_context["comparisons"]["temperature_c"]["reference"]["status"] == "needs_context"
        assert e["comparisons"]["humidity_pct"]["judgment"] == "not_evaluated"
        assert n["metrics"]["digestible_energy_mj_head_day"]["mean"] is None
        assert n["comparisons"]["total_lysine_pct"]["reference"]["status"] == "no_match"
        empty = tools.analyze_nutrition("PG-002", "2026-08-15", "2026-08-15", path=path)
        assert empty["record_count"] == 0 and "feed_kg_per_head_day" in empty["missing_information"]
        t = tools.analyze_temporary_nutrition(90, "fattening", 2.5, 13, path=path)
        assert t["metrics"]["crude_protein_g_head_day"]["mean"] == 325
        assert t["comparisons"]["crude_protein_pct"]["reference"]["status"] == "no_match"
        t = tools.analyze_temporary_nutrition(40, "growing", 1.8, 16, .8, path=path)
        assert t["metrics"]["crude_protein_g_head_day"]["mean"] == 288
        assert math.isclose(t["metrics"]["total_lysine_g_head_day"]["mean"], 14.4)
        assert not db.get_feeding_records("PG-002", path=path)
        print("PASS: object queries, historical residence, required environmental conditions and temporary nutrition")

        # Vary both intake and concentration to detect an incorrect product-of-means calculation.
        db.update_row("feeding_records", "F008", {"crude_protein_pct": 20, "digestible_energy_mj_kg": 13.02}, path)
        db.update_row("feeding_records", "F009", {"crude_protein_pct": 10}, path)
        varied = tools.analyze_nutrition("PG-001", "2026-08-09", "2026-08-10", path=path)
        assert math.isclose(varied["metrics"]["crude_protein_g_head_day"]["mean"], (2.3 * 20 * 10 + 2.2 * 10 * 10) / 2)
        assert varied["metrics"]["digestible_energy_mj_head_day"]["count"] == 1
        assert math.isclose(varied["metrics"]["digestible_energy_mj_head_day"]["mean"], 2.3 * 13.02)
        db.update_row("reproduction_records", "R11", {"weaned": None}, path)
        db.delete_row("reproduction_records", "R22", path)
        partial = tools.compare_reproduction(["S001", "S002"], 2, 4, path)["table"]
        assert partial[0]["weaned"]["mean"] == 13 and partial[0]["weaned"]["count"] == 2
        assert partial[1]["missing_parities"] == [3]
        db.delete_row("feeding_records", "F008", path)
        incomplete = tools.analyze_growth("PG-001", "2026-08-08", "2026-08-15", path=path)
        assert incomplete["total_feed_kg"] is None and incomplete["feed_gain_ratio"] is None
        assert incomplete["adg_kg_head_day"] == .63 and incomplete["observed_total_feed_kg"] is not None
        db.update_row("growth_records", "G015", {"count": 119}, path)
        changed = tools.analyze_growth("PG-001", "2026-08-08", "2026-08-15", fixed_group=True, path=path)
        assert changed["total_gain_kg"] is None and changed["feed_gain_ratio"] is None
        db.update_row("growth_records", "G015", {"count": 120, "avg_weight_kg": 65.74}, path)
        assert tools.estimate_market_days("PG-001", "2026-08-08", "2026-08-15", 110, path=path)["estimated_days"] is None
        assert tools.estimate_market_days("PG-001", "2026-08-08", "2026-08-15", 60, path=path)["estimated_days"] == 0
        zero_days = tools.analyze_growth("PG-001", "2026-08-08", "2026-08-08", path=path)
        assert zero_days["adg_kg_head_day"] is None and zero_days["feed_gain_ratio"] is None
        for invoke in (lambda: tools.analyze_temporary_nutrition(feed_kg_per_head_day=-1, path=path),
                       lambda: tools.analyze_growth("PG-001", "2026-08-15", "2026-08-01", path=path),
                       lambda: tools.analyze_nutrition("UNKNOWN", "2026-08-09", "2026-08-15", path=path)):
            try:
                invoke()
            except (ValueError, LookupError):
                pass
            else:
                raise AssertionError("Invalid input was not rejected")
        print("PASS: daily intake math, partial data, changing population, zero denominators and invalid inputs")
        print(json.dumps(actual, ensure_ascii=False, indent=2))
    print("Temporary database removed; formal data untouched. No Embedding/model calls.")


if __name__ == "__main__":
    main()
