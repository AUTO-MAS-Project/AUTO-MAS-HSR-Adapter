"""运行期快照清单。恢复目标只从当前托管配置重新计算。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from auto_mas_core.host.utils import io as host_io

Target = tuple[str, Path, Path, bool]
MANIFEST = "snapshot.json"


def path_identity(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _digest(path: Path) -> str:
    """把目录中的空目录、相对名和文件字节全部纳入校验。"""
    digest = hashlib.sha256()
    paths = [path]
    if path.is_dir():
        paths.extend(sorted(path.rglob("*")))
    for item in paths:
        if item.is_symlink() or item.is_junction():
            raise ValueError(f"运行期快照含链接：{item}")
        name = item.relative_to(path).as_posix().encode("utf-8")
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        if item.is_dir():
            digest.update(b"D")
        elif item.is_file():
            digest.update(b"F")
            with item.open("rb") as file:
                digest.update(hashlib.file_digest(file, "sha256").digest())
        else:
            raise ValueError(f"运行期快照不完整：{item}")
    return digest.hexdigest()


def store_native_file(directory: Path, content: bytes) -> Path:
    """先准备新文件，直到清单原子替换前均保留原快照。"""
    source = directory / "native.pending"
    host_io.atomic_write(source, content)
    final = directory / f"native-{_digest(source)}.yaml"
    source.replace(final)
    return final


def save_manifest(
    root: Path, roots: dict, targets: list[Target], *, cloud: bool = False
) -> None:
    """文件已备齐后原子发布清单。更新备份时先生成新文件，再切换引用。"""
    records = {
        label: {
            "source": path_identity(source),
            "backup": backup.relative_to(root).as_posix(),
            "existed": existed,
            "checksum": _digest(backup) if existed else None,
        }
        for label, source, backup, existed in targets
    }
    document = {
        "version": 2,
        "platform": "Cloud" if cloud else "Client",
        "roots": roots,
        "files": records,
    }
    host_io.atomic_write(root / MANIFEST, json.dumps(document).encode("utf-8"))


def load_manifest(root: Path) -> dict:
    """读取上轮记录的引擎根；第一版清单没有平台，按客户端处理。"""
    try:
        if root.is_symlink() or root.is_junction():
            raise ValueError("快照根目录是链接")
        manifest = root / MANIFEST
        if not manifest.is_file():
            raise ValueError("缺少完整快照清单")
        document = json.loads(manifest.read_bytes())
        if document["version"] == 1:
            document["platform"] = "Client"
        elif document["version"] != 2 or document["platform"] not in (
            "Cloud",
            "Client",
        ):
            raise ValueError("未知的快照版本或平台")
        roots = document["roots"]
        if not isinstance(roots, dict) or not {"M7A", "SRA"} & roots.keys():
            raise ValueError("快照未记录引擎根")
        if document["platform"] == "Cloud" and "SRA" in roots:
            raise ValueError("云平台快照不应包含 SRA")
        return document
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(
            f"无法验证上次 HSR 运行期备份，请检查 {root}：{exc}"
        ) from exc


def verified_targets(
    root: Path, document: dict, roots: dict, expected: dict[str, tuple[Path, str]]
) -> list[Target]:
    """整套验证成功才允许恢复第一项。恢复目标须与当前配置对应的绝对路径一致。"""
    try:
        if document["roots"] != roots:
            raise ValueError("安装路径与快照不符")
        files = document["files"]
        if set(files) != set(expected):
            raise ValueError("文件清单不完整")
        targets = []
        for label, (source, relative_backup) in expected.items():
            item = files[label]
            name = item["backup"]
            backup = root / name
            # 三月七原生模式成功刷新后，快照会改指同目录的另一份内容寻址文件。
            if name != relative_backup and not (
                relative_backup == "M7A/config.yaml"
                and name == f"M7A/native-{item['checksum']}.yaml"
                and isinstance(item["checksum"], str)
                and len(item["checksum"]) == 64
                and all(c in "0123456789abcdef" for c in item["checksum"])
            ):
                raise ValueError(f"{label} 备份位置不符")
            if not backup.resolve().is_relative_to(root.resolve()):
                raise ValueError(f"{label} 备份逃逸快照目录")
            existed = item["existed"]
            if type(existed) is not bool or path_identity(source) != item["source"]:
                raise ValueError(f"{label} 原始位置不符")
            if existed:
                if _digest(backup) != item["checksum"]:
                    raise ValueError(f"{label} 备份校验失败")
            elif backup.exists() or item["checksum"] is not None:
                raise ValueError(f"{label} 缺失文件记录冲突")
            targets.append((label, source, backup, existed))
        return targets
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(
            f"无法验证上次 HSR 运行期备份，请检查 {root}：{exc}"
        ) from exc
