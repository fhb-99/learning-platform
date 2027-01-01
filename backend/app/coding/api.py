"""实战工作台。用户只能访问公开介绍及本人分派，不提供回传成绩的接口。"""

import json
import os
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.auth import AuthenticatedUser
from app.coding import service, workbench
from app.coding.access import is_test_database


def _same_account(user: AuthenticatedUser, request: Request):
    # 其它标签页可能已经切换登录账号。旧工作台读请求也必须匹配当前会话。
    expected = request.headers.getlist("X-Coding-User")
    if (expected or os.environ.get("LP_CODING_EDITOR_USER")) and expected != [user.username]:
        raise HTTPException(403, "实战账号已变更，请重新登录")


def _unique_keys(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError
    return values


def _invalid_number(value):
    # 此接口所有编号和修订均为整数，说明材料也无需浮点数。
    raise ValueError


class _JSONRequest(Request):
    async def stream(self):
        size = 0
        async for chunk in super().stream():
            size += len(chunk)
            if size > 128 * 1024:
                raise HTTPException(413, "实战请求体超过上限")
            yield chunk

    async def json(self):
        # 拒绝同名字段被后值覆盖，禁止 NaN、Infinity、非法 UTF-8 和非对象正文。
        try:
            data = json.loads(
                (await self.body()).decode("utf-8"),
                object_pairs_hook=_unique_keys,
                parse_constant=_invalid_number,
                parse_float=_invalid_number,
            )
            if type(data) is not dict:
                raise ValueError
            return data
        except (ValueError, RecursionError):
            raise HTTPException(422, "实战请求内容不符合要求") from None


class _CodingRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            if not is_test_database(request.app.state.db_engine):
                raise HTTPException(404)
            # 现有会话校验用 compare_digest 比较字符串，非 ASCII 会触发 TypeError。
            if request.method in {"PUT", "POST"}:
                tokens = request.headers.getlist("X-CSRF-Token")
                if len(tokens) > 1 or (tokens and not tokens[0].isascii()):
                    raise HTTPException(403, "请求校验失败，请刷新页面")
            return await handler(_JSONRequest(request.scope, request.receive))

        return handle


router = APIRouter(
    prefix="/api/v1/coding",
    tags=["项目实战"],
    route_class=_CodingRoute,
    dependencies=[Depends(_same_account)],
)
Identifier = Annotated[int, Path(gt=0, le=2**31 - 1)]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StartAssignment(_Body):
    task: str | None = Field(default=None, min_length=1, max_length=64)
    repeat: bool = False


class RestoreDraft(_Body):
    task_version_id: int = Field(gt=0)
    base_revision: int = Field(gt=0)
    source: Literal["starter", "previous", "submission"]
    submission_id: int | None = Field(default=None, gt=0, le=2**31 - 1)


class _Files(_Body):
    task_version_id: int = Field(gt=0)
    files: dict[str, str]
    evidence: dict | None = None


class SaveDraft(_Files):
    base_revision: int = Field(gt=0)


class AcceptSnapshot(_Files):
    draft_revision: int = Field(gt=0)
    idempotency_key: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,64}$")


def _now(request):
    # 与 0005 的 MySQL DATETIME 精度一致，首次响应与重放使用相同时间。
    return request.app.state.clock().replace(microsecond=0)


@router.get("/tasks")
def tasks(user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return workbench.browse(db, user.id, _now(request))


@router.get("/tasks/{task}")
def task_details(task: str, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return workbench.details(db, user.id, _now(request), task=task)


@router.post("/assignments")
def start(data: StartAssignment, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db, db.begin():
        return workbench.start(db, user, data, _now(request))


@router.get("/assignments/{assignment_id}")
def assignment(assignment_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return service.assignment_summary(db, user.id, assignment_id)


@router.get("/assignments/{assignment_id}/package")
def package(assignment_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return workbench.details(db, user.id, _now(request), assignment_id=assignment_id)


@router.get("/assignments/{assignment_id}/draft")
def draft(
    assignment_id: Identifier,
    user: AuthenticatedUser,
    request: Request,
    revision: Annotated[int | None, Query(gt=0, le=2**31 - 1)] = None,
):
    with Session(request.app.state.db_engine) as db:
        return service.draft_view(db, user.id, assignment_id, revision)


@router.put("/assignments/{assignment_id}/draft")
def save(assignment_id: Identifier, data: SaveDraft, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db, db.begin():
        return service.save(db, user.id, assignment_id, data, _now(request))


@router.post("/assignments/{assignment_id}/draft/restore")
def restore(
    assignment_id: Identifier, data: RestoreDraft, user: AuthenticatedUser, request: Request
):
    with Session(request.app.state.db_engine) as db, db.begin():
        return service.save(db, user.id, assignment_id, data, _now(request), restore=True)


@router.post("/assignments/{assignment_id}/runs", status_code=202)
def run(assignment_id: Identifier, data: AcceptSnapshot, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db, db.begin():
        return service.accept(db, user, assignment_id, "run", data, _now(request))


@router.post("/assignments/{assignment_id}/submissions", status_code=202)
def submit(
    assignment_id: Identifier, data: AcceptSnapshot, user: AuthenticatedUser, request: Request
):
    with Session(request.app.state.db_engine) as db, db.begin():
        return service.accept(db, user, assignment_id, "submission", data, _now(request))


@router.get("/runs/{run_id}")
def run_report(run_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return service.run_view(db, user.id, run_id)


@router.get("/submissions/{submission_id}")
def submission_report(submission_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return service.submission_view(db, user.id, submission_id)


@router.get("/submissions/{submission_id}/snapshot")
def snapshot(submission_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return service.snapshot_view(db, user.id, submission_id)


@router.get("/assignments/{assignment_id}/submissions")
def history(assignment_id: Identifier, user: AuthenticatedUser, request: Request):
    with Session(request.app.state.db_engine) as db:
        return service.history(db, user.id, assignment_id)


@router.post("/submissions/{submission_id}/retry", status_code=202)
def retry(
    submission_id: Identifier, user: AuthenticatedUser, request: Request, data: _Body | None = None
):
    with Session(request.app.state.db_engine) as db, db.begin():
        return service.retry(db, user.id, submission_id, _now(request))
