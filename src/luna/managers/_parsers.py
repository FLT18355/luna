"""各个包管理器文本输出的解析函数。"""

from __future__ import annotations

import json
import re

from luna.models import InstalledPackage, OutdatedPackage, SearchResult


def parse_pacman_search(output: str) -> list[SearchResult]:
    """解析 ``pacman -Ss`` / ``paru -Ss`` 的输出。"""
    results: list[SearchResult] = []
    current: SearchResult | None = None

    for raw in output.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line[0].isspace():
            if current is not None:
                part = line.strip()
                current.description = f"{current.description} {part}".strip()
            continue

        match = re.match(r"^(\S+?)/(\S+)\s+(\S+)(.*)$", line)
        if match is None:
            current = None
            continue
        repo, name, version, _rest = match.groups()
        current = SearchResult(name=name, version=version, description="", source=repo)
        results.append(current)

    return results


def parse_apt_search(output: str) -> list[SearchResult]:
    """解析 ``apt-cache search`` 的输出。"""
    results: list[SearchResult] = []
    current: SearchResult | None = None

    for raw in output.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line[0].isspace():
            if current is not None:
                current.description = f"{current.description} {line.strip()}".strip()
            continue

        # apt 可能输出 "Sorting..." / "Full Text Search..." 等提示行
        if line.startswith(("Sorting", "Full Text Search", "WARNING")):
            current = None
            continue

        if " - " in line:
            name, description = line.split(" - ", 1)
        else:
            name, description = line, ""
        current = SearchResult(name=name.strip(), description=description.strip(), source="apt")
        results.append(current)

    return results


def parse_dnf_search(output: str) -> list[SearchResult]:
    """解析 ``dnf search`` 的输出。"""
    results: list[SearchResult] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith("=") or line.startswith("Last metadata"):
            continue
        if " : " not in line:
            continue
        name_part, description = line.split(" : ", 1)
        name = re.sub(r"\.(x86_64|aarch64|noarch|i686|armv7hl|ppc64le|s390x|riscv64)$", "", name_part.strip())
        if not name:
            continue
        results.append(SearchResult(name=name, description=description.strip(), source="dnf"))
    return results


def parse_cargo_search(output: str) -> list[SearchResult]:
    """解析 ``cargo search`` 的输出。"""
    results: list[SearchResult] = []
    pattern = re.compile(r'^(\S+)\s*=\s*"([^"]+)"(?:\s*#\s*(.*))?$')
    for raw in output.splitlines():
        match = pattern.match(raw.strip())
        if match is None:
            continue
        name, version, description = match.groups()
        results.append(
            SearchResult(
                name=name,
                version=version,
                description=(description or "").strip(),
                source="crates.io",
            )
        )
    return results


def parse_dpkg_query(output: str) -> list[InstalledPackage]:
    """解析 ``dpkg-query`` 的 name\\tversion\\tsummary 输出。"""
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        if not raw.strip():
            continue
        parts = raw.split("\t")
        name = parts[0].strip()
        if not name:
            continue
        version = parts[1].strip() if len(parts) > 1 else ""
        summary = parts[2].strip() if len(parts) > 2 else ""
        packages.append(InstalledPackage(name=name, version=version, extra=summary))
    return packages


def parse_cargo_install_list(output: str) -> list[InstalledPackage]:
    """解析 ``cargo install --list`` 的输出。"""
    packages: list[InstalledPackage] = []
    pattern = re.compile(r"^(\S+)\s+v(\S+)(?:\s+\(.*\))?:$")
    for raw in output.splitlines():
        if raw.startswith((" ", "\t")):
            continue
        match = pattern.match(raw.strip())
        if match is None:
            continue
        name, version = match.groups()
        packages.append(InstalledPackage(name=name, version=version))
    return packages


def parse_bun_ls(output: str) -> list[InstalledPackage]:
    """解析 ``bun pm ls [-g]`` 的树形输出。"""
    packages: list[InstalledPackage] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        marker = None
        for candidate in ("├──", "└──"):
            if candidate in line:
                marker = candidate
                break
        if marker is None:
            continue
        entry = line.split(marker, 1)[1].strip()
        if not entry or entry.startswith("("):
            continue
        if "@" not in entry:
            continue
        name, version = entry.rsplit("@", 1)
        if not name:
            continue
        packages.append(InstalledPackage(name=name, version=version))
    return packages


def parse_yarn_global_list(output: str) -> list[InstalledPackage]:
    """解析 ``yarn global list`` 的输出。"""
    packages: list[InstalledPackage] = []
    pattern = re.compile(r'^info "([^"]+)"')
    for raw in output.splitlines():
        match = pattern.match(raw.strip())
        if match is None:
            continue
        entry = match.group(1)
        if "@" not in entry:
            continue
        name, version = entry.rsplit("@", 1)
        if not name:
            continue
        packages.append(InstalledPackage(name=name, version=version))
    return packages


def parse_pacman_outdated(output: str) -> list[OutdatedPackage]:
    """解析 ``pacman -Qu`` 的 name old -> new 输出。"""
    packages: list[OutdatedPackage] = []
    pattern = re.compile(r"^(\S+)\s+(\S+)\s+->\s+(\S+)$")
    for raw in output.splitlines():
        match = pattern.match(raw.strip())
        if match is None:
            continue
        name, current, latest = match.groups()
        packages.append(OutdatedPackage(name=name, current=current, latest=latest))
    return packages


def parse_apt_outdated(output: str) -> list[OutdatedPackage]:
    """解析 ``apt list --upgradable`` 的输出。"""
    packages: list[OutdatedPackage] = []
    pattern = re.compile(r"^(\S+?)/\S+\s+(\S+)(?:\s+\S+)?\s+\[upgradable from:\s*([^\]]+)\]")
    for raw in output.splitlines():
        match = pattern.match(raw.strip())
        if match is None:
            continue
        name, latest, current = match.groups()
        packages.append(OutdatedPackage(name=name, current=current.strip(), latest=latest))
    return packages


def parse_brew_outdated_json(output: str) -> list[OutdatedPackage]:
    """解析 ``brew outdated --json=v2`` 的输出。"""
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    packages: list[OutdatedPackage] = []
    for section, kind in (("formulae", "formula"), ("casks", "cask")):
        items = data.get(section)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name") if kind == "formula" else item.get("token")
            if not isinstance(name, str) or not name:
                continue
            installed = item.get("installed_versions")
            if isinstance(installed, list):
                current = ", ".join(str(version) for version in installed)
            elif installed is not None:
                current = str(installed)
            else:
                current = ""
            latest = str(item.get("current_version", "") or "")
            packages.append(OutdatedPackage(name=name, current=current, latest=latest, extra=kind))
    return packages


def parse_npm_outdated_json(output: str) -> list[OutdatedPackage]:
    """解析 ``npm outdated -g --json`` 的输出。"""
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    packages: list[OutdatedPackage] = []
    for name in sorted(data):
        info = data[name]
        if not isinstance(info, dict):
            continue
        current = str(info.get("current", "") or "")
        wanted = str(info.get("wanted", "") or "")
        latest = str(info.get("latest", "") or "")
        extra = f"wanted {wanted}" if wanted and wanted != latest else ""
        packages.append(OutdatedPackage(name=name, current=current, latest=latest, extra=extra))
    return packages


def parse_bun_outdated(output: str) -> list[OutdatedPackage]:
    """解析 ``bun outdated -g`` 的表格输出。"""
    packages: list[OutdatedPackage] = []
    ansi_pattern = re.compile(r"\x1b\[[0-9;]*m")
    for raw in output.splitlines():
        line = ansi_pattern.sub("", raw).strip()
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 4:
            continue
        name, current, update, latest = cells[:4]
        if not name or name.lower() == "package":
            continue
        if all(not cell or set(cell) <= {"-", " "} for cell in cells):
            continue
        extra = f"update {update}" if update and update != latest else ""
        packages.append(
            OutdatedPackage(name=name, current=current, latest=latest or update, extra=extra)
        )
    return packages


def parse_mise_outdated_json(output: str) -> list[OutdatedPackage]:
    """解析 ``mise outdated --json`` 的输出。"""
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    packages: list[OutdatedPackage] = []
    for key in sorted(data):
        info = data[key]
        if not isinstance(info, dict):
            continue
        name = str(info.get("name") or key)
        requested = str(info.get("requested") or "")
        current = info.get("current")
        current_text = str(current) if current is not None else requested
        latest = str(info.get("latest") or "")
        extra = f"requested {requested}" if requested and requested != current_text else ""
        packages.append(OutdatedPackage(name=name, current=current_text, latest=latest, extra=extra))
    return packages


def parse_mise_search(output: str) -> list[SearchResult]:
    """解析 ``mise search`` 的 name  description 输出。"""
    results: list[SearchResult] = []
    for raw in output.splitlines():
        if not raw.strip():
            continue
        # 终端宽度较窄时 mise 会把描述续行缩进显示，拼回上一条结果
        if raw[0].isspace():
            if results:
                results[-1].description = f"{results[-1].description} {raw.strip()}".strip()
            continue
        line = raw.rstrip()
        if line.startswith(("mise ", "ERROR", "Warning", "WARN")):
            continue
        match = re.match(r"^(\S+)\s{2,}(.*)$", line)
        if match is None:
            parts = line.split(maxsplit=1)
            if not parts:
                continue
            name, description = parts[0], parts[1] if len(parts) > 1 else ""
        else:
            name, description = match.groups()
        results.append(SearchResult(name=name, description=description.strip(), source="mise"))
    return results


def parse_uv_tool_list(output: str) -> list[InstalledPackage]:
    """解析 ``uv tool list`` 的输出。"""
    packages: list[InstalledPackage] = []
    executables: list[str] = []
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("warning:", "error:")):
            continue
        if line.startswith("- "):
            if packages:
                executables.append(line[2:].strip())
                packages[-1].extra = ", ".join(executables)
            continue
        match = re.match(r"^(\S+)\s+v(\S+)", line)
        if match is None:
            continue
        name, version = match.groups()
        packages.append(InstalledPackage(name=name, version=version))
        executables = []
    return packages


def parse_uv_outdated(output: str) -> list[OutdatedPackage]:
    """解析 ``uv tool list --outdated`` 的输出。"""
    packages: list[OutdatedPackage] = []
    latest_pattern = re.compile(r"\[latest:\s*([^\]]+)\]")
    required_pattern = re.compile(r"\[required:\s*([^\]]+)\]")
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("- ", "warning:", "error:")):
            continue
        match = re.match(r"^(\S+)\s+v(\S+)(.*)$", line)
        if match is None:
            continue
        name, current, rest = match.groups()
        latest_match = latest_pattern.search(rest)
        if latest_match is None:
            continue
        required_match = required_pattern.search(rest)
        extra = f"required {required_match.group(1).strip()}" if required_match else ""
        packages.append(
            OutdatedPackage(name=name, current=current, latest=latest_match.group(1).strip(), extra=extra)
        )
    return packages


def parse_mise_ls_json(output: str) -> list[InstalledPackage]:
    """解析 ``mise ls --json`` 的输出。"""
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return []
    if not isinstance(data, dict):
        return []

    packages: list[InstalledPackage] = []
    for tool in sorted(data):
        entries = data[tool]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            version = str(entry.get("version", "") or "")
            if not version:
                continue
            requested = str(entry.get("requested_version", "") or "")
            notes: list[str] = []
            if entry.get("active"):
                notes.append("active")
            if requested and requested != version:
                notes.append(f"requested {requested}")
            packages.append(InstalledPackage(name=tool, version=version, extra=" · ".join(notes)))
    return packages
