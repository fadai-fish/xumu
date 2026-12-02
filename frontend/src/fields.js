export const domains = [
  { value: "nutrition", label: "营养" },
  { value: "environment", label: "环控" },
  { value: "breeding", label: "育种" },
  { value: "production", label: "生产" },
];
export const stages = [
  ["nursery", "保育"],
  ["growing", "生长"],
  ["fattening", "育肥"],
  ["gestating", "妊娠"],
  ["lactating", "哺乳"],
  ["breeding", "种猪"],
].map(([value, label]) => ({ value, label }));
export const metrics = [
  ["crude_protein_pct", "粗蛋白含量"],
  ["total_lysine_pct", "总赖氨酸含量"],
  ["digestible_energy_mj_kg", "消化能"],
  ["temperature_c", "温度"],
  ["humidity_pct", "相对湿度"],
  ["ammonia_ppm", "氨气浓度"],
  ["co2_ppm", "二氧化碳浓度"],
].map(([value, label]) => ({ value, label }));
const f = (key, label, type = "text", extra = {}) => ({
  key,
  label,
  type,
  ...extra,
});
const num = (key, label, optional = false) =>
  f(key, label, "number", { optional });
const ref = (key, label, table) => f(key, label, "reference", { table });
const date = (key, label, optional = false) =>
  f(key, label, "date", { optional });
const stage = (key, label, optional = false) =>
  f(key, label, "select", { options: stages, custom: true, optional });
export const farmTables = {
  pig_houses: {
    label: "猪舍档案",
    pk: "house_id",
    fields: [
      f("house_id", "猪舍编号"),
      f("name", "猪舍名称"),
      stage("house_type", "猪舍类型"),
      num("capacity", "容量（头）"),
      num("current_count", "当前存栏（头）"),
      num("area_m2", "面积（m²）", true),
      f("ventilation", "通风方式", "text", { optional: true }),
    ],
  },
  pig_batches: {
    label: "猪群档案",
    pk: "batch_id",
    fields: [
      f("batch_id", "猪群编号"),
      f("name", "猪群名称"),
      f("breed", "品种"),
      stage("growth_stage", "生长阶段"),
      num("count", "存栏（头）"),
      num("age_days", "日龄（天）"),
      num("avg_weight_kg", "平均体重（kg）"),
      ref("house_id", "所属猪舍", "pig_houses"),
      date("entry_date", "入群日期"),
      date("as_of_date", "档案日期"),
    ],
  },
  breeding_pigs: {
    label: "种猪档案",
    pk: "pig_id",
    fields: [
      f("pig_id", "种猪编号"),
      f("breed", "品种"),
      f("sex", "性别", "select", {
        options: [
          { value: "female", label: "母猪" },
          { value: "male", label: "公猪" },
        ],
      }),
      date("birth_date", "出生日期"),
      num("parity", "当前胎次"),
      ref("house_id", "所属猪舍", "pig_houses"),
      f("status", "状态", "select", {
        custom: true,
        options: [
          { value: "active", label: "在群" },
          { value: "inactive", label: "离群" },
        ],
      }),
    ],
  },
  feeding_records: {
    label: "饲喂记录",
    pk: "record_id",
    parent: "pig_batches",
    object: "batch_id",
    time: "date",
    trend: [
      "feed_kg_per_head_day",
      "total_feed_kg",
      "crude_protein_pct",
      "total_lysine_pct",
      "digestible_energy_mj_kg",
    ],
    fields: [
      f("record_id", "记录编号"),
      ref("batch_id", "猪群", "pig_batches"),
      date("date", "记录日期"),
      num("count", "数量（头）"),
      num("feed_kg_per_head_day", "日采食量（kg/头）"),
      num("total_feed_kg", "总耗料（kg）"),
      num("crude_protein_pct", "粗蛋白（%）", true),
      num("total_lysine_pct", "总赖氨酸（%）", true),
      num("digestible_energy_mj_kg", "消化能（MJ/kg）", true),
    ],
  },
  growth_records: {
    label: "生长记录",
    pk: "record_id",
    parent: "pig_batches",
    object: "batch_id",
    time: "date",
    trend: ["avg_weight_kg", "count"],
    fields: [
      f("record_id", "记录编号"),
      ref("batch_id", "猪群", "pig_batches"),
      date("date", "称重日期"),
      num("avg_weight_kg", "平均体重（kg）"),
      num("count", "数量（头）"),
    ],
  },
  environment_records: {
    label: "环境记录",
    pk: "record_id",
    parent: "pig_houses",
    object: "house_id",
    time: "observed_at",
    trend: ["temperature_c", "humidity_pct", "ammonia_ppm", "co2_ppm"],
    fields: [
      f("record_id", "记录编号"),
      ref("house_id", "猪舍", "pig_houses"),
      f("observed_at", "采样时间", "datetime"),
      num("temperature_c", "温度（℃）"),
      num("humidity_pct", "湿度（%）", true),
      num("ammonia_ppm", "氨气（ppm）", true),
      num("co2_ppm", "二氧化碳（ppm）", true),
    ],
  },
  reproduction_records: {
    label: "繁殖记录",
    pk: "record_id",
    parent: "breeding_pigs",
    object: "pig_id",
    time: "farrow_date",
    trend: ["total_born", "born_alive", "weaned"],
    fields: [
      f("record_id", "记录编号"),
      ref("pig_id", "种猪", "breeding_pigs"),
      num("parity", "胎次"),
      date("farrow_date", "分娩日期"),
      date("wean_date", "断奶日期", true),
      num("total_born", "总产仔（头）"),
      num("born_alive", "产活仔（头）"),
      num("weaned", "断奶数（头）", true),
      num("foster_net", "净寄养数（头）", true),
    ],
  },
};
farmTables.batch_history_periods = {
  label: "猪群历史管理",
  columnWidths: { record_id: 105, batch_id: 150, house_id: 150, growth_stage: 105, start_date: 110, end_date: 110, cohort_id: 160 },
  pk: "record_id",
  parent: "pig_batches",
  object: "batch_id",
  time: "start_date",
  fields: [
    f("record_id", "记录编号"),
    ref("batch_id", "猪群", "pig_batches"),
    ref("house_id", "历史猪舍", "pig_houses"),
    stage("growth_stage", "历史生长阶段"),
    date("start_date", "开始日期"),
    date("end_date", "结束日期"),
    f("cohort_id", "已确认群体标识（未知留空）", "text", { optional: true }),
  ],
};
export const standardFields = [
  f("standard_id", "标准编号"),
  f("domain", "领域", "select", { options: domains }),
  f("metric", "指标", "select", { options: metrics, custom: true }),
  f("unit", "单位"),
  num("lower", "参考下值", true),
  num("upper", "参考上值", true),
  stage("stage", "适用阶段", true),
  num("weight_min_kg", "体重下界（kg）", true),
  num("weight_max_kg", "体重上界（kg）", true),
  f("weight_min_inclusive", "包含体重下界", "boolean", { default: true }),
  f("weight_max_inclusive", "包含体重上界", "boolean", { default: true }),
  f("conditions", "适用条件", "textarea", { optional: true }),
  f("source_id", "资料编号", "text", { optional: true }),
  f("source_url", "来源网址", "text", { optional: true }),
  f("locator", "来源定位", "text", { optional: true }),
  f("reference_type", "参考性质", "select", {
    custom: true,
    default: "guidance",
    options: [{ value: "guidance", label: "指南参考" }],
  }),
  f("status", "启用状态", "select", {
    default: "active",
    options: [
      { value: "active", label: "启用" },
      { value: "inactive", label: "停用" },
    ],
  }),
];
export const documentFields = [
  f("title", "文档标题"),
  f("domains", "领域分类", "select", { options: domains, multiple: true }),
  f("source_id", "资料编号", "text", { optional: true }),
  f("source_url", "来源网址", "text", { optional: true }),
  f("source_note", "资料性质", "textarea", { optional: true }),
];
export function initialValues(fields, row = {}) {
  return Object.fromEntries(
    fields.map((f) => [
      f.key,
      f.type === "boolean"
        ? Boolean(row[f.key] ?? f.default ?? false)
        : (row[f.key] ??
          f.default ??
          (f.multiple ? [] : f.type === "number" ? undefined : "")),
    ]),
  );
}
export function payload(fields, values) {
  return Object.fromEntries(
    fields.map((f) => [
      f.key,
      values[f.key] === "" || values[f.key] === undefined
        ? f.optional
          ? null
          : (values[f.key] ?? null)
        : values[f.key],
    ]),
  );
}
export function displayValue(field, value, references = {}) {
  if (value === null || value === undefined || value === "") return "—";
  if (field.type === "boolean") return value ? "是" : "否";
  if (field.options)
    return (Array.isArray(value) ? value : [value])
      .map((v) => field.options.find((o) => o.value === v)?.label || v)
      .join("、");
  if (field.table) {
    const row = references[field.table]?.find(
      (r) => r[farmTables[field.table].pk] === value,
    );
    return row?.name ? `${value} · ${row.name}` : value;
  }
  return value;
}
export function weightRange(row) {
  if (row.weight_min_kg == null && row.weight_max_kg == null)
    return "未限定体重";
  return `${row.weight_min_kg != null && row.weight_min_inclusive ? "[" : "("}${row.weight_min_kg ?? "−∞"}, ${row.weight_max_kg ?? "+∞"}${row.weight_max_kg != null && row.weight_max_inclusive ? "]" : ")"} kg`;
}
export function referenceValue(row) {
  return row.lower === row.upper
    ? `${row.lower} ${row.unit}（参考目标）`
    : `${row.lower ?? "未设下值"} ～ ${row.upper ?? "未设上值"} ${row.unit}（参考范围）`;
}
