"""Expose per-shift teardown dispatch over no-leak before traces."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import teardown
from domain.inventory import Ref

router = APIRouter(tags=["Teardown dispatch"])


@router.post("/shifts/{shift}/teardown-orders", status_code=201)
def claim(shift: Ref, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return teardown.claim(conn, shift, actor["username"])


@router.get("/shifts/{shift}/teardown-orders")
def claimed(shift: Ref, _actor=Depends(allow())):
    with transaction() as conn:
        return {"orders": teardown.orders(conn, shift), **teardown.allowance(conn, shift)}


@router.get("/shifts/{shift}/teardown-candidates")
def candidates(shift: Ref, _actor=Depends(allow())):
    with transaction() as conn:
        return {"candidates": teardown.rank(conn, shift), **teardown.allowance(conn, shift)}


@router.post("/teardown-orders/{order_id}/result", status_code=201)
def outcome(order_id: int, form: teardown.ResultForm, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return teardown.report(conn, order_id, form, actor["username"])


@router.get("/teardown-orders/{order_id}")
def placed(order_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return teardown.detail(conn, order_id)
