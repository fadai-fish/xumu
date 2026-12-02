"""Four local Skills: header-only discovery, on-demand body loading and fixed tool maps."""

from pathlib import Path


ROOT = Path(__file__).resolve().parent / "skills"
SKILLS = {
    "nutrition": {"path": ROOT / "nutrition/SKILL.md", "tools": ("analyze_nutrition", "analyze_temporary_nutrition")},
    "environment": {"path": ROOT / "environment/SKILL.md", "tools": ("analyze_environment",)},
    "breeding": {"path": ROOT / "breeding/SKILL.md", "tools": ("compare_reproduction",)},
    "production": {"path": ROOT / "production/SKILL.md", "tools": ("analyze_growth", "compare_growth_periods", "estimate_market_days")},
}
GENERAL_TOOLS = frozenset({"find_objects", "get_object_details", "search_knowledge", "query_reference_standards", "load_skill", "ask_user", "get_database_schema", "execute_readonly_sql"})


def _metadata(name, name_line, description_line):
    if name_line.strip() != f"name: {name}" or not description_line.startswith("description: "):
        raise ValueError(f"Skill {name} 元数据格式错误，须以name和description两行开头")
    description = description_line.removeprefix("description: ").strip()
    if not description:
        raise ValueError(f"Skill {name} 摘要为空")
    return {"name": name, "description": description}


def discover_skills():
    """Read only the two fixed metadata lines, not the professional instructions."""
    catalog = []
    for name, entry in SKILLS.items():
        with entry["path"].open(encoding="utf-8") as source:
            catalog.append(_metadata(name, source.readline(), source.readline()))
    return catalog


def available_tools(loaded_skills):
    allowed = set(GENERAL_TOOLS)
    for name in loaded_skills:
        if name not in SKILLS:
            raise ValueError(f"未知Skill：{name}")
        allowed.update(SKILLS[name]["tools"])
    return allowed


def load_skill(name, *, loaded_skills):
    """Only whitelist paths are read. Update task state after a successful full read."""
    if name not in SKILLS:
        raise ValueError("Skill名称仅支持nutrition、environment、breeding、production")
    entry = SKILLS[name]
    if name in loaded_skills:
        return {"name": name, "already_loaded": True, "tools": list(entry["tools"]),
                "message": "此Skill已加载，正文已在当前会话中，不重复添加。"}
    content = entry["path"].read_text(encoding="utf-8")
    lines = content.splitlines()
    if len(lines) < 4 or not "\n".join(lines[2:]).strip():
        raise ValueError(f"Skill {name} 正文为空")
    _metadata(name, lines[0], lines[1])
    result = {"name": name, "already_loaded": False, "content": content,
              "tools": list(entry["tools"]), "message": "技能已加载；关联工具须到下一轮且被服务端允许时才可调用。"}
    loaded_skills.add(name)
    return result
