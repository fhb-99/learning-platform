"""仅在显式启用的项目临时测试库预置 M2 教学版本、普通账号和三个分派。"""

import argparse
import getpass
import hmac
import json
import os
import secrets
from datetime import datetime, timezone

from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.auth import Credentials, hash_password
from app.coding import access, catalog
from app.coding.models import (
    CodingAssignment,
    CodingDraft,
    CodingLearningEvent,
    CodingProject,
    CodingTask,
    CodingTaskVersion,
)
from app.config import Settings
from app.database import create_db_engine
from app.models import Track, User
from app.practice import local_day

_COURSE = catalog.COURSE
# 保留内部归属，不授予管理员权限。前导下划线不属于网页账号格式。
_REVIEWER = "_m2_fixture_reviewer"
_TASKS = {
    "HT-C001": ("限长帧缓存", "implementation", 2, ["双端队列", "顺序与容量"]),
    "HT-F001": ("多相机帧路由", "feature", 3, ["独立状态", "接口兼容"]),
    "HT-B001": ("跨通道丢帧排查", "bugfix", 3, ["故障复现", "回归测试"]),
}


def _versions(db: Session, track: Track, now: datetime) -> list[CodingTaskVersion]:
    project = db.scalar(select(CodingProject).where(CodingProject.code == _COURSE))
    reviewer = db.scalar(select(User).where(User.username == _REVIEWER))
    if project is not None:
        if project.track_id != track.id or reviewer is None or reviewer.is_admin:
            raise ValueError("预置项目或审核记录不符")
        versions = []
        for code in catalog.TASKS:
            task = db.scalar(select(CodingTask).where(CodingTask.code == code))
            if task is None or task.project_id != project.id or task.mode != _TASKS[code][1]:
                raise ValueError("教学任务归属不符")
            version = db.scalar(
                select(CodingTaskVersion).where(
                    CodingTaskVersion.task_id == task.id, CodingTaskVersion.version == 1
                )
            )
            if (
                not catalog.matches_version(code, version)
                or version.reviewed_by != reviewer.id
                or version.stopped_at is not None
                or version.published_at > now
            ):
                raise ValueError("教学版本与当前发布条件不符")
            versions.append(version)
        return versions

    if reviewer is not None:
        raise ValueError("已有同名审核归属，拒绝复用")
    reviewer = User(username=_REVIEWER, password_hash=hash_password(secrets.token_urlsafe()))
    project = CodingProject(
        track_id=track.id, code=_COURSE, name="离线录像训练", scenario="合成帧记录与缓存"
    )
    db.add_all([project, reviewer])
    db.flush()
    versions = []
    for order, code in enumerate(catalog.TASKS, 1):
        title, mode, difficulty, topics = _TASKS[code]
        task = CodingTask(
            project_id=project.id,
            code=code,
            title=title,
            mode=mode,
            difficulty=difficulty,
            sort_order=order,
            topics=topics,
            prerequisites=[],
        )
        db.add(task)
        db.flush()
        version = CodingTaskVersion(
            task_id=task.id,
            version=1,
            revision=1,
            reviewed_by=reviewer.id,
            published_at=now,
            **catalog.version_spec(code),
        )
        db.add(version)
        versions.append(version)
    db.flush()
    return versions


def _prepare(engine, username, password, now):
    if os.environ.get("LP_CODING_ENABLED") != "1" or not access.is_test_database(engine):
        raise ValueError("只允许在显式启用的独立 MySQL 测试库预置受控教学数据")
    try:
        Credentials(username=username, password=password)
    except ValidationError:
        raise ValueError("测试用户名或密码不符合平台要求") from None
    now = (now or datetime.now(timezone.utc).replace(tzinfo=None)).replace(microsecond=0)
    if now.tzinfo is not None:
        raise ValueError("请传入无时区 UTC 时间")
    return now


def _track(db, engine):
    # 先锁唯一既有方向，再检查版本和账号。避免两个预置进程各写一半。
    track = db.scalar(select(Track).where(Track.code == "computer-basics").with_for_update())
    if track is None:
        raise ValueError("请先在目标测试库导入原平台开发样题")
    if db.scalar(text("SELECT DATABASE()")) != engine.url.database or db.scalars(
        text("SELECT version_num FROM alembic_version")
    ).all() != ["0005_coding_training"]:
        raise ValueError("数据库或迁移版本不符")
    return track


def bootstrap_editor(engine: Engine, username: str, password: str, *, now=None) -> int:
    """新建本机练习账号和已审核任务，不预先分派，不接管已有账号。"""
    now = _prepare(engine, username, password, now)
    with Session(engine) as db, db.begin():
        track = _track(db, engine)
        if db.scalar(select(User.id).where(User.username == username)):
            raise ValueError("测试账号已存在，拒绝覆盖或接管")
        _versions(db, track, now)
        account = User(username=username, password_hash=hash_password(password))
        db.add(account)
        db.flush()
        return account.id


def editor_binding(engine: Engine, username: str) -> str:
    """仅供本机启动器取得授权值，不允许作为 HTTP 接口或返回给浏览器。"""
    if os.environ.get("LP_CODING_ENABLED") != "1" or not access.is_test_database(engine):
        raise ValueError("仅可绑定受控测试库中的账号")
    with Session(engine) as db:
        account = db.scalar(select(User).where(User.username == username))
        if account is None or account.username != username:
            raise ValueError("测试账号不存在")
        return access.binding(db, account)


def bootstrap(engine: Engine, username: str, password: str, *, now=None) -> dict[str, int]:
    """仅新增整组样例。重试返回原轮次，不重置已有密码、草稿、提交或完成状态。"""
    now = _prepare(engine, username, password, now)
    with Session(engine) as db, db.begin():
        track = _track(db, engine)
        learner = db.scalar(select(User).where(User.username == username))
        fresh = learner is None
        if fresh:
            learner = User(username=username, password_hash=hash_password(password))
            db.add(learner)
            db.flush()
        else:
            try:
                salt = learner.password_hash.split("$")[1]
                verified = hmac.compare_digest(learner.password_hash, hash_password(password, salt))
            except (IndexError, ValueError):
                verified = False
            if (
                not verified
                or learner.username != username
                or learner.is_admin
                or not db.scalar(select(CodingProject.id).where(CodingProject.code == _COURSE))
            ):
                raise ValueError("拒绝接管已有账号")
        versions = _versions(db, track, now)
        result = {}
        for code, version in zip(catalog.TASKS, versions, strict=True):
            if not fresh:
                assignment = db.scalar(
                    select(CodingAssignment).where(
                        CodingAssignment.user_id == learner.id,
                        CodingAssignment.task_id == version.task_id,
                        CodingAssignment.task_version_id == version.id,
                        CodingAssignment.round_no == 1,
                    )
                )
                if (
                    assignment is None
                    or assignment.reason != "M2 固定教学样例"
                    or assignment.source != "assigned"
                ):
                    raise ValueError("已有非预置账号或缺失记录，拒绝覆盖")
                initial = db.scalar(
                    select(CodingDraft).where(
                        CodingDraft.assignment_id == assignment.id,
                        CodingDraft.revision == 1,
                    )
                )
                event = db.scalar(
                    select(CodingLearningEvent.id).where(
                        CodingLearningEvent.assignment_id == assignment.id,
                        CodingLearningEvent.kind == "assigned",
                        CodingLearningEvent.source == "m2_fixture",
                    )
                )
                if (
                    not initial
                    or not event
                    or catalog.profile(code, "starter")
                    != {"files": initial.files, "evidence": initial.evidence}
                ):
                    raise ValueError("原分派的起始材料或事件缺失，拒绝覆盖")
            else:
                assignment = CodingAssignment(
                    user_id=learner.id,
                    task_id=version.task_id,
                    task_version_id=version.id,
                    round_no=1,
                    source="assigned",
                    reason="M2 固定教学样例",
                    status="active",
                    started_at=now,
                )
                db.add(assignment)
                db.flush()
                db.add(
                    CodingDraft(
                        assignment_id=assignment.id,
                        revision=1,
                        saved_at=now,
                        **catalog.profile(code, "starter"),
                    )
                )
                db.add(
                    CodingLearningEvent(
                        assignment_id=assignment.id,
                        user_id=learner.id,
                        task_version_id=version.id,
                        kind="assigned",
                        source="m2_fixture",
                        occurred_at=now,
                        local_date=local_day(now, learner),
                    )
                )
            result[code] = assignment.id
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", required=True)
    parser.add_argument("--editor", action="store_true", help="新建无分派的本机编辑账号")
    parser.add_argument("--database", required=True, help="须与 DATABASE_URL 指向的测试库名一致")
    args = parser.parse_args()
    try:
        engine = create_db_engine(Settings().database_url.get_secret_value())
        try:
            if engine.url.database != args.database or not args.database.endswith("_test"):
                parser.error("实际连接与指定的测试库不符")
            password = getpass.getpass("受控测试账号密码 ")
            if args.editor:
                uid = bootstrap_editor(engine, args.username, password)
                # 仅显式新建时向本机运维者输出一次。不要把输出放入日志或前端配置。
                print(
                    json.dumps({"user_id": uid, "binding": editor_binding(engine, args.username)})
                )
            else:
                print(json.dumps(bootstrap(engine, args.username, password)))
        finally:
            engine.dispose()
    except (ValueError, OSError, SQLAlchemyError, EOFError):
        parser.error("预置失败，请核对测试库、版本、账号与受控开关")


if __name__ == "__main__":
    main()
