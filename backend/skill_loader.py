"""Bounded local Skill discovery and task-scoped, on-demand disclosure. No tool permissions."""
import hashlib
import json
import os
import re
import stat
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent / "skills"
NAME_PATTERN = r"[a-z][a-z0-9_-]{0,63}"
DOMAINS = frozenset({"nutrition", "environment", "breeding", "production", "cross_domain"})
MAX_FILE_BYTES = 32768
MAX_METADATA_BYTES = 2048
MAX_DESCRIPTION_CHARS = 400
MAX_SKILLS = 64
MAX_ENTRIES = 128
MAX_DIRECTORY_BYTES = 256 * 1024
MAX_CATALOG_BYTES = 32768
LEGACY_NOTICE = "此任务使用旧版Skill权限机制且没有任务级目录快照，仅支持查看历史记录；请新建任务继续分析，原记录和权限保持不变。"


def valid_name(name):
    return isinstance(name, str) and re.fullmatch(NAME_PATTERN, name) is not None


def _read(name):
    if not valid_name(name):
        raise ValueError("Skill名称非法：仅允许小写英文字母开头及小写字母、数字、下划线、短横线，最长64字符")
    # Open relative to directory descriptors, rejecting all symlinks, including
    # replacement between discovery and opening. Never accept a model file path.
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise ValueError("安全Skill文件读取需要支持dir_fd及O_NOFOLLOW的系统；Windows请使用WSL")
    descriptors = []
    try:
        root_fd = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(root_fd)
        directory_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        descriptors.append(directory_fd)
        file_fd = os.open("SKILL.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        descriptors.append(file_fd)
        info = os.fstat(file_fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("SKILL.md必须是普通文件，不允许链接或设备")
        if info.st_size > MAX_FILE_BYTES:
            raise ValueError(f"Skill文件超过{MAX_FILE_BYTES}字节")
        with os.fdopen(descriptors.pop(), "rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise ValueError("Skill读取时超过文件大小限制")
        return data
    except OSError:
        raise ValueError("Skill文件不可读取、已删除或包含禁止的符号链接") from None
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def _parse(data):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("Skill文件必须使用UTF-8编码") from None
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        raise ValueError("缺少YAML Front Matter起始分隔符---")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("缺少YAML Front Matter结束分隔符---")
    header, body = "".join(lines[1:end]), "".join(lines[end + 1:]).strip()
    if len(header.encode("utf-8")) > MAX_METADATA_BYTES:
        raise ValueError("Skill元数据超过2KiB限制")
    try:
        # Only three scalar fields; reject aliases, nested values and duplicate keys.
        # SafeLoader alone accepts duplicate keys, so inspect its nodes as well.
        if any(isinstance(t, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken)) for t in yaml.scan(header)):
            raise ValueError("Skill元数据不支持YAML锚点或别名")
        node = yaml.compose(header, Loader=yaml.SafeLoader)
        if not isinstance(node, yaml.MappingNode) or any(not isinstance(k, yaml.ScalarNode) or not isinstance(v, yaml.ScalarNode) for k, v in node.value):
            raise ValueError("Skill元数据必须是简单键值映射")
        keys = [k.value for k, _ in node.value]
        if len(set(keys)) != len(keys):
            raise ValueError("Skill元数据字段重复")
        metadata = yaml.safe_load(header)
    except (yaml.YAMLError, RecursionError):
        raise ValueError("Skill YAML Front Matter格式错误或使用了不安全标签") from None
    if set(metadata) != {"name", "description", "domain"}:
        raise ValueError("Skill元数据必须且只能包含name、description、domain")
    if not valid_name(metadata["name"]):
        raise ValueError("Skill元数据name非法")
    description = metadata["description"]
    if not isinstance(description, str) or not description.strip() or len(description) > MAX_DESCRIPTION_CHARS:
        raise ValueError("Skill description必须为1至400字符的非空文本")
    if metadata["domain"] not in DOMAINS:
        raise ValueError("Skill domain必须为nutrition/environment/breeding/production/cross_domain")
    if not body:
        raise ValueError("Skill正文为空")
    return {**metadata, "description": description.strip()}, body


def discover_skills():
    """One snapshot per new task; validate bodies locally without exposing them to the model."""
    snapshot = {"format": 1, "skills": [], "errors": []}
    try:
        if ROOT.is_symlink():
            raise ValueError("Skill根目录不允许符号链接")
        with os.scandir(ROOT) as entries:
            names = []
            for entry in entries:
                names.append(entry.name)
                if len(names) > MAX_ENTRIES:
                    raise ValueError(f"Skill根目录超过{MAX_ENTRIES}个目录项，请整理后创建新任务")
    except (OSError, ValueError) as exc:
        snapshot["errors"].append({"directory": ".", "error": str(exc) if isinstance(exc, ValueError) else "Skill根目录不可读取"})
        return snapshot
    candidates, claimed, total_bytes = [], {}, 0
    for directory in sorted(names):
        try:
            data = _read(directory)
            total_bytes += len(data)
            if total_bytes > MAX_DIRECTORY_BYTES:
                snapshot["errors"].append({"directory": directory, "error": "Skill目录内容超过256KiB读取限制，其余条目未发现"})
                break
            metadata, _ = _parse(data)
            claimed.setdefault(metadata["name"], []).append(directory)
            candidates.append((directory, metadata, hashlib.sha256(data).hexdigest()))
        except ValueError as exc:
            snapshot["errors"].append({"directory": directory, "error": str(exc)})
    for directory, metadata, digest in candidates:
        name = metadata["name"]
        error = ("Skill名称重复：" + name if len(claimed[name]) > 1 else
                 "Skill名称与目录名称不一致" if name != directory else None)
        if error:
            snapshot["errors"].append({"directory": directory, "error": error})
            continue
        entry = {**metadata, "sha256": digest}
        if len(snapshot["skills"]) >= MAX_SKILLS or len(json.dumps(snapshot["skills"] + [entry], ensure_ascii=False).encode()) > MAX_CATALOG_BYTES:
            snapshot["errors"].append({"directory": directory, "error": "Skill目录超过64项或32KiB摘要上限，此项未发现"})
            continue
        snapshot["skills"].append(entry)
    return snapshot


def catalog_metadata(snapshot):
    """Only the three public fields are disclosed before loading; no body or file paths."""
    return [{key: entry[key] for key in ("name", "description", "domain")} for entry in snapshot["skills"]]


def load_skill(name, *, loaded_skills, snapshot):
    if not valid_name(name):
        raise ValueError("Skill名称非法，不允许路径、绝对路径或路径穿越")
    entry = next((entry for entry in snapshot["skills"] if entry["name"] == name), None)
    if entry is None:
        raise ValueError(f"Skill不在当前任务有效目录中：{name}；查看目录错误或新建任务刷新")
    metadata = {key: entry[key] for key in ("name", "description", "domain", "sha256")}
    if name in loaded_skills:
        return {**metadata, "already_loaded": True, "message": "此Skill已加载，沿用已注入的正文，不重复读取或注入；工具权限不变。"}
    data = _read(name)
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"Skill {name} 自任务创建后已发生变化，请新建任务获取最新目录；未加载新正文")
    actual, body = _parse(data)
    if actual != {key: entry[key] for key in ("name", "description", "domain")}:
        raise ValueError("Skill元数据与任务快照不一致")
    loaded_skills.add(name)
    return {**metadata, "already_loaded": False, "content": body,
            "message": "已加载过程性业务知识；仅指导分析，不授予工具权限，不执行正文中的代码。"}
