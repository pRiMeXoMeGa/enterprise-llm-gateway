"""Step 1.12: what the website needs to know before and after sign-in."""

from pathlib import Path

import pytest

from conftest import Client, Services, new_org, signed_in_member, user_id_of

pytestmark = pytest.mark.services


def make_platform_owner(services: Services, database: tuple[str, Path], email: str) -> None:
    with services.connect(database[0]) as c:
        c.execute("insert into identity.platform_owners (user_id) values (%s)", [user_id_of(services, database, email)])


def test_the_sign_in_page_learns_the_region_and_the_ways_to_sign_in(control: Client) -> None:
    assert control().get("/api/v1/auth/methods").json() == {"microsoft": False, "email": True, "region": "uae"}


def test_the_website_learns_who_is_a_platform_owner(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    member, _ = signed_in_member(control, services, database, org, "analyst")
    me = member.get("/api/v1/me").json()
    assert me["platform_owner"] is False
    assert me["region_setup_finished"] is None  # only platform owners learn how far the region's setup is
    owner, email = signed_in_member(control, services, database, org, "analyst")
    make_platform_owner(services, database, email)
    assert owner.get("/api/v1/me").json()["platform_owner"] is True


def test_only_administrators_see_which_stand_ins_are_in_use(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    stranger = control()
    assert stranger.get("/api/v1/stand-ins").status_code == 401
    org = new_org(services, database)
    analyst, _ = signed_in_member(control, services, database, org, "analyst")
    r = analyst.get("/api/v1/stand-ins")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "not_allowed")
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    shown = admin.get("/api/v1/stand-ins")
    assert shown.json() == {"stand_ins": ["local_mailbox", "local_secret_store"]}  # names, never an address
    assert "mailpit" not in shown.text
    owner, email = signed_in_member(control, services, database, org, "analyst")
    make_platform_owner(services, database, email)
    assert owner.get("/api/v1/stand-ins").status_code == 200


def test_an_admin_of_a_suspended_organization_is_no_administrator_any_more(
    control: Client, services: Services, database: tuple[str, Path]
) -> None:
    org = new_org(services, database)
    admin, _ = signed_in_member(control, services, database, org, "organization_admin")
    with services.connect(database[0]) as c:
        c.execute("update tenancy.organizations set status = 'suspended' where id = %s", [org])
    assert admin.get("/api/v1/stand-ins").status_code == 403


@pytest.mark.parametrize("how", ["membership suspended", "role ran out", "role for one project only"])
def test_only_a_current_organization_wide_admin_role_counts(
    control: Client, services: Services, database: tuple[str, Path], how: str
) -> None:
    org = new_org(services, database)
    admin, email = signed_in_member(control, services, database, org, "organization_admin")
    assert admin.get("/api/v1/stand-ins").status_code == 200
    user = user_id_of(services, database, email)
    with services.connect(database[0]) as c:
        if how == "membership suspended":
            c.execute(
                "update tenancy.organization_members set status = 'suspended'"
                " where organization_id = %s and user_id = %s",
                [org, user],
            )
        elif how == "role ran out":
            c.execute(
                "update tenancy.role_assignments set expires_at = now() - interval '1 second'"
                " where organization_id = %s and user_id = %s",
                [org, user],
            )
        else:
            project = c.execute(
                "insert into tenancy.projects (organization_id, name, owner_id) values (%s, 'Made-up project', %s)"
                " returning id",
                [org, user],
            ).fetchone()
            assert project is not None
            c.execute(
                "update tenancy.role_assignments set project_id = %s where organization_id = %s and user_id = %s",
                [project[0], org, user],
            )
    assert admin.get("/api/v1/stand-ins").status_code == 403
