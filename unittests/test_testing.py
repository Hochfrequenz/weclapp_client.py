from datetime import date
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from weclapp_client import (
    AuthenticationError,
    Filter,
    NotFoundError,
    OptimisticLockError,
    RateLimitError,
    ServerError,
    WeclappApiError,
    WeclappClient,
    WeclappConfig,
    WeclappConnectionError,
    WeclappValidationError,
)
from weclapp_client.models import (
    CustomAttribute,
    CustomAttributeType,
    Employee,
    EmployeeCreate,
    EmployeeUpdate,
    IdReference,
    UserCreate,
    UserStatus,
    UserUpdate,
    WorkScheduleProfileAssignment,
)
from weclapp_client.testing import BASE_URL, DEFAULT_API_TOKEN, FakeWeclapp


def _raw(fake: FakeWeclapp, method: str, path: str, **kwargs: Any) -> httpx.Response:
    """Sends a request to the fake without the client, e.g. to send payloads the client would never send."""
    with httpx.Client(transport=fake.transport, base_url=BASE_URL) as http:
        return http.request(method, path, headers={"AuthenticationToken": DEFAULT_API_TOKEN}, **kwargs)


def _new_user(email: str = "erika.musterfrau@example.com", **fields: Any) -> UserCreate:
    return UserCreate(email=email, status=UserStatus.NOT_ACTIVE, **fields)


@pytest.fixture(name="fake")
def fake_fixture() -> FakeWeclapp:
    return FakeWeclapp()


@pytest.fixture(name="client")
def client_fixture(fake: FakeWeclapp) -> WeclappClient:
    return fake.client()


# ----------------------------------------------------------------------------------------------------------------------
# creating and reading


def test_create_user_assigns_meta_properties(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = client.users.create(_new_user(first_name="Erika", last_name="Musterfrau"))

    assert user.id == "1000"
    assert user.version == "0"
    assert user.username == "erika.musterfrau@example.com"
    assert user.created_date is not None
    assert user.can_edit_dashboard is False
    assert fake.users == [user]
    assert client.users.get(user.id) == user


def test_create_employee_assigns_employee_number(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="a@example.com")
    first = client.employees.create(EmployeeCreate(user_id=user.id, birth_date=date(1950, 1, 1)))
    second_user = fake.add_user(email="b@example.com")
    second = client.employees.create(EmployeeCreate(user_id=second_user.id))

    assert first.employee_number == "1"
    assert first.birth_date == date(1950, 1, 1)
    assert second.employee_number == "2"
    assert client.employees.for_user(user.id) == first


def test_employee_entry_date_round_trip(fake: FakeWeclapp, client: WeclappClient) -> None:
    created = client.employees.create(
        EmployeeCreate(user_id=fake.add_user(email="a@example.com").id, entry_date=date(2026, 11, 1))
    )
    added = fake.add_employee(user_id=fake.add_user(email="b@example.com").id, entry_date=date(2020, 4, 1))

    assert created.entry_date == date(2026, 11, 1)
    assert client.employees.get(created.id) == created
    assert client.employees.get(added.id).entry_date == date(2020, 4, 1)
    assert [employee.entry_date for employee in fake.employees] == [date(2026, 11, 1), date(2020, 4, 1)]


def test_date_filters_match_midnight_german_time_and_utc(fake: FakeWeclapp, client: WeclappClient) -> None:
    # 1 April 2020 as stored by the user interface (midnight German time) and by version 0.1.0a1 (midnight UTC)
    for email, entry_date in [("a@example.com", 1585692000000), ("b@example.com", 1585699200000)]:
        body = {"userId": fake.add_user(email=email).id, "entryDate": entry_date}
        assert _raw(fake, "POST", "employee", json=body).status_code == 201
    day = date(2020, 4, 1)

    assert client.employees.count(Filter.eq("entryDate", day)) == 2
    assert client.employees.count(Filter.in_("entryDate", [day])) == 2
    assert client.employees.count(Filter.le("entryDate", day)) == 2
    assert client.employees.count(Filter.ge("entryDate", day)) == 2
    assert client.employees.count(Filter.ne("entryDate", day)) == 0
    assert client.employees.count(Filter.not_in("entryDate", [day])) == 0
    assert client.employees.count(Filter.lt("entryDate", day)) == 0
    assert client.employees.count(Filter.gt("entryDate", day)) == 0
    assert client.employees.count(Filter.lt("entryDate", date(2020, 4, 2))) == 2
    assert client.employees.count(Filter.gt("entryDate", date(2020, 3, 31))) == 2


def test_user_with_licenses_roles_and_typed_attributes(fake: FakeWeclapp, client: WeclappClient) -> None:
    created = client.users.create(
        _new_user(
            licenses=["WECLAPP_PROJECT"],
            user_roles=[IdReference(id="9101")],
            custom_attributes=[CustomAttribute.of_number("9003", "59"), CustomAttribute.of_selection("9002", "5")],
        )
    )

    assert client.users.get(created.id) == created
    assert created.licenses == ["WECLAPP_PROJECT"]
    assert created.user_roles == [IdReference(id="9101")]
    assert created.custom_attributes == [
        CustomAttribute.of_number("9003", 59),
        CustomAttribute.of_selection("9002", "5"),
    ]


def test_invite_user(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="a@example.com")

    assert client.users.invite(user.id) == user
    client.users.invite(user.id)

    assert fake.invitations == [user.id, user.id]
    assert [request.path for request in fake.write_requests] == [f"user/id/{user.id}/invite"] * 2


def test_invite_unknown_user_or_invalid_body(fake: FakeWeclapp, client: WeclappClient) -> None:
    with pytest.raises(NotFoundError):
        client.users.invite("999")
    user = fake.add_user(email="a@example.com")
    assert _raw(fake, "POST", f"user/id/{user.id}/invite", json=[]).status_code == 400
    assert fake.invitations == []


def test_mobile_phone_number_round_trip(fake: FakeWeclapp, client: WeclappClient) -> None:
    created = client.users.create(_new_user(mobile_phone_number="+49 151 12345678"))
    added = fake.add_user(email="b@example.com", mobile_phone_number="+49 30 1234567")

    assert created.mobile_phone_number == "+49 151 12345678"
    assert client.users.get(created.id) == created
    assert client.users.find_one(Filter.eq("mobilePhoneNumber", "+49 30 1234567")) == added
    assert [user.mobile_phone_number for user in fake.users] == ["+49 151 12345678", "+49 30 1234567"]


def test_list_definition_with_selectable_values(fake: FakeWeclapp, client: WeclappClient) -> None:
    added = fake.add_custom_attribute_definition(
        attribute_key="bundesland", attribute_type=CustomAttributeType.LIST, selectable_values=["Bayern", "Hessen"]
    )

    definition = client.custom_attribute_definitions.get(added.id)
    assert definition == added
    assert [(value.value, value.active, value.position_number) for value in definition.selectable_values] == [
        ("Bayern", True, 1),
        ("Hessen", True, 2),
    ]
    assert len({value.id for value in definition.selectable_values} | {definition.id}) == 3


def test_selected_value_must_belong_to_the_definition(fake: FakeWeclapp, client: WeclappClient) -> None:
    state = fake.add_custom_attribute_definition(
        attribute_key="bundesland", attribute_type=CustomAttributeType.LIST, selectable_values=["Bayern"]
    )
    other = fake.add_custom_attribute_definition(
        attribute_key="abteilung", attribute_type=CustomAttributeType.LIST, selectable_values=["Vertrieb"]
    )
    bavaria, sales = state.selectable_values[0].id, other.selectable_values[0].id

    user = client.users.create(_new_user(custom_attributes=[CustomAttribute.of_selection(state.id, bavaria)]))
    assert user.custom_attribute(state.id) == CustomAttribute.of_selection(state.id, bavaria)

    for value_id in [sales, "1"]:
        with pytest.raises(WeclappValidationError) as error:
            client.users.create(
                _new_user(custom_attributes=[CustomAttribute.of_selection(state.id, value_id)]), dry_run=True
            )
        assert error.value.detail == f"invalid selectable value id: {value_id}"
        assert error.value.validation_errors == ()
    update = UserUpdate(custom_attributes=[CustomAttribute.of_selection(state.id, sales)])
    with pytest.raises(WeclappValidationError):
        client.users.update(user, update)
    assert fake.users[0].custom_attribute(state.id) == CustomAttribute.of_selection(state.id, bavaria)


def test_employee_with_work_schedule_profile(fake: FakeWeclapp, client: WeclappClient) -> None:
    profile = fake.add_work_schedule_profile(name="Vollzeit 40h", weekly_work_duration_in_minutes=2400)
    assignment = WorkScheduleProfileAssignment(work_schedule_profile_id=profile.id, start_date=date(2026, 11, 1))
    created = client.employees.create(
        EmployeeCreate(user_id=fake.add_user(email="a@example.com").id, work_schedule_profile_assignments=[assignment])
    )
    added = fake.add_employee(
        user_id=fake.add_user(email="b@example.com").id, work_schedule_profile_assignments=[assignment]
    )

    assert client.work_schedule_profiles.list() == [profile] == fake.work_schedule_profiles
    stored = client.employees.get(created.id).work_schedule_profile_assignments
    assert [(item.work_schedule_profile_id, item.start_date) for item in stored] == [(profile.id, date(2026, 11, 1))]
    assert stored[0].id is not None
    assert added.work_schedule_profile_assignments[0].id not in {None, stored[0].id}


def test_current_user_is_not_part_of_users(fake: FakeWeclapp, client: WeclappClient) -> None:
    assert client.users.current().username == "api-user@example.com"
    assert fake.users == []


def test_empty_strings_are_stored_as_null(client: WeclappClient) -> None:
    user = client.users.create(_new_user(first_name="  "))
    assert user.first_name is None


def test_get_unknown_entity(client: WeclappClient) -> None:
    with pytest.raises(NotFoundError):
        client.employees.get("4711")


# ----------------------------------------------------------------------------------------------------------------------
# queries


@pytest.fixture(name="populated")
def populated_fixture(fake: FakeWeclapp) -> FakeWeclapp:
    definition = fake.add_custom_attribute_definition(attribute_key="personalnummer")
    erika = fake.add_user(
        email="erika@example.com",
        first_name="Erika",
        last_name="Musterfrau",
        custom_attributes={definition.id: "00042"},
    )
    fake.add_user(email="max@example.com", first_name="Max", last_name="Mustermann", status=UserStatus.NOT_ACTIVE)
    fake.add_user(email="john@example.com", first_name="John", last_name="Doe", title="Dr.")
    fake.add_employee(user_id=erika.id, birth_date=date(1985, 4, 12))
    return fake


def _last_names(client: WeclappClient, *filters: Filter, sort: str = "id") -> list[str | None]:
    return [user.last_name for user in client.users.list(*filters, sort=sort)]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (Filter.eq("email", "max@example.com"), ["Mustermann"]),
        (Filter.ne("lastName", "Doe"), ["Musterfrau", "Mustermann"]),
        (Filter.eq("status", UserStatus.NOT_ACTIVE), ["Mustermann"]),
        (Filter.in_("firstName", ["Erika", "John"]), ["Musterfrau", "Doe"]),
        (Filter.not_in("firstName", ["Erika", "John"]), ["Mustermann"]),
        (Filter.like("lastName", "Muster%"), ["Musterfrau", "Mustermann"]),
        (Filter.like("lastName", "muster%"), []),
        (Filter.ilike("lastName", "muster_ann"), ["Mustermann"]),
        (Filter.null("title"), ["Musterfrau", "Mustermann"]),
        (Filter.not_null("title"), ["Doe"]),
        (Filter.eq("hasEmployee", True), ["Musterfrau"]),
        (Filter.eq("hasEmployee", False), ["Mustermann", "Doe"]),
        (Filter.gt("id", 1001), ["Mustermann", "Doe"]),
        (Filter.le("id", 1002), ["Musterfrau", "Mustermann"]),
        (Filter.custom_attribute_eq("1000", "00042"), ["Musterfrau"]),
        (Filter.custom_attribute_eq("1000", "99999"), []),
    ],
)
def test_user_filters(populated: FakeWeclapp, condition: Filter, expected: list[str]) -> None:
    assert _last_names(populated.client(), condition) == expected


def test_filters_are_combined_with_and(populated: FakeWeclapp) -> None:
    client = populated.client()
    assert _last_names(client, Filter.like("lastName", "Muster%"), Filter.eq("firstName", "Max")) == ["Mustermann"]


def test_employee_filters_on_properties_of_the_user(populated: FakeWeclapp) -> None:
    client = populated.client()
    assert len(client.employees.list(Filter.eq("lastName", "Musterfrau"))) == 1
    assert len(client.employees.list(Filter.eq("fullUserName", "Erika Musterfrau"))) == 1
    assert client.employees.list(Filter.eq("email", "max@example.com")) == []
    assert len(client.employees.list(Filter.lt("birthDate", date(1990, 1, 1)))) == 1


def test_sort_and_paging(populated: FakeWeclapp) -> None:
    client = populated.client()
    assert _last_names(client, sort="-lastName") == ["Mustermann", "Musterfrau", "Doe"]
    assert _last_names(client, sort="firstName,-id") == ["Musterfrau", "Doe", "Mustermann"]
    assert [user.last_name for user in client.users.iterate(page_size=2)] == ["Musterfrau", "Mustermann", "Doe"]


def test_property_selection(populated: FakeWeclapp) -> None:
    users = populated.client().users.list(properties=["lastName"])
    assert users[0].last_name == "Musterfrau"
    assert users[0].email is None


def test_count(populated: FakeWeclapp) -> None:
    client = populated.client()
    assert client.users.count() == 3
    assert client.users.count(Filter.like("lastName", "Muster%")) == 2


def test_unknown_filters_are_ignored_like_in_weclapp(populated: FakeWeclapp) -> None:
    response = _raw(populated, "GET", "user", params={"emial-eq": "max@example.com", "lastName-between": "x"})
    assert len(response.json()["result"]) == 3


@pytest.mark.parametrize("params", [{"pageSize": "1001"}, {"page": "0"}, {"page": "x"}])
def test_invalid_paging_is_rejected(fake: FakeWeclapp, params: dict[str, str]) -> None:
    assert _raw(fake, "GET", "user", params=params).status_code == 400


def test_custom_attribute_definitions(populated: FakeWeclapp) -> None:
    definition = populated.client().custom_attribute_definitions.get_by_key(
        "personalnummer", expected_type=CustomAttributeType.STRING
    )
    assert definition == populated.custom_attribute_definitions[0]


def test_custom_attribute_definition_names_its_entity_like_weclapp(populated: FakeWeclapp) -> None:
    definition = populated.client().custom_attribute_definitions.get(populated.custom_attribute_definitions[0].id)
    assert definition.entities == ["user"]
    assert definition.attribute_entity_type is None


# ----------------------------------------------------------------------------------------------------------------------
# updates


def test_partial_update_increments_the_version(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="erika@example.com", first_name="Erika", last_name="Musterfrau")
    updated = client.users.update(user, UserUpdate(last_name="Beispiel"))

    assert updated.version == "1"
    assert updated.first_name == "Erika"
    assert updated.last_name == "Beispiel"
    assert updated.last_modified_date is not None
    assert user.last_modified_date is not None
    assert updated.last_modified_date > user.last_modified_date


def test_stale_version_raises_optimistic_lock_error(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="erika@example.com")
    client.users.update(user, UserUpdate(first_name="Erika"))
    with pytest.raises(OptimisticLockError):
        client.users.update(user, UserUpdate(first_name="Erika Maria"))


def test_partial_update_merges_custom_attributes(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="erika@example.com", custom_attributes={"9001": "00042", "9002": "Vertrieb"})
    updated = client.users.update(user, UserUpdate(custom_attributes=[CustomAttribute.of_string("9001", "00043")]))

    assert updated.custom_attribute("9001") == CustomAttribute.of_string("9001", "00043")
    assert updated.custom_attribute("9002") == CustomAttribute.of_string("9002", "Vertrieb")


def test_update_can_clear_a_value(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="erika@example.com")
    employee = fake.add_employee(user_id=user.id, birth_date=date(1985, 4, 12))
    assert client.employees.update(employee, EmployeeUpdate(birth_date=None)).birth_date is None


def _employee_with_profile(
    fake: FakeWeclapp, client: WeclappClient
) -> tuple[Employee, WorkScheduleProfileAssignment, str]:
    """an employee with one work schedule profile since 2020-04-01, the profile, and the id of a second profile"""
    full_time = fake.add_work_schedule_profile(name="Vollzeit 40h", weekly_work_duration_in_minutes=2400)
    part_time = fake.add_work_schedule_profile(name="Teilzeit 30h", weekly_work_duration_in_minutes=1800)
    assignment = WorkScheduleProfileAssignment(work_schedule_profile_id=full_time.id, start_date=date(2020, 4, 1))
    employee = client.employees.create(
        EmployeeCreate(user_id=fake.add_user(email="a@example.com").id, work_schedule_profile_assignments=[assignment])
    )
    (current,) = employee.work_schedule_profile_assignments
    return employee, current, part_time.id


def test_update_replaces_the_work_schedule_profile_assignments(fake: FakeWeclapp, client: WeclappClient) -> None:
    employee, current, part_time_id = _employee_with_profile(fake, client)
    ended = current.model_copy(update={"end_date": date(2020, 6, 30)})
    new = WorkScheduleProfileAssignment(work_schedule_profile_id=part_time_id, start_date=date(2020, 7, 1))
    changes = EmployeeUpdate(entry_date=date(2020, 4, 1), work_schedule_profile_assignments=[ended, new])

    updated = client.employees.update(employee, changes)

    kept, added = updated.work_schedule_profile_assignments
    assert (kept.id, kept.start_date, kept.end_date) == (current.id, date(2020, 4, 1), date(2020, 6, 30))
    assert (added.work_schedule_profile_id, added.start_date, added.end_date) == (part_time_id, date(2020, 7, 1), None)
    assert added.id not in {None, current.id}
    assert updated.entry_date == date(2020, 4, 1)


def test_update_drops_assignments_not_sent(fake: FakeWeclapp, client: WeclappClient) -> None:
    # like weclapp: the list is replaced, so an assignment that isn't sent is deleted
    employee, current, part_time_id = _employee_with_profile(fake, client)
    new = WorkScheduleProfileAssignment(work_schedule_profile_id=part_time_id, start_date=date(2020, 7, 1))

    updated = client.employees.update(employee, EmployeeUpdate(work_schedule_profile_assignments=[new]))

    (only,) = updated.work_schedule_profile_assignments
    assert (only.work_schedule_profile_id, only.start_date) == (part_time_id, date(2020, 7, 1))
    assert only.id != current.id


def test_complete_update_clears_properties_not_sent(fake: FakeWeclapp) -> None:
    user = fake.add_user(email="erika@example.com", first_name="Erika", last_name="Musterfrau")
    response = _raw(fake, "PUT", f"user/id/{user.id}", json={"email": "erika@example.com", "status": "ACTIVE"})

    assert response.status_code == 200
    assert "firstName" not in response.json()
    assert fake.users[0].last_name is None


def test_update_with_mismatching_id_is_rejected(fake: FakeWeclapp) -> None:
    user = fake.add_user(email="erika@example.com")
    response = _raw(fake, "PUT", f"user/id/{user.id}", params={"ignoreMissingProperties": "true"}, json={"id": "1"})
    assert response.status_code == 400


# ----------------------------------------------------------------------------------------------------------------------
# validation


@pytest.mark.parametrize(
    ("body", "location"),
    [
        ({"status": "ACTIVE"}, "email"),
        ({"email": "a@example.com"}, "status"),
        ({"email": "a@example.com", "status": "ACTIVE", "username": "a"}, "username"),
        ({"email": "a@example.com", "status": "ACTIVE", "version": "0"}, "version"),
        ({"email": "a@example.com", "status": "ACTIVE", "nickname": "a"}, "nickname"),
        ({"email": "a@example.com", "status": "RETIRED"}, "status"),
    ],
)
def test_create_user_validation(fake: FakeWeclapp, body: dict[str, str], location: str) -> None:
    response = _raw(fake, "POST", "user", json=body)
    assert response.status_code == 400
    assert location in [issue["location"] for issue in response.json()["validationErrors"]]
    assert fake.users == []


def test_invalid_json_is_rejected(fake: FakeWeclapp) -> None:
    assert _raw(fake, "POST", "user", content=b"{not json").status_code == 400
    assert _raw(fake, "POST", "user", json=["a list"]).status_code == 400
    user = fake.add_user(email="a@example.com")
    assert _raw(fake, "PUT", f"user/id/{user.id}", json=["a list"]).status_code == 400


def test_duplicate_email_is_accepted(fake: FakeWeclapp, client: WeclappClient) -> None:
    first = fake.add_user(email="erika@example.com")
    second = client.users.create(_new_user("erika@example.com"))

    assert second.id != first.id
    assert len(client.users.list(Filter.eq("email", "erika@example.com"))) == 2


def test_employee_needs_an_existing_user(client: WeclappClient) -> None:
    with pytest.raises(WeclappValidationError) as error_info:
        client.employees.create(EmployeeCreate(user_id="4711"))
    assert error_info.value.validation_errors[0].location == "userId"


def test_user_can_have_only_one_employee(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="a@example.com")
    client.employees.create(EmployeeCreate(user_id=user.id))
    with pytest.raises(WeclappValidationError) as error_info:
        client.employees.create(EmployeeCreate(user_id=user.id))
    assert error_info.value.validation_errors[0].type == "consistency"


def test_unknown_work_schedule_profile_is_rejected(fake: FakeWeclapp, client: WeclappClient) -> None:
    assignment = WorkScheduleProfileAssignment(work_schedule_profile_id="4711", start_date=date(2026, 11, 1))
    with pytest.raises(WeclappValidationError) as error_info:
        client.employees.create(
            EmployeeCreate(
                user_id=fake.add_user(email="a@example.com").id, work_schedule_profile_assignments=[assignment]
            )
        )
    issue = error_info.value.validation_errors[0]
    assert (issue.location, issue.type) == ("workScheduleProfileAssignments[0].workScheduleProfileId", "reference")


def test_custom_attribute_definitions_are_read_only_via_api(fake: FakeWeclapp) -> None:
    response = _raw(fake, "POST", "customAttributeDefinition", json={"attributeKey": "x", "attributeType": "STRING"})
    assert response.status_code == 405


def test_work_schedule_profiles_are_read_only_via_api(fake: FakeWeclapp) -> None:
    assert _raw(fake, "POST", "workScheduleProfile", json={"name": "x", "type": "USER"}).status_code == 405


def test_start_date_must_be_midnight_german_time(fake: FakeWeclapp) -> None:
    profile = fake.add_work_schedule_profile(name="Vollzeit 40h")
    midnight_utc = 1_793_491_200_000  # 2026-11-01T00:00:00Z, i.e. 01:00 German time
    assignment = {"workScheduleProfileId": profile.id, "startDate": midnight_utc}
    body = {"userId": fake.add_user(email="a@example.com").id, "workScheduleProfileAssignments": [assignment]}

    response = _raw(fake, "POST", "employee", json=body)

    assert response.status_code == 400
    assert "start of the day" in response.text


def test_end_date_must_be_the_end_of_the_day_german_time(fake: FakeWeclapp) -> None:
    profile = fake.add_work_schedule_profile(name="Vollzeit 40h")
    start = 1_585_692_000_000  # 2020-04-01, midnight German time
    midnight = 1_593_468_000_000  # 2020-06-30, midnight German time
    assignment = {"workScheduleProfileId": profile.id, "startDate": start, "endDate": midnight}
    body = {"userId": fake.add_user(email="a@example.com").id, "workScheduleProfileAssignments": [assignment]}

    response = _raw(fake, "POST", "employee", json=body)

    assert response.status_code == 400
    assert "workScheduleProfileAssignments[0].endDate" in response.text
    assert "end of the day" in response.text


def test_unknown_resource(fake: FakeWeclapp) -> None:
    assert _raw(fake, "GET", "party").status_code == 404


def test_requests_to_other_hosts_are_not_routed(fake: FakeWeclapp) -> None:
    with httpx.Client(transport=fake.transport) as http:
        response = http.get("https://other.example.test/webapp/api/v2/user", headers={"AuthenticationToken": "x"})
    assert response.status_code == 401
    with httpx.Client(transport=fake.transport) as http:
        response = http.get(
            "https://other.example.test/webapp/api/v2/user", headers={"AuthenticationToken": DEFAULT_API_TOKEN}
        )
    assert response.status_code == 404


def test_wrong_token_is_rejected(fake: FakeWeclapp) -> None:
    config = WeclappConfig(base_url=BASE_URL, api_token=SecretStr("wrong-token"))
    with WeclappClient(config, http_client=httpx.Client(transport=fake.transport)) as client:
        with pytest.raises(AuthenticationError):
            client.users.current()


# ----------------------------------------------------------------------------------------------------------------------
# dry run


def test_dry_run_create_stores_nothing(fake: FakeWeclapp, client: WeclappClient) -> None:
    assert client.users.create(_new_user(), dry_run=True) is None
    assert fake.users == []
    assert fake.write_requests == []

    body = {"email": "a@example.com", "status": "ACTIVE"}
    response = _raw(fake, "POST", "user", params={"dryRun": "true"}, json=body)
    assert response.status_code == 200
    assert "id" not in response.json()


def test_dry_run_still_validates(client: WeclappClient) -> None:
    with pytest.raises(WeclappValidationError):
        client.employees.create(EmployeeCreate(user_id="4711"), dry_run=True)


def test_dry_run_update_changes_nothing(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="a@example.com", first_name="Erika")
    assert client.users.update(user, UserUpdate(first_name="Max"), dry_run=True) is None
    assert fake.users == [user]


# ----------------------------------------------------------------------------------------------------------------------
# recorded requests and injected failures


def test_requests_are_recorded(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = client.users.create(_new_user())
    client.users.list()
    client.users.update(user, UserUpdate(first_name="Erika"), dry_run=True)

    assert [(request.method, request.path) for request in fake.requests] == [
        ("POST", "user"),
        ("GET", "user"),
        ("PUT", f"user/id/{user.id}"),
    ]
    assert [request.method for request in fake.write_requests] == ["POST"]
    assert fake.write_requests[0].body == {
        "email": "erika.musterfrau@example.com",
        "status": "NOT_ACTIVE",
        "canEditDashboard": False,
    }
    fake.clear_requests()
    assert fake.requests == []


def test_injected_429_is_retried(fake: FakeWeclapp, client: WeclappClient) -> None:
    fake.fail_next(429, times=2)
    assert client.users.list() == []
    assert len(fake.requests) == 3


def test_injected_429_until_retries_are_exhausted(fake: FakeWeclapp) -> None:
    fake.fail_next(429, times=3)
    with pytest.raises(RateLimitError):
        fake.client(max_retries=2).users.list()


def test_injected_failure_matches_method_and_path(fake: FakeWeclapp, client: WeclappClient) -> None:
    user = fake.add_user(email="a@example.com")
    fake.fail_next(503, method="POST", path="employee")
    assert client.users.list() != []
    with pytest.raises(ServerError):
        client.employees.create(EmployeeCreate(user_id=user.id))
    assert fake.employees == []
    client.employees.create(EmployeeCreate(user_id=user.id))
    assert len(fake.employees) == 1


def test_injected_exception(fake: FakeWeclapp, client: WeclappClient) -> None:
    fake.fail_next(exception=httpx.ReadTimeout("timeout"), method="POST")
    with pytest.raises(WeclappConnectionError):
        client.users.create(_new_user())
    assert fake.users == []


def test_injected_client_error(fake: FakeWeclapp, client: WeclappClient) -> None:
    fake.fail_next(418)
    with pytest.raises(WeclappApiError) as error_info:
        client.users.list()
    assert error_info.value.status_code == 418


# ----------------------------------------------------------------------------------------------------------------------
# a synchronisation run as the sync repository would implement it


def _upsert(client: WeclappClient, personnel_number: str, first_name: str, birth_date: date) -> None:
    definition = client.custom_attribute_definitions.get_by_key("personalnummer")
    user = client.users.find_one(Filter.custom_attribute_eq(definition.id, personnel_number))
    if user is None:
        user = client.users.create(
            UserCreate(
                email=f"{personnel_number}@example.com",
                first_name=first_name,
                last_name="Musterfrau",
                status=UserStatus.NOT_ACTIVE,
                custom_attributes=[CustomAttribute.of_string(definition.id, personnel_number)],
            )
        )
    elif user.first_name != first_name:
        user = client.users.update(user, UserUpdate(first_name=first_name))
    employee = client.employees.for_user(user.id)
    if employee is None:
        client.employees.create(EmployeeCreate(user_id=user.id, birth_date=birth_date))
    elif employee.birth_date != birth_date:
        client.employees.update(employee, EmployeeUpdate(birth_date=birth_date))


def test_synchronisation_scenario(fake: FakeWeclapp, client: WeclappClient) -> None:
    fake.add_custom_attribute_definition(attribute_key="personalnummer")

    _upsert(client, "00042", "Erika", date(1985, 4, 12))
    assert [(user.first_name, user.status) for user in fake.users] == [("Erika", UserStatus.NOT_ACTIVE)]
    assert [employee.birth_date for employee in fake.employees] == [date(1985, 4, 12)]

    fake.clear_requests()
    _upsert(client, "00042", "Erika", date(1985, 4, 12))
    assert fake.write_requests == []

    _upsert(client, "00042", "Erika Maria", date(1985, 4, 13))
    assert [request.path.split("/")[0] for request in fake.write_requests] == ["user", "employee"]
    assert fake.users[0].first_name == "Erika Maria"
    assert fake.employees[0].birth_date == date(1985, 4, 13)
