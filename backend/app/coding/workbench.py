"""学习者视角的公开教学目录、不可变题包和自主领取。"""

import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.coding import access, catalog, jobs, service
from app.coding.models import (
    CodingAssignment,
    CodingDraft,
    CodingLearningEvent,
    CodingProject,
    CodingSnapshot,
    CodingTask,
    CodingTaskVersion,
)
from app.practice import local_day

# 任务卡采用公开题面给出的预计时长上限。学习日只用于说明课程位置。
_DURATION = {"HT-C001": 25, "HT-F001": 90, "HT-B001": 60}


@dataclass
class _Entry:
    task: CodingTask
    version: CodingTaskVersion
    rounds: list[CodingAssignment]
    last_activity: datetime | None
    locked: str | None

    @property
    def current(self):
        return self.rounds[0] if self.rounds else None

    @property
    def status(self):
        if self.locked:
            return "locked"
        return self.current.status if self.current else "available"

    def card(self, selected=None):
        selected = selected or self.current
        return {
            "task": self.task.code,
            "title": self.task.title,
            "mode": self.task.mode,
            "difficulty": self.task.difficulty,
            "minutes": _DURATION[self.task.code],
            "study_days": ["D52", "D54"] if self.task.code == "HT-B001" else ["D52"],
            "module": "相机与音视频",
            "topics": self.task.topics,
            "prerequisites": self.task.prerequisites,
            "task_version_id": self.version.id,
            "version": self.version.version,
            "status": "locked" if self.locked else (selected.status if selected else "available"),
            "can_repeat": self.status == "completed" and self.version.stopped_at is None,
            "assignment_id": selected.id if selected else None,
            "round_no": selected.round_no if selected else 0,
            "reason": self.locked or (selected.reason if selected else "满足前置条件，可直接领取"),
            "rounds": [
                {
                    "assignment_id": item.id,
                    "round_no": item.round_no,
                    "status": item.status,
                    "version": self.version.version,
                }
                for item in self.rounds
            ],
        }


def _directory(db, user_id, now, *, lock=False):
    project = db.scalar(select(CodingProject).where(CodingProject.code == catalog.COURSE))
    if project is None:
        return None, []
    query = (
        select(CodingTask, CodingTaskVersion)
        .join(CodingTaskVersion)
        .where(
            CodingTask.project_id == project.id,
            CodingTask.code.in_(catalog.TASKS),
            CodingTaskVersion.version == 1,
            CodingTaskVersion.published_at <= now,
        )
        .order_by(CodingTask.sort_order, CodingTask.code)
    )
    rows = db.execute(query.with_for_update() if lock else query).all()
    versions = {v.id: task.code for task, v in rows}
    rounds = defaultdict(list)
    activity = {}
    completed = set()
    # 不为浏览动作记事件。最近交互按实际保存、试跑或提交受理时间计算。
    for item, saved, accepted in db.execute(
        select(
            CodingAssignment,
            select(func.max(CodingDraft.saved_at))
            .where(CodingDraft.assignment_id == CodingAssignment.id)
            .scalar_subquery(),
            select(func.max(CodingSnapshot.accepted_at))
            .where(CodingSnapshot.assignment_id == CodingAssignment.id)
            .scalar_subquery(),
        )
        .where(CodingAssignment.user_id == user_id, CodingAssignment.task_version_id.in_(versions))
        .order_by(CodingAssignment.round_no.desc())
    ):
        rounds[item.task_version_id].append(item)
        if item.status == "completed":
            completed.add(versions[item.task_version_id])
        if item.status == "active":
            activity[item.task_version_id] = max(
                item.started_at, saved or item.started_at, accepted or item.started_at
            )
    entries = []
    for task, version in rows:
        history = rounds[version.id]
        if not catalog.matches_version(task.code, version):
            continue
        if version.stopped_at and not history:
            continue
        locked = None
        if history and history[0].status == "stopped":
            locked = "本轮已停止"
        elif not history and not all(p in completed for p in task.prerequisites):
            locked = "请先完成前置任务"
        entries.append(_Entry(task, version, history, activity.get(version.id), locked))
    return project, entries


def _next(entries):
    active = [e for e in entries if e.status == "active"]
    if active:
        return max(active, key=lambda e: (e.last_activity, e.current.id)), None
    for entry in entries:
        if entry.status == "available":
            return entry, None
    if not entries:
        return None, "当前暂无已发布的教学任务"
    if any(e.locked for e in entries):
        return None, "暂无可领取任务，请查看前置条件和任务状态"
    if all(e.version.stopped_at for e in entries):
        return None, "当前版本已停止新分派，可以查看已有记录"
    return None, "已完成全部任务，可以查看记录或重新练习"


def browse(db: Session, user_id: int, now: datetime):
    project, entries = _directory(db, user_id, now)
    suggested, reason = _next(entries)
    return {
        "editor": access.editor_enabled(db, user_id),
        "project": (
            {"code": project.code, "name": project.name, "scenario": project.scenario}
            if project and entries
            else None
        ),
        "tasks": [entry.card() for entry in entries],
        "next_task": suggested.task.code if suggested else None,
        "empty_reason": reason,
    }


def _files(task):
    try:
        return catalog.public_files(task)
    except (OSError, ValueError):
        raise HTTPException(409, "教学工程与已审核版本不一致，暂不可用") from None


def _details(entry, selected, editor):
    task = entry.task.code
    files = _files(task)
    statement = entry.version.statement
    # 展示所领版本的公开表格和样例，不引入判题目录或另一套规则。
    requirements = [
        {"code": code, "title": title.strip(), "description": detail.strip()}
        for code, title, detail in re.findall(
            r"^\|\s*([CFB]\d+)\s+([^|\n]+)\|([^|\n]+)\|", statement, re.MULTILINE
        )
    ]
    if tuple(row["code"] for row in requirements) != catalog.checks(task, "submission"):
        raise HTTPException(409, "当前公开要求不完整")
    return {
        **entry.card(selected),
        "editor": editor,
        "statement": statement,
        "requirements": requirements,
        "example": catalog.public_example(task),
        "editable_paths": list(catalog.EDITABLE[task]),
        "files": files,
    }


def details(db, user_id, now, *, task=None, assignment_id=None):
    _, entries = _directory(db, user_id, now)
    for entry in entries:
        if task == entry.task.code:
            return _details(entry, entry.current, access.editor_enabled(db, user_id))
        for old in entry.rounds:
            if old.id == assignment_id:
                return _details(entry, old, access.editor_enabled(db, user_id))
    raise HTTPException(404, "找不到可用的教学任务")


def start(db, user, data, now):
    # 默认选择、显式领取和重新练习串行裁决，唯一活动轮次约束是最后一道保护。
    jobs.lock_queue(db)
    _, entries = _directory(db, user.id, now, lock=True)
    if data.task is None:
        if data.repeat:
            raise HTTPException(422, "重新练习需要指定任务")
        entry, reason = _next(entries)
        if entry is None:
            raise HTTPException(409, reason)
    else:
        entry = next((e for e in entries if e.task.code == data.task), None)
        if entry is None:
            raise HTTPException(404, "找不到可用的教学任务")
    if entry.locked:
        raise HTTPException(409, entry.locked)
    if data.repeat and not any(r.status == "completed" for r in entry.rounds):
        raise HTTPException(409, "完成一轮后才能重新练习")
    if entry.current and (entry.status == "active" or not data.repeat):
        return service.assignment_summary(db, user.id, entry.current.id)
    if entry.version.stopped_at:
        raise HTTPException(409, "当前版本已经停止新分派")
    files = _files(entry.task.code)
    if data.repeat:
        source, reason = "repeat", "本次从起始工程重新练习，上一轮记录已保留"
    elif data.task is not None:
        source, reason = "self", "自主选择，已满足该任务前置条件"
    else:
        source, reason = "assigned", "按课程顺序推荐的下一项未完成任务"
    assignment = CodingAssignment(
        user_id=user.id,
        task_id=entry.task.id,
        task_version_id=entry.version.id,
        round_no=entry.current.round_no + 1 if entry.current else 1,
        source=source,
        reason=reason,
        status="active",
        started_at=now,
    )
    db.add(assignment)
    db.flush()
    db.add(
        CodingDraft(
            assignment_id=assignment.id,
            revision=1,
            files={name: files[name] for name in catalog.EDITABLE[entry.task.code]},
            saved_at=now,
        )
    )
    db.add(
        CodingLearningEvent(
            assignment_id=assignment.id,
            user_id=user.id,
            task_version_id=entry.version.id,
            kind="assigned",
            source=source,
            occurred_at=now,
            local_date=local_day(now, user),
        )
    )
    return service.assignment_summary(db, user.id, assignment.id)
