"""真实 MySQL 上验证 0004 ↔ 0005，复用只接管显式空测试库的 practice_env。"""

from io import StringIO
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, inspect, text
from test_admin import editor, new_question
from test_practice import get_daily, submission

from app.database import Base
from app.main import SCHEMA_REVISION

pytestmark = pytest.mark.integration

PREVIOUS = "0004_question_publishing"
CURRENT = "0005_coding_training"
CODING_TABLES = {
    "coding_projects",
    "coding_tasks",
    "coding_task_versions",
    "coding_assignments",
    "coding_drafts",
    "coding_snapshots",
    "coding_submissions",
    "coding_judge_jobs",
    "coding_test_results",
    "coding_learning_events",
    "coding_corrections",
}
CONFIG = Path(__file__).resolve().parents[1] / "alembic.ini"


def _rows(engine, names):
    # 按主键固定行序，不能只比较条数，改写旧值同样会丢失学习事实。
    rows = {}
    with engine.connect() as db:
        for name in names:
            table = Base.metadata.tables[name]
            rows[name] = db.execute(table.select().order_by(*table.primary_key)).all()
    return rows


def _revision(engine):
    with engine.connect() as db:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()


def test_upgrade_preserves_legacy_data_and_empty_roundtrip(practice_env):
    engine, app, _ = practice_env
    config = Config(str(CONFIG))
    head_tables = set(inspect(engine).get_table_names())
    assert {name for name in head_tables if name.startswith("coding_")} == CODING_TABLES
    assert _revision(engine) == SCHEMA_REVISION == CURRENT
    # 离线模式无法查看存量数据，禁止生成可绕开保护的降级脚本。
    output = StringIO()
    with pytest.raises(RuntimeError, match="离线"):
        offline = Config(str(CONFIG), output_buffer=output)
        command.downgrade(offline, f"{CURRENT}:{PREVIOUS}", sql=True)
    assert "DROP" not in output.getvalue().upper()
    with TestClient(app) as client:
        command.downgrade(config, PREVIOUS)
        assert set(inspect(engine).get_table_names()) == head_tables - CODING_TABLES
        assert _revision(engine) == PREVIOUS
        pending = client.get("/api/ready")
        assert pending.status_code == 503
        assert pending.json() == {
            "status": "unavailable",
            "database": "connected",
            "schema_status": "pending",
        }

        # 在 0004 上生成真正的账号、作答、复习安排、题库草稿和发布来源。
        editor(client, engine)
        response = client.post("/api/v1/attempts", json=submission(get_daily(client)))
        assert response.status_code == 200
        saved = response.json()
        question_id = new_question(client)
        published = client.post(
            f"/api/v1/admin/questions/{question_id}/publish", json={"revision": 1}
        )
        assert published.status_code == 200
        legacy = head_tables - CODING_TABLES - {"alembic_version", "auth_sessions"}
        before = _rows(engine, legacy)
        assert all(before.values())
        for target in ("head", PREVIOUS, "head"):
            if target == PREVIOUS:
                command.downgrade(config, target)
                assert _revision(engine) == PREVIOUS
                assert set(inspect(engine).get_table_names()) == head_tables - CODING_TABLES
                assert client.get("/api/ready").status_code == 503
            else:
                command.upgrade(config, target)
                assert _revision(engine) == CURRENT
                assert set(inspect(engine).get_table_names()) == head_tables
                assert not any(_rows(engine, CODING_TABLES).values())
                assert client.get("/api/ready").status_code == 200
            assert _rows(engine, legacy) == before
        command.check(config)
        assert client.get(f"/api/v1/history/{saved['id']}").json()["result"] == saved


def assert_guarded(engine, expected_nonempty):
    """实际执行 downgrade，检查包括 Alembic 新建连接在内的 DDL 和数据。"""
    names = set(inspect(engine).get_table_names()) - {"alembic_version", "auth_sessions"}
    before = _rows(engine, names)
    assert {name for name in CODING_TABLES if before[name]} == expected_nonempty
    ddl = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        verb = statement.lstrip().split(maxsplit=1)[0].upper()
        if context.isddl or verb in {"ALTER", "CREATE", "DROP", "RENAME", "TRUNCATE"}:
            ddl.append(verb)

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        with pytest.raises(RuntimeError, match="已有项目实战训练数据") as blocked:
            command.downgrade(Config(str(CONFIG)), PREVIOUS)
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    assert ddl == []
    assert all(name in str(blocked.value) for name in expected_nonempty)
    assert _revision(engine) == CURRENT
    assert _rows(engine, names) == before


def test_lone_project_blocks_before_any_child_table_is_dropped(practice_env):
    engine, app, _ = practice_env
    with TestClient(app) as client:
        editor(client, engine)
        response = client.post("/api/v1/attempts", json=submission(get_daily(client)))
        assert response.status_code == 200
        saved = response.json()
        with engine.begin() as db:
            db.execute(
                Base.metadata.tables["coding_projects"]
                .insert()
                .values(
                    track_id=1,
                    code="frame",
                    name="通道练习",
                    scenario="帧缓存",
                )
            )
        # 父表通常最后删除，此时即使其余实战表全空也必须保留全部表。
        assert_guarded(engine, {"coding_projects"})
        assert client.get("/api/ready").status_code == 200
        assert client.get(f"/api/v1/history/{saved['id']}").json()["result"] == saved
