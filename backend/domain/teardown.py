"""Dispatch at most three bellows teardowns per shift to audit no-leak before traces."""
from math import sqrt

import numpy as np
from pydantic import BaseModel, Field
from sklearn.linear_model import LogisticRegression

from core.errors import DomainError

QUOTA = 3  # 每班最多拆三只气囊
EXPLORE_WEIGHT = 0.5  # 稀少掉压走势的探索加分权重
NEAR_RADIUS = 1.0  # 标准化特征空间里“同类掉压走势”的半径
MIN_CLASS = 3  # 校准漏判风险时每类至少需要的拆检记录数
FEATURES = ("hold_ratio", "slope", "steepest_drop", "mean_drift")


class ResultForm(BaseModel):
    actual_leak: bool
    note: str = Field(min_length=3, max_length=200)


def _vector(row):
    features = row["features"]["pressure_features"]
    return [features[key] for key in FEATURES]


def _history(conn):
    """全部拆检结论：上一班晚到的记录同样进入历史，参与下一只的挑选。"""
    return conn.execute(
        "SELECT o.trace_code, r.actual_leak, f.features FROM teardown_results r "
        "JOIN teardown_orders o ON o.id = r.order_id "
        "JOIN leakage_findings f ON f.trace_code = o.trace_code"
    ).fetchall()


def _unclaimed(conn, shift):
    """判成不漏的修前测迹：任何班都未领取，且本班同一只气囊只领一回。"""
    return conn.execute(
        "SELECT t.code AS trace_code, i.bellows_code, f.leak_probability, f.features "
        "FROM pressure_traces t "
        "JOIN leakage_findings f ON f.trace_code = t.code "
        "JOIN duct_isolations i ON i.code = t.isolation_code "
        "WHERE t.phase = 'before' AND NOT f.leakage "
        "AND NOT EXISTS (SELECT 1 FROM teardown_orders o WHERE o.trace_code = t.code) "
        "AND NOT EXISTS (SELECT 1 FROM teardown_orders o "
        "                WHERE o.shift = %(shift)s AND o.bellows_code = i.bellows_code) "
        "ORDER BY t.code",
        {"shift": shift},
    ).fetchall()


def rank(conn, shift):
    """按最新拆检历史重挑未领候选：既多抓漏判，也抽到以往很少拆过的掉压走势。"""
    candidates = _unclaimed(conn, shift)
    if not candidates:
        return []
    history = _history(conn)
    vectors = np.array([_vector(row) for row in (*history, *candidates)])
    center = vectors.mean(axis=0)
    spread = vectors.std(axis=0)
    scale = np.where(spread < 1e-9, 1.0, spread)
    points = (vectors - center) / scale
    torn, labels = points[:len(history)], [row["actual_leak"] for row in history]
    model = None
    if labels.count(True) >= MIN_CLASS and labels.count(False) >= MIN_CLASS:
        model = LogisticRegression().fit(torn, labels)
    ranked = []
    for row, point in zip(candidates, points[len(history):], strict=True):
        near = int(np.sum(np.linalg.norm(torn - point, axis=1) < NEAR_RADIUS)) if history else 0
        bonus = 1 / sqrt(1 + near)
        if model is not None:
            risk = float(model.predict_proba([point])[0, 1])
            basis = f"由{len(labels)}条拆检记录校准"
        else:
            risk = float(row["leak_probability"])
            basis = f"拆检记录不足{2 * MIN_CLASS}条，按判不漏概率贴近判界0.50度量"
        score = risk + EXPLORE_WEIGHT * bonus
        reason = (
            f"漏判风险{risk:.3f}（{basis}，判不漏概率{row['leak_probability']:.2f}）；"
            f"同类掉压走势历史拆检{near}次，稀少加分{bonus:.3f}×{EXPLORE_WEIGHT}；综合{score:.3f}"
        )
        ranked.append({
            "trace_code": row["trace_code"],
            "bellows_code": row["bellows_code"],
            "leak_probability": row["leak_probability"],
            "risk": risk,
            "near": near,
            "bonus": bonus,
            "score": score,
            "reason": reason,
        })
    ranked.sort(key=lambda item: (-item["score"], item["trace_code"]))
    return ranked


def allowance(conn, shift):
    row = conn.execute("SELECT quota FROM dispatch_shifts WHERE shift=%s", (shift,)).fetchone()
    used = conn.execute(
        "SELECT count(*) AS used FROM teardown_orders WHERE shift=%s", (shift,)
    ).fetchone()["used"]
    return {"quota": row["quota"] if row else QUOTA, "used": used}


def claim(conn, shift, actor):
    """领一只：班次名额行级串行化，两名技师同时提交领单也共用三个名额。"""
    conn.execute("INSERT INTO dispatch_shifts(shift) VALUES (%s) ON CONFLICT DO NOTHING", (shift,))
    allowed = conn.execute("SELECT quota FROM dispatch_shifts WHERE shift=%s FOR UPDATE", (shift,)).fetchone()
    if allowance(conn, shift)["used"] >= allowed["quota"]:
        raise DomainError(409, "本班三只气囊拆检名额已用完")
    ranked = rank(conn, shift)
    if not ranked:
        raise DomainError(404, "没有判成不漏且未被领取的修前测迹")
    top = ranked[0]
    return conn.execute(
        "INSERT INTO teardown_orders(shift,bellows_code,trace_code,reason,score,claimed_by) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (shift, top["bellows_code"], top["trace_code"], top["reason"], top["score"], actor),
    ).fetchone()


def order(conn, order_id):
    row = conn.execute("SELECT * FROM teardown_orders WHERE id=%s", (order_id,)).fetchone()
    if row is None:
        raise DomainError(404, "Teardown order not found")
    return row


def detail(conn, order_id):
    row = conn.execute(
        "SELECT o.*, r.actual_leak, r.note, r.reported_by, r.reported_at "
        "FROM teardown_orders o LEFT JOIN teardown_results r ON r.order_id = o.id WHERE o.id=%s",
        (order_id,),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Teardown order not found")
    return row


def orders(conn, shift):
    return conn.execute(
        "SELECT o.*, r.actual_leak, r.note, r.reported_by, r.reported_at "
        "FROM teardown_orders o LEFT JOIN teardown_results r ON r.order_id = o.id "
        "WHERE o.shift=%s ORDER BY o.id",
        (shift,),
    ).fetchall()


def report(conn, order_id, form, actor):
    """拆检结果一到即重挑未领候选；名额仍记在原班，晚到记录同样进入历史。"""
    placed = order(conn, order_id)
    saved = conn.execute(
        "INSERT INTO teardown_results(order_id,actual_leak,note,reported_by) "
        "VALUES (%s,%s,%s,%s) RETURNING *",
        (order_id, form.actual_leak, form.note, actor),
    ).fetchone()
    rest = allowance(conn, placed["shift"])
    ranked = rank(conn, placed["shift"]) if rest["used"] < rest["quota"] else []
    return {"result": saved, "next_pick": ranked[0] if ranked else None, **rest}
