"""Who may sign in: add, rename, change role, new password, turn off, delete — the owner's page.

It is also the pattern for every list this app will have. Whatever a person can create from the
panel, they can correct and remove from the panel; a delete asks once more on a page of its own and
says what goes with it. Apps built without this were asked for it in their first week of use.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.gate import Me, Role
from app.auth.passwords import hash_password, new_initial_password
from app.core.text import normalize_digits, utc_now
from app.db.models import COLLEAGUE_NAME_MAX_CHARS, Colleague
from app.db.session import session_scope
from app.web.pages import OWNER, SEE_OTHER, form_of, page

router = APIRouter(prefix="/colleagues")


class Wrong(Exception):
    """Why nothing was changed; the template holds the sentence for each code."""

    def __init__(self, code: str) -> None:
        self.code = code


def _name_and_role(form: dict[str, str]) -> tuple[str, Role]:
    name = " ".join(normalize_digits(form.get("name", "")).split())
    if not name or len(name) > COLLEAGUE_NAME_MAX_CHARS:
        raise Wrong("name")
    try:
        return name, Role(form.get("role", ""))
    except ValueError:
        raise Wrong("role") from None


async def _to_change(session: AsyncSession, colleague_id: int) -> tuple[Colleague, bool]:
    """The row, and whether it is the only owner left who can sign in. The owners are locked, so two
    people removing each other at the same moment cannot leave the app with none."""
    owners = (
        await session.scalars(
            select(Colleague.id)
            .where(Colleague.role == Role.OWNER, Colleague.active)
            .order_by(Colleague.id)
            .with_for_update()
        )
    ).all()
    row = await session.get(Colleague, colleague_id, populate_existing=True)
    if row is None:
        raise HTTPException(status_code=404)
    return row, list(owners) == [colleague_id]


async def _list(request: Request, me: Me, status_code: int = 200, **more: object) -> HTMLResponse:
    limit = request.app.state.settings.database.list_max_rows_count
    async with request.app.state.session_factory() as session:
        rows = (
            await session.scalars(select(Colleague).order_by(Colleague.name).limit(limit))
        ).all()
    return page(
        request, "colleagues.html", status_code, me=me, colleagues=rows, roles=list(Role), **more
    )


@router.get("", response_class=HTMLResponse)
async def colleagues(request: Request, me: Me = Depends(OWNER)) -> HTMLResponse:
    return await _list(request, me)


@router.post("")
async def add(request: Request, me: Me = Depends(OWNER)) -> Response:
    auth = request.app.state.settings.auth
    password = new_initial_password(auth)
    try:
        name, role = _name_and_role(await form_of(request))
        async with session_scope(request.app.state.session_factory) as session:
            session.add(
                Colleague(
                    name=name,
                    role=role,
                    active=True,
                    password_hash=hash_password(auth, password),
                    password_changed_at=utc_now(),
                )
            )
    except Wrong as e:
        return await _list(request, me, 400, wrong=e.code)
    except IntegrityError:
        return await _list(request, me, 400, wrong="taken")
    # Shown once, on this page only: the password itself is kept nowhere.
    return await _list(request, me, new_password=password, new_for=name)


@router.post("/{colleague_id}")
async def change(request: Request, colleague_id: int, me: Me = Depends(OWNER)) -> Response:
    form = await form_of(request)
    try:
        name, role = _name_and_role(form)
        active = form.get("active") == "1"
        async with session_scope(request.app.state.session_factory) as session:
            row, last_owner = await _to_change(session, colleague_id)
            if last_owner and (role != Role.OWNER or not active):
                raise Wrong("last_owner")
            row.name, row.role, row.active = name, role, active
    except Wrong as e:
        return await _list(request, me, 400, wrong=e.code)
    except IntegrityError:
        return await _list(request, me, 400, wrong="taken")
    return RedirectResponse("/colleagues", status_code=SEE_OTHER)


@router.post("/{colleague_id}/password")
async def new_password(request: Request, colleague_id: int, me: Me = Depends(OWNER)) -> Response:
    """A forgotten password: a new one is made, and every place they were signed in is signed out."""
    auth = request.app.state.settings.auth
    password = new_initial_password(auth)
    async with session_scope(request.app.state.session_factory) as session:
        row, _ = await _to_change(session, colleague_id)
        row.password_hash, row.password_changed_at = hash_password(auth, password), utc_now()
        name = row.name
    return await _list(request, me, new_password=password, new_for=name)


@router.get("/{colleague_id}/delete", response_class=HTMLResponse)
async def ask_delete(request: Request, colleague_id: int, me: Me = Depends(OWNER)) -> HTMLResponse:
    async with request.app.state.session_factory() as session:
        row = await session.get(Colleague, colleague_id)
    if row is None:
        raise HTTPException(status_code=404)
    return page(request, "colleague_delete.html", me=me, colleague=row)


@router.post("/{colleague_id}/delete")
async def delete(request: Request, colleague_id: int, me: Me = Depends(OWNER)) -> Response:
    try:
        async with session_scope(request.app.state.session_factory) as session:
            row, last_owner = await _to_change(session, colleague_id)
            if last_owner:
                raise Wrong("last_owner")
            await session.delete(row)
    except Wrong as e:
        return await _list(request, me, 400, wrong=e.code)
    return RedirectResponse("/colleagues", status_code=SEE_OTHER)
