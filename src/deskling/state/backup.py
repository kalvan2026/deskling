"""备份与迁移：把存档和配置一起装进一个带密码的文件，换电脑、重装系统时带走。

文件是自家的简单格式（``DSKLBAK1``）：密码用 PBKDF2-HMAC-SHA256 派生出两把钥匙，
内容用钥匙一做计数器流加密，钥匙二对整份文件算认证码，先验码再解（错一个字节
都打不开）。标准库里有的就这些，没有引第三方。它挡得住随手翻看——不是银行级
的密码学，说明文档里照实写。

和别的两个出口的关系：
- 隐私中心的「数据.json」是给人看的：明文、全量存档、不带密码。
- 设置高级页的配置导出是 config.json 的往返。
- 这里的备份是唯一「带走」的通道：存档加配置一起、带密码。两样旧的出口不动。

备份里不带 AI 的 Key：钥匙不出门，到新机器上重新填。

大版本升级前的自动备份、还有「导入排队、下次启动生效」的待迁移文件，也住在这。
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Optional, Tuple

from deskling import VERSION

log = logging.getLogger(__name__)

MAGIC = b"DSKLBAK1"
SUFFIX = ".desklingbak"  # 备份文件默认的扩展名
FORMAT = 1  # 备份格式自己的版本号，往后格式变了在这里升
SALT_LEN = 16
KEY_LEN = 32
MAC_LEN = 32
ITERATIONS = 600_000  # PBKDF2 的轮数：派生一次一秒上下，输密码的时候等得起
BLOCK_LABEL = b"blk"  # 流加密每一块的域分隔
BACKUPS_DIR = "backups"  # 存档目录下放自动备份的文件夹
PENDING_IMPORT = "pet.import.json"  # 导入排队用的待迁移文件（下次启动吃掉）
AUTOBACKUP_KEEP = 3  # 自动备份最多留几份


class BackupError(Exception):
    """备份或导入失败。``reason`` 是给界面的一句话的键：
    ``bad_file``（不是一份完整的备份）、``wrong_pw``（密码不对）、``io``（读写不上）。"""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ------------------------------------------------------------ 加密的本体


def _derive(password: str, salt: bytes, iterations: int = ITERATIONS) -> Tuple[bytes, bytes]:
    """密码和盐派生出两把钥匙：前半加密、后半验码。"""
    pool = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, dklen=KEY_LEN * 2
    )
    return pool[:KEY_LEN], pool[KEY_LEN:]


def _xor_mask(key: bytes, length: int) -> bytes:
    """计数器流：HMAC-SHA256(key, b"blk" + 序号) 一块一块拼到够长。"""
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hmac.new(key, BLOCK_LABEL + counter.to_bytes(4, "big"), hashlib.sha256).digest())
        counter += 1
    return bytes(out[:length])


def encrypt_bytes(password: str, plaintext: bytes, *, iterations: int = ITERATIONS) -> bytes:
    """加密一段字节：头 + 盐 + 密文 + 认证码。"""
    salt = os.urandom(SALT_LEN)
    enc_key, mac_key = _derive(password, salt, iterations)
    mask = _xor_mask(enc_key, len(plaintext))
    body = bytes(a ^ b for a, b in zip(plaintext, mask))
    mac = hmac.new(mac_key, MAGIC + salt + body, hashlib.sha256).digest()
    return MAGIC + salt + body + mac


def decrypt_bytes(password: str, blob: bytes, *, iterations: int = ITERATIONS) -> bytes:
    """解开 ``encrypt_bytes`` 的产物。头不对、长度不对、密码不对，都是同一句「打不开」。"""
    head = len(MAGIC) + SALT_LEN
    if not isinstance(blob, bytes) or len(blob) < head + MAC_LEN or not blob.startswith(MAGIC):
        raise BackupError("bad_file")
    salt = blob[len(MAGIC) : head]
    body = blob[head:-MAC_LEN]
    mac = blob[-MAC_LEN:]
    enc_key, mac_key = _derive(password, salt, iterations)
    if not hmac.compare_digest(
        hmac.new(mac_key, MAGIC + salt + body, hashlib.sha256).digest(), mac
    ):
        raise BackupError("wrong_pw")
    mask = _xor_mask(enc_key, len(body))
    return bytes(a ^ b for a, b in zip(body, mask))


# ------------------------------------------------------------ 备份文件的两头


def prepare_payload(store_data: dict, config_data: Optional[dict]) -> dict:
    """装一份备份的内容：存档原样、配置去掉 AI 的 Key。"""
    config = dict(config_data) if isinstance(config_data, dict) else {}
    ai = config.pop("ai", None)
    if isinstance(ai, dict):
        ai = {k: v for k, v in ai.items() if k != "api_key"}
        if ai:
            config["ai"] = ai
    return {"backup": FORMAT, "app": VERSION, "store": dict(store_data), "config": config}


def export_backup(
    path: Path, password: str, *, store_data: dict, config_data: Optional[dict] = None
) -> None:
    """把存档和配置装进一份带密码的备份文件。失败抛 BackupError。"""
    payload = prepare_payload(store_data, config_data)
    blob = encrypt_bytes(password, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(blob)
        os.replace(str(tmp), str(path))
    except OSError as e:
        log.warning("备份写不进去 %s: %s", path, e)
        raise BackupError("io") from e


def import_backup(path: Path, password: str) -> dict:
    """读一份备份文件，返回里面的内容（有 ``store`` 一段才算完整）。失败抛 BackupError。"""
    try:
        blob = Path(path).read_bytes()
    except OSError as e:
        log.warning("备份读不出来 %s: %s", path, e)
        raise BackupError("io") from e
    try:
        payload = json.loads(decrypt_bytes(password, blob).decode("utf-8"))
    except BackupError:
        raise
    except (UnicodeDecodeError, ValueError) as e:
        raise BackupError("bad_file") from e
    if not isinstance(payload, dict) or not isinstance(payload.get("store"), dict):
        raise BackupError("bad_file")
    return payload


# ------------------------------------------------------------ 大版本升级前的自动备份


def _major(version: str) -> Optional[int]:
    """版本号的大版本数字。认不出（开发期占位、写坏了）返回 None，什么也不做。"""
    text = str(version or "").strip().split("-")[0].split("+")[0]
    head = text.split(".")[0]
    try:
        return int(head)
    except ValueError:
        return None


def maybe_autobackup(
    state_file: Path,
    previous_version: str,
    current_version: str,
    *,
    keep: int = AUTOBACKUP_KEEP,
) -> Optional[Path]:
    """大版本要升上去时，把旧版写的存档先拷一份到存档目录的 ``backups/`` 里。

    备份叫 ``pre-v<大版本>.json``（升到 v1 前那份就叫 ``pre-v1.json``）。认不出版本号、
    大版本没有升、或者拷不动，都不动原文件，返回 None；拷好了返回那份备份的位置。
    必须在存档被新版改写之前调（拿到的是旧版留下的样子）。
    """
    old, new = _major(previous_version), _major(current_version)
    if old is None or new is None or new <= old:
        return None
    state_file = Path(state_file)
    if not state_file.is_file():
        return None
    folder = state_file.parent / BACKUPS_DIR
    target = folder / f"pre-v{new}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(state_file), str(target))
        _prune(folder, keep)
    except OSError as e:
        log.warning("大版本前的自动备份没写成 %s: %s", target, e)
        return None
    log.info("大版本升级前的自动备份：%s", target)
    return target


def _prune(folder: Path, keep: int) -> None:
    """自动备份只留最近几份。"""
    backups = sorted(
        (p for p in folder.glob("*.json") if p.is_file()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in backups[keep:]:
        with contextlib.suppress(OSError):
            old.unlink()


# ------------------------------------------------------------ 导入排队（下次启动生效）


def pending_import_path(home: Path) -> Path:
    """待迁移文件的位置：主目录下的 ``pet.import.json``。"""
    return Path(home) / PENDING_IMPORT


def queue_pending_import(home: Path, store_data: dict) -> bool:
    """把要迁移进来的存档排进队。写成了返回 True。"""
    target = pending_import_path(home)
    try:
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(store_data), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(target))
        return True
    except OSError as e:
        log.warning("待迁移文件写不进去 %s: %s", target, e)
        return False


def take_pending_import(home: Path, *, clock: float = 0.0) -> Optional[dict]:
    """把排队的存档取走（读出来就把文件删掉，不认的也删掉：坏了不能一直赖着）。"""
    target = pending_import_path(home)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        log.warning("待迁移文件读不出来，已丢弃 %s: %s", target, e)
        _drop(target)
        return None
    if not isinstance(data, dict):
        _drop(target)
        return None
    _drop(target)
    return data


def _drop(path: Path) -> None:
    with contextlib.suppress(OSError):
        path.unlink()
