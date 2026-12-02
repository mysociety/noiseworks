from datetime import timedelta
from functools import partial
from http import HTTPStatus

import pytest
from django.contrib.gis.geos import Point
from pytest_django.asserts import assertContains, assertNotContains

from accounts.models import User

from ..models import Action, ActionType, Case, Complaint

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_user(db):
    return User.objects.create(is_staff=True, username="staffuser1")


@pytest.fixture
def normal_user(db):
    return User.objects.create(
        username="normal@example.org",
        email="normal@example.org",
        email_verified=True,
        phone="+447900000000",
        first_name="Normal",
        last_name="User",
        best_time=["weekends"],
        best_method="phone",
    )


@pytest.fixture
def case_1(db, staff_user, normal_user):
    return Case.objects.create(
        kind="other",
        kind_other="Fireworks",
        location_cache="123 High Street, Place",
        estate="?",
        assigned=staff_user,
        created_by=normal_user,
        ward="GSS1",
    )


@pytest.fixture
def case_2(db, staff_user, normal_user):
    return Case.objects.create(
        kind="other",
        kind_other="Fireworks",
        location_cache="123 High Street, Place",
        estate="?",
        assigned=staff_user,
        created_by=normal_user,
        ward="GSS1",
    )


@pytest.fixture
def case_location(db):
    return Case.objects.create(
        kind="diy",
        point=Point(470267, 122766),
        radius=100,
        location_cache="Location",
        estate="?",
    )


@pytest.fixture
def action_type(db):
    ActionType.objects.create(name="An action type", common=True),


def _check_display_order(response, cases):
    case_links = [f"/cases/{case.id}" for case in cases]
    response_text = response.content.decode(response.charset)
    highest_first_occurrence = 0
    for case_link in case_links:
        first_occurrence = response_text.find(case_link)
        assert first_occurrence != -1, f"{case_link} not found"
        assert (
            first_occurrence > highest_first_occurrence
        ), f"{case_link} found earlier than expected"
        highest_first_occurrence = first_occurrence


def test_list(admin_client, case_1):
    response = admin_client.get("/cases")
    assertContains(response, "Cases")


def test_assigned_filter(admin_client, admin_user, case_1, case_location):
    response = admin_client.get("/cases?assigned=others")
    assertContains(response, f"/cases/{case_1.id}")
    case_1.assigned = admin_user
    case_1.save()
    response = admin_client.get("/cases?assigned=me")
    assertContains(response, f"/cases/{case_1.id}")
    response = admin_client.get(f"/cases?assigned={admin_user.id}")
    assertContains(response, f"/cases/{case_1.id}")
    case_1.assigned = None
    case_1.save()
    response = admin_client.get("/cases?assigned=none")
    assertContains(response, f"/cases/{case_1.id}")


def test_assigned_filter_not_assigned_anything(
    admin_client, admin_user, case_1, case_location
):
    response = admin_client.get(f"/cases?assigned={case_1.created_by.id}")
    assertNotContains(response, f"/cases/{case_1.id}")


def test_ward_filter(admin_client, admin_user, case_1):
    admin_user.wards = ["GSS3"]
    admin_user.save()
    response = admin_client.get(
        "/cases?" + "&".join(f"ward={ward}" for ward in admin_user.wards)
    )
    assertNotContains(response, f"/cases/{case_1.id}")
    admin_user.wards = ["GSS2", case_1.ward]
    admin_user.save()
    response = admin_client.get(
        "/cases?" + "&".join(f"ward={ward}" for ward in admin_user.wards)
    )
    assertContains(response, f"/cases/{case_1.id}")


def test_ward_group_filter(admin_client, admin_user, case_1):
    response = admin_client.get("/cases?ward=South")
    assertNotContains(response, f"/cases/{case_1.id}")
    response = admin_client.get("/cases?ward=North")
    assertContains(response, f"/cases/{case_1.id}")


def test_search(admin_client, case_1):
    resp = admin_client.get("/cases?search=fireworks&ajax=1")
    assertContains(resp, "Fireworks")
    resp = admin_client.get(f"/cases?search={case_1.id}")
    assertContains(resp, "Fireworks")


def test_search_multiple_spaces(admin_client, case_1):
    resp = admin_client.get("/cases?search=123+high+street")
    assertContains(resp, "Fireworks")


def test_search_phone(admin_client, case_1):
    Complaint.objects.create(
        case=case_1, complainant=case_1.created_by, happening_now=True
    )
    resp = admin_client.get("/cases?search=07900000000")
    assertContains(resp, "Fireworks")


def test_search_name(admin_client, case_1):
    Complaint.objects.create(
        case=case_1, complainant=case_1.created_by, happening_now=True
    )
    resp = admin_client.get("/cases?search=Normal+User")
    assertContains(resp, "Fireworks")


def test_search_merged_case(admin_client):
    c1 = Case.objects.create(
        kind="diy",
        ward="GSS1",
        location_cache="Combined case",
        estate="?",
        point=Point(470267, 122766),
    )
    c2 = Case.objects.create(
        kind="diy",
        ward="GSS1",
        location_cache="Merged case",
        estate="?",
        point=Point(470267, 122766),
    )
    c2.merge_into(c1)
    c2.save()
    resp = admin_client.get(f"/cases?search={c2.id}")
    assertContains(resp, "Merged case")


def test_user_ward_js_array(admin_client):
    resp = admin_client.get("/cases")
    assertContains(resp, "nw.user_wards = []")


def test_closed_cases(admin_client):
    open_case = Case.objects.create(
        closed=False,
    )
    closed_case = Case.objects.create(
        closed=True,
    )
    merged_into_closed_case = Case.objects.create(
        closed=False,
    )
    merged_into_closed_case.merge_into(closed_case)
    merged_into_closed_case.save()

    response = admin_client.get("/cases")
    assertContains(response, f"/cases/{open_case.id}")
    assertNotContains(response, f"/cases/{closed_case.id}")
    assertNotContains(response, f"/cases/{merged_into_closed_case.id}")

    response = admin_client.get("/cases?closed=none")
    assertContains(response, f"/cases/{open_case.id}")
    assertNotContains(response, f"/cases/{closed_case.id}")
    assertNotContains(response, f"/cases/{merged_into_closed_case.id}")

    response = admin_client.get("/cases?closed=include")
    assertContains(response, f"/cases/{open_case.id}")
    assertContains(response, f"/cases/{closed_case.id}")
    assertContains(response, f"/cases/{merged_into_closed_case.id}")

    response = admin_client.get("/cases?closed=only")
    assertNotContains(response, f"/cases/{open_case.id}")
    assertContains(response, f"/cases/{closed_case.id}")
    assertContains(response, f"/cases/{merged_into_closed_case.id}")


def test_priority_only_cases(admin_client, case_1, case_2):
    case_1.priority = True
    case_1.save()

    case_2.priority = False
    case_2.save()

    response = admin_client.get("/cases")
    assertContains(response, f"/cases/{case_1.id}")
    assertContains(response, f"/cases/{case_2.id}")

    response = admin_client.get("/cases?priority_only=on")
    assertContains(response, f"/cases/{case_1.id}")
    assertNotContains(response, f"/cases/{case_2.id}")


def _test_last_update_complaint_filter_includes_case(admin_client, case, expected):
    response = admin_client.get("/cases?last_update_was_complaint=on")
    url = f"/cases/{case.id}"
    if expected:
        assertContains(response, url)
    else:
        assertNotContains(response, url)


def test_last_update_was_complaint(admin_client, case_1, action_type):
    includes_case = partial(
        _test_last_update_complaint_filter_includes_case, admin_client, case_1
    )
    includes_case(False)

    action_1 = Action.objects.create(
        case=case_1,
        type=action_type,
    )
    includes_case(False)

    complaint_1 = Complaint.objects.create(
        case=case_1,
        happening_now=True,
    )
    includes_case(True)

    action_1.notes = "Arbitrary update."
    action_1.save()
    includes_case(True)

    Action.objects.create(
        case=case_1,
        type=action_type,
    )
    includes_case(False)

    complaint_1.description = "Arbitrary update."
    complaint_1.save()
    includes_case(False)

    Complaint.objects.create(
        case=case_1,
        happening_now=True,
    )
    includes_case(True)

    action_2 = Action.objects.create(
        case=case_1, type=action_type, time=case_1.modified - timedelta(minutes=1)
    )
    includes_case(True)

    action_2.time = case_1.modified + timedelta(minutes=1)
    action_2.save()
    includes_case(False)


def test_following_filter(client, staff_user, case_1):
    client.force_login(staff_user)

    response = client.get("/cases?followed_by_me=on")
    assert response.status_code == HTTPStatus.OK
    assertNotContains(response, f"/cases/{case_1.id}")

    case_1.followers.add(staff_user)
    response = client.get("/cases?followed_by_me=on")
    assert response.status_code == HTTPStatus.OK
    assertContains(response, f"/cases/{case_1.id}")


def test_complaints_filter(admin_client, case_1, case_2):
    for _ in range(3):
        Complaint.objects.create(
            case=case_1, complainant=case_1.created_by, happening_now=True
        )
    for _ in range(2):
        Complaint.objects.create(
            case=case_2, complainant=case_1.created_by, happening_now=True
        )

    response = admin_client.get("/cases?complaints=highest")
    assert response.status_code == HTTPStatus.OK
    _check_display_order(response, [case_1, case_2])

    response = admin_client.get("/cases?complaints=lowest")
    assert response.status_code == HTTPStatus.OK
    _check_display_order(response, [case_2, case_1])


@pytest.fixture
def search_cases(db, action_types):
    """One case per searchable location, each containing a unique term, plus a
    busy case with many related rows to check results aren't duplicated."""
    complainant = User.objects.create(
        username="c",
        first_name="Ada",
        last_name="Complainer",
        address="1 Quietly Road",
        email="ada@example.org",
        phone="+447900111222",
    )
    perpetrator = User.objects.create(
        username="p",
        first_name="Bob",
        last_name="Loudmouth",
        address="2 Racket Lane",
        email="bob@example.net",
        phone="+447900333444",
    )
    cases = {}

    cases["complainant"] = Case.objects.create(kind="diy")
    Complaint.objects.create(
        case=cases["complainant"], complainant=complainant, happening_now=True
    )

    cases["perpetrator"] = Case.objects.create(kind="diy")
    cases["perpetrator"].perpetrators.add(perpetrator)

    cases["action"] = Case.objects.create(kind="diy")
    Action.objects.create(
        case=cases["action"], type=action_types[0], notes="heard thumping bass"
    )

    cases["complaint"] = Case.objects.create(kind="diy")
    Complaint.objects.create(
        case=cases["complaint"],
        happening_now=True,
        rooms="conservatory",
        description="constant drilling",
        effect="cannot sleep",
    )

    cases["case"] = Case.objects.create(
        kind="other", kind_other="bagpipes", location_cache="Echo Street", uprn="98765"
    )

    busy = Case.objects.create(kind="diy", location_cache="Busy Place")
    for _ in range(3):
        Complaint.objects.create(case=busy, complainant=complainant, happening_now=True)
    busy.perpetrators.add(perpetrator, complainant)
    for _ in range(4):
        Action.objects.create(case=busy, type=action_types[0], notes="Busy note")
    cases["busy"] = busy

    return cases


def _search(value):
    from ..filters import CaseFilter

    # search_filter doesn't use the filterset instance, hence 'None' is ok for self.
    qs = CaseFilter.search_filter(None, Case.objects.all(), "search", value)
    return list(qs.values_list("id", flat=True))


@pytest.mark.parametrize(
    "term,expected",
    [
        ("ada", ["complainant", "busy"]),
        ("complainer", ["complainant", "busy"]),
        ("quietly", ["complainant", "busy"]),
        ("example.org", ["complainant", "busy"]),
        ("07900111222", ["complainant", "busy"]),
        ("Ada Complainer", ["complainant", "busy"]),
        ("bob", ["perpetrator", "busy"]),
        ("loudmouth", ["perpetrator", "busy"]),
        ("racket", ["perpetrator", "busy"]),
        ("example.net", ["perpetrator", "busy"]),
        ("07900333444", ["perpetrator", "busy"]),
        ("Bob Loudmouth", ["perpetrator", "busy"]),
        ("Ada Loudmouth", []),
        ("thumping", ["action"]),
        ("conservatory", ["complaint"]),
        ("drilling", ["complaint"]),
        ("cannot sleep", ["complaint"]),
        ("bagpipes", ["case"]),
        ("echo street", ["case"]),
        ("98765", ["case"]),
        ("busy", ["busy"]),
        ("nothing matches this", []),
    ],
)
def test_search_locations(search_cases, term, expected):
    ids = _search(term)
    assert len(ids) == len(set(ids)), "no duplicate cases returned"
    assert sorted(ids) == sorted(search_cases[name].id for name in expected)


def test_search_by_id(search_cases):
    case = search_cases["action"]
    assert _search(str(case.id)) == [case.id]
