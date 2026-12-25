"""Everything the panel can create, it can correct and remove — on a real PostgreSQL."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.auth.owner import make_owner
from app.db.models import Colleague
from app.db.session import session_scope
from app.web.app import create_app
from tests.conftest import make_settings
from tests.db import with_db

pytestmark = pytest.mark.realdb


@pytest.fixture
def owner(fresh_url: str) -> Iterator[TestClient]:
    """The panel, signed in as the only colleague there is — so in a database of its own."""

    async def make(factory):
        async with session_scope(factory) as s:
            return await make_owner(s, make_settings().auth, name="Ada", reset=False)

    password = with_db(fresh_url, make)
    with TestClient(create_app(make_settings(fresh_url)), follow_redirects=False) as c:
        assert sign_in(c, "Ada", password).status_code == 303
        yield c


def test_a_reset_is_for_the_owner_named_and_nobody_else(fresh_url, owner):
    async def reset(factory, name: str) -> str:
        async with session_scope(factory) as s:
            return await make_owner(s, make_settings().auth, name=name, reset=True)

    assert "No owner is called Bob" in with_db(fresh_url, lambda f: reset(f, "Bob"))
    assert owner.get("/").status_code == 200  # Ada's password is as it was
    assert sign_in(owner, "Ada", with_db(fresh_url, lambda f: reset(f, "Ada"))).status_code == 303


class Browser:
    """Another person on the same running app: their own cookies, the one event loop. A second
    `with TestClient(app)` would start the app twice and share one connection pool between two loops."""

    def __init__(self, client: TestClient) -> None:
        self.client, self.cookies = client, {}

    def request(self, method: str, path: str, **more):
        mine, self.client.cookies = self.client.cookies, self.cookies
        try:
            return self.client.request(method, path, **more)
        finally:
            self.cookies, self.client.cookies = self.client.cookies, mine

    def get(self, path: str):
        return self.request("GET", path)

    def post(self, path: str, data: dict | None = None):
        return self.request("POST", path, data=data)


def sign_in(client: TestClient | Browser, name: str, password: str):
    return client.post("/login", data={"name": name, "password": password})


def people(dsn: str) -> dict[str, Colleague]:
    async def read(factory):
        async with factory() as s:
            return {c.name: c for c in (await s.scalars(select(Colleague))).all()}

    return with_db(dsn, read)


def shown_password(html: str) -> str:
    [password] = re.findall(r'<strong dir="ltr">([A-Z-]+)</strong>', html)
    return password


def test_a_colleague_is_added_corrected_and_removed(fresh_url, owner):
    added = owner.post("/colleagues", data={"name": "  Alan   Turing ", "role": "viewer"})
    assert added.status_code == 200
    alan = people(fresh_url)["Alan Turing"]
    assert f'action="/colleagues/{alan.id}"' in owner.get("/colleagues").text

    his = Browser(owner)
    assert sign_in(his, "Alan Turing", shown_password(added.text)).status_code == 303
    assert his.get("/").status_code == 200 and his.get("/colleagues").status_code == 403

    change = {"name": "Alan M. Turing", "role": "owner", "active": "1"}
    assert owner.post(f"/colleagues/{alan.id}", data=change).status_code == 303
    assert people(fresh_url)["Alan M. Turing"].role == "owner"
    assert his.get("/colleagues").status_code == 200

    again = owner.post(f"/colleagues/{alan.id}/password")
    assert his.get("/").status_code == 303  # a new password signs the old sessions out
    assert sign_in(his, "Alan M. Turing", shown_password(again.text)).status_code == 303

    assert "Alan M. Turing" in owner.get(f"/colleagues/{alan.id}/delete").text
    assert "Alan M. Turing" in people(fresh_url)  # asking is not deleting
    assert owner.post(f"/colleagues/{alan.id}/delete").status_code == 303
    assert "Alan M. Turing" not in people(fresh_url)
    assert his.get("/").status_code == 303


def test_a_colleague_turned_off_is_out_at_once_and_can_come_back(fresh_url, owner):
    password = shown_password(
        owner.post("/colleagues", data={"name": "Mary", "role": "viewer"}).text
    )
    mary = people(fresh_url)["Mary"].id
    owner.post(f"/colleagues/{mary}", data={"name": "Mary", "role": "viewer"})
    hers = Browser(owner)
    assert sign_in(hers, "Mary", password).status_code == 401
    owner.post(f"/colleagues/{mary}", data={"name": "Mary", "role": "viewer", "active": "1"})
    assert sign_in(hers, "Mary", password).status_code == 303


def test_the_last_owner_cannot_be_removed_turned_off_or_demoted(fresh_url, owner):
    ada = people(fresh_url)["Ada"].id
    for path, data in (
        (f"/colleagues/{ada}/delete", {}),
        (f"/colleagues/{ada}", {"name": "Ada", "role": "owner"}),
        (f"/colleagues/{ada}", {"name": "Ada", "role": "viewer", "active": "1"}),
    ):
        r = owner.post(path, data=data)
        assert r.status_code == 400 and 'role="alert"' in r.text
    row = people(fresh_url)["Ada"]
    assert row.active and row.role == "owner"


@pytest.mark.parametrize(
    "data",
    [
        {"name": "", "role": "viewer"},
        {"name": "x" * 81, "role": "viewer"},
        {"name": "Grace", "role": "king"},
        {"name": "Ada", "role": "viewer"},
    ],
)
def test_a_wrong_form_says_why_and_changes_nothing(fresh_url, owner, data):
    r = owner.post("/colleagues", data=data)
    assert r.status_code == 400 and 'role="alert"' in r.text
    assert set(people(fresh_url)) == {"Ada"}


def test_an_unknown_colleague_is_a_404_not_a_crash(owner):
    assert owner.get("/colleagues/999999/delete").status_code == 404
    assert owner.post("/colleagues/999999/delete").status_code == 404
    form = {"name": "X", "role": "viewer"}
    assert owner.post("/colleagues/999999", data=form).status_code == 404
