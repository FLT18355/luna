"""SKILL.md 的 frontmatter 解析与校验。

只实现 Agent Skills 规范用到的 YAML 子集，避免引入额外依赖。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from luna.errors import LunaError
from luna.skills.locations import find_skill_file

SKILL_FILE = "SKILL.md"
NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 1024


class SkillFormatError(LunaError):
    """SKILL.md 格式无效。"""


@dataclass
class SkillMeta:
    """SKILL.md frontmatter 中我们关心的字段。"""

    name: str
    description: str
    version: str = ""
    license: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    warning: str = ""

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "name": self.name,
            "description": self.description,
        }
        if self.version:
            data["version"] = self.version
        if self.license:
            data["license"] = self.license
        if self.extra:
            data["extra"] = dict(self.extra)
        if self.warning:
            data["warning"] = self.warning
        return data


def _split_frontmatter(text: str) -> tuple[list[str], str]:
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillFormatError("缺少开头的 --- frontmatter")
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            return lines[1:index], "\n".join(lines[index + 1 :])
    raise SkillFormatError("缺少结束的 --- frontmatter")


def _parse_double_quoted(text: str) -> tuple[str | None, int]:
    out: list[str] = []
    index = 1
    escapes = {
        "n": "\n",
        "t": "\t",
        "r": "\r",
        '"': '"',
        "\\": "\\",
        "/": "/",
        "b": "\b",
        "f": "\f",
        "0": "\0",
        " ": " ",
    }
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            nxt = text[index + 1]
            out.append(escapes.get(nxt, nxt))
            index += 2
            continue
        if char == '"':
            return "".join(out), index + 1
        out.append(char)
        index += 1
    return None, len(text)


def _parse_single_quoted(text: str) -> tuple[str | None, int]:
    out: list[str] = []
    index = 1
    while index < len(text):
        char = text[index]
        if char == "'":
            if index + 1 < len(text) and text[index + 1] == "'":
                out.append("'")
                index += 2
                continue
            return "".join(out), index + 1
        out.append(char)
        index += 1
    return None, len(text)


def _strip_inline_comment(value: str) -> str:
    """去掉未加引号标量末尾的 YAML 行内注释（“ #” 之后的内容）。"""
    index = value.find(" #")
    if index == -1:
        return value
    return value[:index].rstrip()


def _parse_scalar(raw: str) -> str:
    value = raw.strip()
    if not value:
        return ""
    if value.startswith('"'):
        parsed, _ = _parse_double_quoted(value)
        if parsed is not None:
            return parsed
        return value[1:].rstrip('"')
    if value.startswith("'"):
        parsed, _ = _parse_single_quoted(value)
        if parsed is not None:
            return parsed
        return value[1:].rstrip("'")
    return _strip_inline_comment(value)


def _parse_block_scalar(lines: list[str], start: int, indicator: str) -> tuple[str, int]:
    style = indicator[0]
    chomp = indicator[-1] if len(indicator) > 1 and indicator[-1] in "-+" else ""
    content: list[str] = []
    index = start
    block_indent: int | None = None
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            content.append("")
            index += 1
            continue
        indent = len(line) - len(line.lstrip(" "))
        if block_indent is None:
            block_indent = indent
            if indent == 0:
                break
        if indent < block_indent:
            break
        content.append(line[block_indent:])
        index += 1

    if style == "|":
        text = "\n".join(content)
    else:
        parts: list[str] = []
        for line in content:
            if not line:
                parts.append("\n")
            elif parts and parts[-1] != "\n":
                parts.append(" " + line)
            else:
                parts.append(line)
        text = "".join(parts)

    if chomp == "-":
        text = text.rstrip("\n")
    elif chomp == "+":
        text = text.rstrip("\n") + "\n"
    else:
        text = text.rstrip("\n")
    return text, index


def _consume_nested(lines: list[str], start: int) -> tuple[list[str], int]:
    block: list[str] = []
    index = start
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            block.append("")
            index += 1
            continue
        if not line[0].isspace():
            break
        block.append(line)
        index += 1
    while block and not block[-1].strip():
        block.pop()
    return block, index


def _nested_value(block: list[str]) -> object:
    stripped = [line.strip() for line in block if line.strip()]
    if not stripped:
        return ""
    if all(item == "-" or item.startswith("- ") for item in stripped):
        return [item[1:].strip() for item in stripped]
    mapping: dict[str, str] = {}
    for line in stripped:
        if ":" not in line or line.startswith("-"):
            return "\n".join(stripped)
        key, value = line.split(":", 1)
        mapping[key.strip()] = _parse_scalar(value)
    return mapping


def parse_frontmatter_fields(frontmatter_lines: list[str]) -> dict[str, object]:
    """解析 frontmatter 行为键值字典，支持标量、块标量和简单列表/映射。"""
    data: dict[str, object] = {}
    index = 0
    while index < len(frontmatter_lines):
        line = frontmatter_lines[index]
        if not line.strip() or line.lstrip().startswith("#"):
            index += 1
            continue
        if line[0].isspace():
            index += 1
            continue
        match = re.match(r"^([A-Za-z0-9_.-]+)\s*:(.*)$", line)
        if not match:
            raise SkillFormatError(f"无法解析 frontmatter 行：{line.strip()}")
        key, raw_value = match.group(1), match.group(2).strip()
        index += 1
        if raw_value and raw_value[0] in "|>":
            value, index = _parse_block_scalar(frontmatter_lines, index, raw_value)
            data[key] = value
            continue
        if not raw_value:
            block, index = _consume_nested(frontmatter_lines, index)
            data[key] = _nested_value(block)
            continue
        value = _parse_scalar(raw_value)
        continuation: list[str] = []
        while (
            index < len(frontmatter_lines)
            and frontmatter_lines[index].strip()
            and frontmatter_lines[index][0].isspace()
        ):
            continuation.append(frontmatter_lines[index].strip())
            index += 1
        if continuation:
            value = f"{value} {' '.join(continuation)}".strip()
        data[key] = value
    return data


def parse_skill_text(text: str, *, dir_name: str | None = None) -> SkillMeta:
    """从 SKILL.md 文本解析并校验元数据。"""
    frontmatter_lines, _ = _split_frontmatter(text)
    fields = parse_frontmatter_fields(frontmatter_lines)
    return _build_meta(fields, dir_name=dir_name)


def _build_meta(fields: dict[str, object], *, dir_name: str | None = None) -> SkillMeta:
    raw_name = fields.get("name")
    name = raw_name.strip() if isinstance(raw_name, str) else ""
    warning = ""
    if not name and dir_name:
        name = dir_name
        warning = f"SKILL.md 缺少 name，已回退使用目录名 {dir_name}"
    if not name:
        raise SkillFormatError("缺少 name")
    if len(name) > MAX_NAME_LENGTH:
        raise SkillFormatError(f"name 超过 {MAX_NAME_LENGTH} 个字符")
    if not NAME_PATTERN.match(name):
        raise SkillFormatError(
            f"name {name!r} 不符合规范（只能使用小写字母、数字和连字符，且不能以连字符开头或结尾）"
        )

    raw_description = fields.get("description")
    description = raw_description.strip() if isinstance(raw_description, str) else ""
    if not description:
        raise SkillFormatError("缺少 description")
    if len(description) > MAX_DESCRIPTION_LENGTH:
        raise SkillFormatError(f"description 超过 {MAX_DESCRIPTION_LENGTH} 个字符")

    def text_field(key: str) -> str:
        value = fields.get(key)
        return value.strip() if isinstance(value, str) else ""

    extra: dict[str, str] = {}
    for key, value in fields.items():
        if key in {"name", "description", "version", "license"}:
            continue
        if isinstance(value, str) and value.strip():
            extra[key] = value.strip()

    return SkillMeta(
        name=name,
        description=description,
        version=text_field("version"),
        license=text_field("license"),
        extra=extra,
        warning=warning,
    )


def read_skill_meta(directory: Path) -> SkillMeta:
    """读取目录下 SKILL.md 的元数据并校验；失败抛出 SkillFormatError。"""
    skill_file = find_skill_file(directory)
    if skill_file is None:
        raise SkillFormatError("缺少 SKILL.md")
    try:
        text = skill_file.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise SkillFormatError(f"SKILL.md 不是有效的 UTF-8：{exc}") from exc
    except OSError as exc:
        raise SkillFormatError(f"无法读取 SKILL.md：{exc}") from exc
    return parse_skill_text(text, dir_name=directory.name)
