"""本机手写代码权限。账号、专库与显式绑定必须同时匹配。"""

import hashlib
import hmac
import json
import os

from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session

from app.models import User


def is_test_database(engine: Engine | None) -> bool:
    # 路由注册时不读取 .env。仅允许显式注入或明确指定的专用 MySQL 测试库。
    try:
        url = engine.url if engine is not None else make_url(os.environ.get("DATABASE_URL", ""))
    except (ArgumentError, ValueError):
        return False
    return url.get_backend_name() == "mysql" and (url.database or "").endswith("_test")


def binding(db: Session, account: User) -> str:
    engine = db.get_bind()
    if (
        os.environ.get("LP_CODING_ENABLED") != "1"
        or not is_test_database(engine)
        or account.is_admin
        or account.username.startswith("_")
    ):
        raise ValueError("只允许在受控测试库绑定普通账号")
    name, server = db.execute(text("SELECT DATABASE(), @@server_uuid")).one()
    if name != engine.url.database or not server:
        raise ValueError("实际数据库与运行配置不符")
    # 沿用普通账号的随机盐。同名重建账号或重建数据库时旧许可自动失效。
    scheme, salt, _ = account.password_hash.split("$")
    if scheme != "scrypt-v1" or not salt:
        raise ValueError("账号凭据格式无效")
    raw = json.dumps([server, name, account.id, account.username, salt], separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def editor_enabled(db: Session, user_id: int) -> bool:
    username = os.environ.get("LP_CODING_EDITOR_USER")
    permission = os.environ.get("LP_CODING_EDITOR_BINDING", "")
    if not username or len(permission) != 64 or not permission.isascii():
        return False
    account = db.get(User, user_id)
    if account is None or account.username != username:
        return False
    try:
        return hmac.compare_digest(permission, binding(db, account))
    except ValueError:
        return False
