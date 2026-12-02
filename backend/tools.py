"""Read-only livestock queries and deterministic calculations; no model calls.

Dates are Shanghai business dates. Growth periods use end-of-day weights and
feed from (start, end]. All other date ranges include both calendar dates.
Run examples: python -m backend.tools demo '{"target_weight_kg":110}'
"""

import argparse
import json
import math
from datetime import date, datetime, timedelta
from decimal import Decimal

from pydantic import Field

from . import db
from .knowledge import search_knowledge  # Reuse the real retrieval function unchanged.
from .schemas import BusinessData, Percent, Positive, Nonnegative
from .standards import query_reference_standards


OBJECT_TABLES = {"batch": "pig_batches", "house": "pig_houses", "pig": "breeding_pigs"}


def find_objects(keyword, object_type=None, path=None):
    """Search IDs, names or breeds; object_type is batch, house or pig."""
    if not isinstance(keyword, str) or not keyword.strip():
        raise ValueError("请提供对象编号、名称或关键词")
    if object_type is not None and object_type not in OBJECT_TABLES:
        raise ValueError("object_type须为batch、house或pig")
    kinds = [object_type] if object_type else OBJECT_TABLES
    return [{"object_type": kind, "details": row} for kind in kinds
            for row in db.list_rows(OBJECT_TABLES[kind], q=keyword.strip(), path=path)]


def get_object_details(object_type, identifier, path=None):
    """Return current profile and relationships, never infer historical residence."""
    if object_type not in OBJECT_TABLES:
        raise ValueError("object_type须为batch、house或pig")
    row = db.get_row(OBJECT_TABLES[object_type], identifier, path)
    result = {"object_type": object_type, "details": row}
    if object_type == "house":
        result["batches"] = db.list_rows("pig_batches", object_id=identifier, path=path)
        result["breeding_pigs"] = db.list_rows("breeding_pigs", object_id=identifier, path=path)
    else:
        result["house"] = db.get_row("pig_houses", row["house_id"], path)
    result["note"] = "关联信息来自当前档案，不表示历史归属；种猪档案未记录具体生理阶段或当前体重。"
    return result


def _days(start, end):
    if start is None or end is None:
        raise ValueError("须提供开始和结束日期")
    db.time_bounds(start, end)
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]


def _stats(values, unit):
    valid = [value for value in values if value is not None]
    return {"mean": math.fsum(valid) / len(valid) if valid else None,
            "min": min(valid) if valid else None, "max": max(valid) if valid else None,
            "count": len(valid), "unit": unit}


def _comparison(values, domain, metric, unit, stage, weight_kg, conditions, path):
    reference = query_reference_standards(domain, metric, unit, stage, weight_kg, conditions, path)
    valid = [value for value in values if value is not None]
    result = {"actual_mean": math.fsum(valid) / len(valid) if valid else None,
              "unit": unit, "reference": reference, "judgment": "not_evaluated"}
    if reference["status"] != "matched" or not valid:
        result["reason"] = reference["message"] if reference["status"] != "matched" else "缺少实际指标数据，不能评价"
        return result
    # Multiple matching rows may be used only when the existing matcher confirms agreement.
    row = reference["matches"][0]
    lower, upper = row["lower"], row["upper"]
    mean = result["actual_mean"]
    result.update(lower=lower, upper=upper,
                  below_count=sum(value < lower for value in valid) if lower is not None else 0,
                  above_count=sum(value > upper for value in valid) if upper is not None else 0,
                  valid_count=len(valid))
    result["judgment"] = ("below_reference" if lower is not None and mean < lower else
                          "above_reference" if upper is not None and mean > upper else "within_reference")
    if lower == upper:
        result["target"] = lower
        result["difference"] = mean - lower
        result["difference_unit"] = "百分点" if unit == "%" else unit
    return result


def _nutrition(rows, weight_kg, stage, conditions, path):
    daily = []
    for row in rows:
        item = dict(row)
        feed = row.get("feed_kg_per_head_day")
        for source, output, factor in (("crude_protein_pct", "crude_protein_g_head_day", 10),
                                       ("total_lysine_pct", "total_lysine_g_head_day", 10),
                                       ("digestible_energy_mj_kg", "digestible_energy_mj_head_day", 1)):
            value = row.get(source)
            item[output] = feed * value * factor if feed is not None and value is not None else None
        daily.append(item)
    units = {"feed_kg_per_head_day": "kg/头/天", "crude_protein_pct": "%", "total_lysine_pct": "%",
             "digestible_energy_mj_kg": "MJ/kg", "crude_protein_g_head_day": "g/头/天",
             "total_lysine_g_head_day": "g/头/天", "digestible_energy_mj_head_day": "MJ/头/天"}
    metrics = {key: _stats([row.get(key) for row in daily], unit) for key, unit in units.items()}
    comparisons = {key: _comparison([row.get(key) for row in daily], "nutrition", key, units[key],
                                    stage, weight_kg, conditions, path)
                   for key in ("crude_protein_pct", "total_lysine_pct", "digestible_energy_mj_kg")}
    missing = [key for key in ("feed_kg_per_head_day", "crude_protein_pct", "total_lysine_pct", "digestible_energy_mj_kg")
               if not rows or any(row.get(key) is None for row in rows)]
    if weight_kg is None:
        missing.append("weight_kg")
    if not stage:
        missing.append("stage")
    totals = [row["total_feed_kg"] for row in rows if row.get("total_feed_kg") is not None]
    return {"record_count": len(rows), "metrics": metrics, "daily": daily,
            "observed_total_feed_kg": math.fsum(totals) if totals else None,
            "comparisons": comparisons, "missing_information": missing,
            "limitations": ["按有效日逐日计算摄入后取均值；浓度为有效日算术均值，各指标有效天数单独展示，缺值不当作0。",
                            "总赖氨酸仅与同口径标准比较，不与SID赖氨酸比较。",
                            "指南目标不是法规限值；可计算部分指标不代表日粮整体营养充分。"]}


def analyze_nutrition(batch_id, start, end, conditions=None, path=None):
    """Inclusive feeding dates; use historical stage and dated end weight for references."""
    days = _days(start, end)
    batch = db.get_batch(batch_id, path)
    rows = db.get_feeding_records(batch_id, start, end, path)
    history = db.batch_history.resolve(batch_id, start, end, path)
    end_growth = db.get_growth_records(batch_id, end, end, path)
    weight = end_growth[0]["avg_weight_kg"] if end_growth else (batch["avg_weight_kg"] if batch["as_of_date"] == end else None)
    historical_stage = history["growth_stage"] or (batch["growth_stage"] if start == end == batch["as_of_date"] else None)
    result = _nutrition(rows, weight, historical_stage, conditions, path)
    missing_dates = sorted(set(days) - {row["date"] for row in rows})
    result.update(object=batch, period={"start": start, "end": end}, missing_dates=missing_dates,
                  total_feed_kg=result["observed_total_feed_kg"] if not missing_dates else None)
    if missing_dates:
        result["limitations"].append("饲喂日期不完整，仅汇总已记录耗料；不能作为完整周期总耗料。")
    if not rows:
        result["limitations"].append("该猪群在所选周期无饲喂记录；需补充日采食量及所分析的营养成分。")
    result["history"] = history
    result["reference_context"] = {
        "stage": historical_stage, "weight_kg": weight, "weight_date": end if weight is not None else None,
        "stage_source": "batch_history_periods" if history["growth_stage"] else "pig_batches" if historical_stage else None,
        "weight_source": "growth_records" if end_growth else "pig_batches" if weight is not None else None,
    }
    result["limitations"].append("标准匹配使用分析期末有效体重和完整覆盖周期的历史阶段；单日与档案日期一致时可采用当日档案阶段。缺少依据时不推断，期末体重仅代表该时点。")
    return result


class TemporaryNutrition(BusinessData):
    weight_kg: Positive | None = None
    stage: str | None = Field(default=None, min_length=1)
    feed_kg_per_head_day: Nonnegative | None = None
    crude_protein_pct: Percent | None = None
    total_lysine_pct: Percent | None = None
    digestible_energy_mj_kg: Positive | None = None


def analyze_temporary_nutrition(weight_kg=None, stage=None, feed_kg_per_head_day=None,
                                crude_protein_pct=None, total_lysine_pct=None,
                                digestible_energy_mj_kg=None, conditions=None, path=None):
    """One supplied daily ration, using kg, percent (13 means 13%), and MJ/kg. No writes."""
    row = TemporaryNutrition(weight_kg=weight_kg, stage=stage, feed_kg_per_head_day=feed_kg_per_head_day,
                             crude_protein_pct=crude_protein_pct, total_lysine_pct=total_lysine_pct,
                             digestible_energy_mj_kg=digestible_energy_mj_kg).model_dump()
    weight, stage = row.pop("weight_kg"), row.pop("stage")
    return {"temporary": True, "weight_kg": weight, "stage": stage,
            **_nutrition([row], weight, stage, conditions, path)}


def analyze_environment(start, end, *, house_id=None, batch_id=None, stage=None,
                        weight_kg=None, conditions=None, path=None):
    """Inclusive dates or exact timestamps. High-temperature context is never assumed."""
    if bool(house_id) == bool(batch_id):
        raise ValueError("须且只能指定house_id或batch_id之一")
    if start is None or end is None:
        raise ValueError("须提供开始和结束日期/时间")
    lower, upper, exclusive = db.time_bounds(start, end, is_timestamp=True)
    result = {"period": {"start": start, "end": end}, "limitations": ["最高值仅为已记录采样最高值，不代表全天最高值；样本计数不代表异常持续时长。"]}
    if batch_id:
        batch = db.get_batch(batch_id, path)
        result["batch"] = batch
        end_day = (datetime.fromisoformat(upper) - timedelta(microseconds=int(exclusive))).date().isoformat()
        association = db.get_batch_house(batch_id, lower[:10], end_day, path)
        result["association_basis"] = association["basis"]
        result["history"] = association["history"]
        if association["house"] is None:
            result.update(house=None, statistics={}, comparisons={}, trend=[], missing_information=["分析周期内的历史猪舍归属"])
            return result
        house_id = association["house"]["house_id"]
        stage = stage or association["history"]["growth_stage"]
        if weight_kg is None:
            # Exact intraday queries cannot use a weight measured later that day.
            weight_day = end_day if exclusive else (date.fromisoformat(end_day) - timedelta(days=1)).isoformat()
            end_growth = db.get_growth_records(batch_id, weight_day, weight_day, path)
            weight_kg = end_growth[0]["avg_weight_kg"] if end_growth else (batch["avg_weight_kg"] if batch["as_of_date"] == weight_day else None)
            if not exclusive and db.batch_history.resolve(batch_id, weight_day, end_day, path)["cohort_id"] is None:
                weight_kg = None  # Never carry a previous group's weight across a membership change or gap.
            result["weight_basis"] = {"date": weight_day if weight_kg is not None else None,
                                      "source": None if weight_kg is None else "growth_records" if end_growth else "pig_batches"}
        else:
            result["weight_basis"] = {"source": "caller"}
        result["limitations"].append("默认阶段来自完整覆盖周期的历史记录；整日查询用期末日末体重，日内查询仅在同一群体连续性明确时用前一日末体重。调用者可提供实际阶段与体重，缺少依据时不推断。")
    result["house"] = db.get_row("pig_houses", house_id, path)
    rows = db.get_environment_records(house_id, start, end, path)
    units = {"temperature_c": "℃", "humidity_pct": "%", "ammonia_ppm": "ppm", "co2_ppm": "ppm"}
    result["statistics"] = {key: _stats([row[key] for row in rows], unit) for key, unit in units.items()}
    result["comparisons"] = {key: _comparison([row[key] for row in rows], "environment", key, unit,
                                             stage, weight_kg, conditions, path) for key, unit in units.items()}
    missing = [] if rows else ["所选猪舍和周期的环境记录"]
    for comparison in result["comparisons"].values():
        for item in comparison["reference"]["missing_conditions"]:
            missing.extend(item["missing"])
    result.update(stage=stage, weight_kg=weight_kg, conditions=conditions, trend=rows, missing_information=list(dict.fromkeys(missing)))
    return result


def compare_reproduction(pig_ids, parity_min, parity_max, path=None):
    """Same requested parity range for every sow; descriptive phenotype statistics only."""
    if not isinstance(pig_ids, list) or not pig_ids or any(not isinstance(p, str) or not p for p in pig_ids):
        raise ValueError("须提供非空种母猪编号列表")
    if any(type(p) is not int or p < 1 for p in (parity_min, parity_max)) or parity_min > parity_max:
        raise ValueError("须提供正整数胎次范围，起始胎次不能大于结束胎次")
    pigs = [db.get_row("breeding_pigs", pig_id, path) for pig_id in dict.fromkeys(pig_ids)]
    if any(pig["sex"] != "female" for pig in pigs):
        raise ValueError("繁殖对比仅支持种母猪")
    records = db.get_reproduction_comparison([p["pig_id"] for p in pigs], parity_min, parity_max, path)
    table = []
    for pig in pigs:
        rows = [row for row in records if row["pig_id"] == pig["pig_id"]]
        missing = sorted(set(range(parity_min, parity_max + 1)) - {row["parity"] for row in rows})
        born = sum(row["total_born"] for row in rows)
        table.append({"pig": pig, "record_count": len(rows), "missing_parities": missing,
                      "total_born": _stats([row["total_born"] for row in rows], "头/胎"),
                      "born_alive": _stats([row["born_alive"] for row in rows], "头/胎"),
                      "weaned": _stats([row["weaned"] for row in rows], "头/胎"),
                      "born_alive_rate_pct": 100 * sum(row["born_alive"] for row in rows) / born if born else None,
                      "limitations": (["缺少对应胎次，均值仅反映已有记录，直接比较存在样本差异。"] if missing else [])
                                      + (["部分断奶数缺失，按有效记录计算，未按0计入。"] if any(r["weaned"] is None for r in rows) else [])
                                      + (["总产仔数分母为0或无记录，无法计算产活仔率。"] if not born else [])})
    return {"parity_range": {"min": parity_min, "max": parity_max}, "table": table, "records": records,
            "limitations": ["产活仔率为所选胎次活仔总数/总产仔数×100%；均值按各指标有效记录数计算。",
                            "结果仅为繁殖表型统计，不能代替遗传育种值、综合评分或自动淘汰决策。"]}


def analyze_growth(batch_id, start, end, fixed_group=None, path=None):
    """End-of-day growth endpoints; feed covers (start, end].

    fixed_group=True means the caller has confirmed no entries/exits over this
    exact period. Consistent headcounts alone do not establish continuity.
    """
    days = _days(start, end)
    if fixed_group is not None and type(fixed_group) is not bool:
        raise ValueError("fixed_group须为布尔值或空")
    batch = db.get_batch(batch_id, path)
    growth = db.get_growth_records(batch_id, start, end, path)
    feed_days = days[1:]
    feeding = db.get_feeding_records(batch_id, feed_days[0], end, path) if feed_days else []
    by_date = {row["date"]: row for row in growth}
    first, last = by_date.get(start), by_date.get(end)
    missing = []
    if first is None:
        missing.append("起始日末称重")
    if last is None:
        missing.append("期末日末称重")
    elapsed = len(days) - 1
    delta = Decimal(str(last["avg_weight_kg"])) - Decimal(str(first["avg_weight_kg"])) if first and last else None
    adg = float(delta / elapsed) if delta is not None and elapsed else None
    missing_feed = sorted(set(feed_days) - {row["date"] for row in feeding})
    observed_feed = math.fsum(row["total_feed_kg"] for row in feeding) if feeding else None
    complete_feed = bool(feed_days) and not missing_feed
    counts = {row["count"] for row in growth + feeding}
    history = db.batch_history.resolve(batch_id, start, end, path)
    known_cohort = history["cohort_id"] is not None
    confirmed = not history["cohort_conflict"] and (fixed_group is True or (fixed_group is None and known_cohort))
    fixed = confirmed and len(counts) == 1
    limits = ["体重为日末称重；耗料日期不包含起始称重当天。"]
    if not elapsed:
        limits.append("称重间隔为0天，不能计算日增重或料肉比。")
    if history["cohort_conflict"]:
        limits.append("历史记录显示周期跨越不同群体标识，即使头数相同或传入fixed_group=true，也不能确认固定群体。")
    if not fixed:
        missing.append("固定群体连续性及一致头数")
        limits.append("缺少固定群体确认或记录存在头数变化，不能确定群体总增重和料肉比；平均体重差仅作描述。")
    if missing_feed:
        missing.append("完整周期饲喂记录")
        limits.append("饲喂记录不完整，保留已记录耗料与采食均值，不计算完整周期料肉比。")
    gain = float(delta * next(iter(counts))) if delta is not None and fixed else None
    fcr = observed_feed / gain if gain is not None and gain > 0 and complete_feed and elapsed else None
    if gain is not None and gain <= 0:
        limits.append("总增重不为正，不能计算料肉比。")
    return {"object": batch, "period": {"start_end_of_day": start, "end_end_of_day": end,
                                        "feed_start": feed_days[0] if feed_days else None, "feed_end": end, "days": elapsed},
            "initial_weight_kg": first["avg_weight_kg"] if first else None,
            "final_weight_kg": last["avg_weight_kg"] if last else None,
            "adg_kg_head_day": adg, "total_feed_kg": observed_feed if complete_feed else None,
            "observed_total_feed_kg": observed_feed, "total_gain_kg": gain, "feed_gain_ratio": fcr,
            "feed_kg_per_head_day": _stats([row["feed_kg_per_head_day"] for row in feeding], "kg/头/天"),
            "fixed_group": fixed,
            "fixed_group_basis": (None if not fixed else "调用者确认本周期无进出群且记录头数一致" if fixed_group is True else
                                  "历史管理记录完整覆盖周期且确认群体成员一致"),
            "history": history,
            "growth_trend": growth, "feeding_records": feeding, "missing_feed_dates": missing_feed,
            "missing_information": missing, "limitations": limits}


def compare_growth_periods(batch_id, start, split, end, fixed_group=None, path=None):
    """Compare adjacent end-of-day periods [start, split] and [split, end]."""
    _days(start, split)
    _days(split, end)
    if not start < split < end:
        raise ValueError("两个相邻周期须满足start < split < end")
    previous = analyze_growth(batch_id, start, split, fixed_group, path)
    current = analyze_growth(batch_id, split, end, fixed_group, path)
    changes = {}
    for key in ("adg_kg_head_day", "feed_gain_ratio", "total_feed_kg", "total_gain_kg"):
        before, after = previous[key], current[key]
        changes[key] = {"difference": after - before if before is not None and after is not None else None,
                        "change_pct": (after - before) / before * 100 if before not in (None, 0) and after is not None else None}
    before, after = previous["feed_kg_per_head_day"]["mean"], current["feed_kg_per_head_day"]["mean"]
    changes["feed_kg_per_head_day"] = {"difference": after - before if before is not None and after is not None else None,
                                      "change_pct": (after - before) / before * 100 if before not in (None, 0) and after is not None else None}
    return {"previous": previous, "current": current, "changes": changes,
            "note": "差值为当前减前期；百分比以前期为基数。周期长度分别展示，总量比较须注意天数差异。"}


def estimate_market_days(batch_id, start, end, target_weight_kg, fixed_group=None, path=None):
    """Ceil the entire weight-gap / recent-ADG quotient; target is always caller-supplied."""
    if isinstance(target_weight_kg, bool) or not isinstance(target_weight_kg, (int, float)) or not math.isfinite(target_weight_kg) or target_weight_kg <= 0:
        raise ValueError("目标体重须为正数，单位kg")
    growth = analyze_growth(batch_id, start, end, fixed_group=fixed_group, path=path)
    current, adg = growth["final_weight_kg"], growth["adg_kg_head_day"]
    days, reason = None, None
    if current is None:
        reason = "缺少期末体重"
    elif current >= target_weight_kg:
        days = 0
    elif adg is None or adg <= 0:
        reason = "近期日增重缺失或不为正，不能估算"
    elif not growth["fixed_group"]:
        reason = "缺少固定群体连续性或头数发生变化，近期日增重不宜用于外推"
    else:
        days = math.ceil((Decimal(str(target_weight_kg)) - Decimal(str(current))) / Decimal(str(adg)))
    return {"batch_id": batch_id, "as_of_date": end, "current_weight_kg": current,
            "target_weight_kg": target_weight_kg, "recent_adg_kg_head_day": adg, "estimated_days": days,
            "reason": reason, "assumption": "假设近期平均日增重保持不变，线性估算，不保证实际出栏日期。",
            "growth_basis": growth}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # CLI dispatch only; no Function Calling registry or dynamic tool loading.
    commands = {function.__name__: function for function in (find_objects, get_object_details, analyze_nutrition,
                analyze_temporary_nutrition, analyze_environment, compare_reproduction, analyze_growth,
                compare_growth_periods, estimate_market_days)}
    parser.add_argument("command", choices=[*commands, "demo"])
    parser.add_argument("parameters", help='JSON参数，例如 {"target_weight_kg":110}')
    parser.add_argument("--db", help="可选SQLite路径")
    args = parser.parse_args()
    try:
        params = json.loads(args.parameters)
        if not isinstance(params, dict):
            raise ValueError("参数须为JSON对象")
        if args.command == "demo":
            if set(params) != {"target_weight_kg"}:
                raise ValueError("demo须提供target_weight_kg")
            result = {
                "note": "原测试包模拟场景，业务截止日2026-08-15；所有结果从所选数据库实时计算。",
                "nutrition": analyze_nutrition("PG-001", "2026-08-09", "2026-08-15", path=args.db),
                "environment": analyze_environment("2026-08-09", "2026-08-15", batch_id="PG-001", conditions="高温天气管理", path=args.db),
                "reproduction": compare_reproduction(["S001", "S002", "S003"], 2, 4, path=args.db),
                "production": compare_growth_periods("PG-001", "2026-08-01", "2026-08-08", "2026-08-15", path=args.db),
                "market": estimate_market_days("PG-001", "2026-08-08", "2026-08-15", params["target_weight_kg"], path=args.db)}
        else:
            result = commands[args.command](**(params | {"path": args.db}))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, LookupError, TypeError) as exc:
        parser.exit(1, f"参数或数据错误：{exc}\n")


if __name__ == "__main__":
    main()
