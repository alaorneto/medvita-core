"""The shared clinic of the tests: organizations A and B with the suite apps and four people each.

The core test kit has no public helper to create identities, memberships and groups outside
``build_service_scenario``. Until it has one (see AGENTS.md of the core, "skeleton/testing"), this
module uses the same core provisioning functions the kit itself uses. It lives at the root of the
repository and never ships in a package; app code and app tests use only the ``clinic`` and
``native_clients`` fixtures.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

# Load order of the suite apps: a dependency comes first. The first-party libraries (calendar,
# ledger) have no state of their own since core v0.7.0 (#792): they follow the apps that need them.
APPS = ("med_patients", "med_scheduling", "med_records", "med_finance")
APP_IDS = {
    "med_patients": "io.medvita.patients",
    "skeleton_calendar": "org.skeleton.calendar",
    "skeleton_ledger": "org.skeleton.ledger",
    "med_scheduling": "io.medvita.scheduling",
    "med_records": "io.medvita.records",
    "med_finance": "io.medvita.finance",
}
PASSWORD = "clinic-fixture-password"  # noqa: S105 - disposable identity of the test database
ROLES = ("admin", "reception", "doctor", "finance")
# The groups of the suite's access profiles (#181), by key: the organization gets them when the apps
# are activated, and the fixture only puts the people in. The doctor is a health professional and a
# physician; the administrator of the organization is also in the profile of the clinic's administrators.
PROFILES = {
    "reception": "med_patients.reception",
    "professionals": "med_patients.health_professional",
    "physicians": "med_patients.physician",
    "finance": "med_finance.finance",
    "clinic_admins": "med_patients.clinic_admin",
}
GROUP_MEMBERS = {
    "reception": ("reception",),
    "professionals": ("doctor",),
    "physicians": ("doctor",),
    "finance": ("finance",),
    "clinic_admins": ("admin",),
}
NATIVE_CLIENT_ID = "medvita-desktop"
NATIVE_REDIRECT = "http://127.0.0.1/callback"
# A loopback redirect may use any port (RFC 8252): the provider matches the registered one without it.
NATIVE_CALLBACK = "http://127.0.0.1:53682/callback"


@dataclass(frozen=True)
class Side:
    """One organization of the clinic: its people (by role) and its groups (by key, sysid)."""

    organization: Any
    admin: Any
    reception: Any
    doctor: Any
    finance: Any
    groups: dict[str, UUID] = field(default_factory=dict)

    @property
    def pk(self) -> UUID:
        return self.organization.pk


@dataclass(frozen=True)
class Clinic:
    a: Side
    b: Side
    password: str = PASSWORD

    @property
    def org_a(self) -> Any:
        return self.a.organization

    @property
    def org_b(self) -> Any:
        return self.b.organization

    def side(self, organization: Any) -> Side:
        return self.a if organization.pk == self.a.pk else self.b

    @contextmanager
    def app_disabled(self, app_label: str, organization: Any | None = None):
        """Disable ``app_label`` (and the apps that depend on it) in ``organization``, A by default; enable after.

        Since core v0.22.0 the suite is registered in the tests too (skeleton#1192): a member of the
        suite goes off only with the whole suite, and an app outside it that depends on a member
        (the reference app) goes off first and comes back after.
        """
        from skeleton.system.app_registry import dependent_app_labels
        from skeleton.system.applications import application_state
        from skeleton.testing.service_api import _set_enabled, acting_as

        side = self.side(organization or self.org_a)
        outside = []
        if app_label in APPS:
            dependents = {label for member in APPS for label in dependent_app_labels(member)} - set(APPS)
            with acting_as(side.admin, side.organization, source="test:clinic-state"):
                outside = sorted(label for label in dependents if application_state(label)["enabled"])
        with acting_as(side.admin, side.organization, source="test:clinic-disable"):
            for label in outside:
                _set_enabled(label, side.admin, enabled=False)
            _set_enabled(app_label, side.admin, enabled=False)
        try:
            yield
        finally:
            with acting_as(side.admin, side.organization, source="test:clinic-enable"):
                _set_enabled(app_label, side.admin, enabled=True)
                for label in reversed(outside):
                    _set_enabled(label, side.admin, enabled=True)

    def shared_person(self, key: str, groups: tuple[str, ...]) -> Any:
        """A new person, member of A and of B, in the same profile groups of both (``groups`` by key).

        The core's slot kit (``assert_slot_contract``) asks for one person who sees a contribution in
        A and, with a subject of B, in B: the people of each side belong to one organization only.
        """
        from skeleton.access.models import AccessGroup
        from skeleton.access.services import add_group_member
        from skeleton.testing.people import add_member, make_person
        from skeleton.testing.service_api import acting_as

        person = make_person(email=f"{key}@both.example.test")
        for side in (self.a, self.b):
            membership = add_member(organization=side.organization, user=person)
            with acting_as(side.admin, side.organization, source="fixture:clinic-groups") as admin:
                for group_key in groups:
                    group = AccessGroup.objects.get(pk=side.groups[group_key])
                    add_group_member(user=admin, data={"group": group, "membership": membership})
        return person

    def add_to_groups(self, user: Any, groups: tuple[str, ...], organization: Any | None = None) -> None:
        """Put a member of ``organization`` (A by default) in more profile groups (by key), as its administrator.

        For the tests of an app under ``tests/apps``, which reach the core only by its public surfaces.
        """
        from skeleton.access.models import AccessGroup
        from skeleton.access.services import add_group_member
        from skeleton.tenancy.models import Membership
        from skeleton.testing.service_api import acting_as

        side = self.side(organization or self.org_a)
        with acting_as(side.admin, side.organization, source="fixture:clinic-groups") as admin:
            membership = Membership.objects.get(user=user, is_active=True)
            for group_key in groups:
                group = AccessGroup.objects.get(pk=side.groups[group_key])
                add_group_member(user=admin, data={"group": group, "membership": membership})

    def caller(self, function: Any, user: Any, organization: Any | None = None):
        """A zero-argument call of ``function(actor)`` in the user's own context (for the kit's asserts)."""

        def call() -> Any:
            with self.as_user(user, organization) as actor:
                return function(actor)

        return call

    def today(self, organization: Any | None = None) -> Any:
        """Today on the clock of ``organization``'s clinic (A by default, #217): the day a page, a charge
        and a collection take, which is not ``timezone.localdate()`` of the instance (UTC) after 21h in
        São Paulo."""
        from applications.med_patients.service_api import clinic_today

        side = self.side(organization or self.org_a)
        with self.as_user(side.admin, side.organization) as actor:
            return clinic_today(actor=actor)

    def zone(self, organization: Any | None = None) -> Any:
        """The ``ZoneInfo`` of the clock of ``organization``'s clinic (A by default), the pages' zone (#217)."""
        from zoneinfo import ZoneInfo

        from applications.med_patients.service_api import clinic_timezone

        side = self.side(organization or self.org_a)
        with self.as_user(side.admin, side.organization) as actor:
            return ZoneInfo(clinic_timezone(actor=actor).name)

    @contextmanager
    def as_user(self, user: Any, organization: Any | None = None):
        """Request and tenant context of ``user`` in ``organization`` (A by default); yields the actor."""
        from skeleton.testing.service_api import acting_as

        with acting_as(user, organization or self.org_a, source="test:clinic") as actor:
            yield actor

    @contextmanager
    def as_system(self, organization: Any | None = None):
        """The context a job or an event consumer runs in (#293): no actor, the organization's tenant.

        Yields ``None``, the actor the ``allow_system`` methods take there. The core kit has no
        public helper for it; the app tests reach it only through the ``clinic`` fixture.
        """
        from skeleton.tenancy.context import system_context

        with system_context(reason="test:clinic-job", organization_id=(organization or self.org_a).pk):
            yield None


def _identity(email: str) -> Any:
    from allauth.account.models import EmailAddress

    from skeleton.accounts.services import create_identity

    user = create_identity(email=email, password=PASSWORD)
    EmailAddress.objects.create(user=user, email=email, verified=True, primary=True)
    return user


def _side(key: str, slug: str) -> Side:
    from skeleton.access.models import AccessGroup, Role
    from skeleton.access.profiles import reconcile_app_profiles
    from skeleton.access.services import add_group_member, provision_membership
    from skeleton.tenancy.context import system_context
    from skeleton.tenancy.models import Membership
    from skeleton.tenancy.services import create_organization
    from skeleton.testing.applications import activate_app
    from skeleton.testing.service_api import acting_as

    with system_context(reason="fixture:clinic-identities"):
        people = {role: _identity(f"{role}-{key}@{slug}.example.test") for role in ROLES}
    organization = create_organization(owner=people["admin"], slug=f"{slug}-{key}", name=f"Clínica {key.upper()}")
    with system_context(reason="fixture:clinic-members", organization_id=organization.pk):
        member = Role.objects.get(code="member")
        for role in ROLES[1:]:
            provision_membership(organization=organization, user=people[role], role=member)
    for label in APPS:
        activate_app(label, organization.pk)
    # activate_app writes the installation directly; the reconciliation is what an activation by
    # the organization's administrator (or the catalog sync after migrate) runs in the same step.
    reconcile_app_profiles(organization_id=organization.pk)
    groups = {}
    with acting_as(people["admin"], organization, source="fixture:clinic-groups") as admin:
        for group_key, profile_id in PROFILES.items():
            group = AccessGroup.objects.get(profile_id=profile_id)
            for role in GROUP_MEMBERS[group_key]:
                membership = Membership.objects.get(user=people[role], is_active=True)
                add_group_member(user=admin, data={"group": group, "membership": membership})
            groups[group_key] = group.pk
    return Side(organization=organization, groups=groups, **people)


def portal_scenario(clinic: Clinic, app_label: str) -> Any:
    """The core's portal scenario on the clinic's organizations, admitted by ``app_label``.

    A and B get the portal on; a new person has external access to A; A's administrator is also
    external to A (``dual``); the reception of A is a member without external access; another new
    person (``outsider``) is the one the core's kit admits to B.
    """
    from skeleton.tenancy.context import system_context
    from skeleton.testing.external import ExternalScenario, enable_portal, grant_external_access

    with system_context(reason="fixture:portal-identities"):
        external = _identity(f"external-{app_label}@portal.example.test")
        outsider = _identity(f"outsider-{app_label}@portal.example.test")
    for organization in (clinic.org_a, clinic.org_b):
        enable_portal(organization)
    grant_external_access(clinic.org_a, external, app_label=app_label)
    grant_external_access(clinic.org_a, clinic.a.admin, app_label=app_label)
    return ExternalScenario(
        clinic.org_a, clinic.org_b, clinic.a.admin, external, clinic.a.admin, outsider, member=clinic.a.reception
    )


def with_new_outsider(scenario: Any, name: str) -> Any:
    """The scenario with another outsider: the core's kit admits the outsider to B on every use."""
    from dataclasses import replace

    from skeleton.tenancy.context import system_context

    with system_context(reason="fixture:portal-outsider"):
        return replace(scenario, outsider=_identity(f"outsider-{name}@portal.example.test"))


def build_clinic(slug: str = "clinic") -> Clinic:
    """Open the suite apps for every organization and build organizations A and B."""
    from skeleton.testing.applications import open_app

    for label in APPS:
        open_app(label)
    return Clinic(a=_side("a", slug), b=_side("b", slug))


# --------------------------------------------------------------------------- native clients


@functools.cache
def oidc_signing_key() -> str:
    """One RSA key per test process for the core's OIDC provider (generating it is the slow part)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()


@dataclass
class NativeClients:
    """Access tokens of a native client, as the Medvita Desktop gets them (#61).

    Each call runs the authorization code flow with PKCE of the core's OIDC provider for a
    signed-in browser session and returns what the desktop keeps: the access token. The provider
    needs the signing key in the settings; the ``native_clients`` fixture sets it.
    """

    registered: set[str] = field(default_factory=set)
    client_id: str = NATIVE_CLIENT_ID

    def register(self, client_id: str = NATIVE_CLIENT_ID, *, scopes: tuple[str, ...] = ()) -> None:
        """Register the client once per test; ``scopes`` are the core scopes the operator allows it."""
        from skeleton.accounts.idp.clients import register_client
        from skeleton.tenancy.context import system_context

        if client_id in self.registered:
            return
        with system_context(reason="test:native-client"):
            register_client(
                client_id=client_id,
                name="Medvita Desktop",
                redirect_uris=[NATIVE_REDIRECT],
                skip_consent=True,
                scopes=list(scopes),
            )
        self.registered.add(client_id)

    def access_token(self, user: Any, *, scope: str = "openid profile email", client_id: str = NATIVE_CLIENT_ID) -> str:
        from django.test import Client
        from django.urls import reverse

        self.register(client_id)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        browser = Client()
        browser.force_login(user)
        authorized = browser.get(
            reverse("oidc-authorize"),
            {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": NATIVE_CALLBACK,
                "scope": scope,
                "state": "state-1",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        assert authorized.status_code == 302, authorized.content
        code = parse_qs(urlsplit(authorized["Location"]).query).get("code", [None])[0]
        assert code, authorized["Location"]
        tokens = Client().post(
            reverse("oidc-token"),
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": NATIVE_CALLBACK,
                "client_id": client_id,
                "code_verifier": verifier,
            },
        )
        assert tokens.status_code == 200, tokens.content
        return tokens.json()["access_token"]

    def client(self, user: Any, **keywords: Any) -> Any:
        """A ``Client`` sending only ``Authorization: Bearer <access token>`` of ``user`` (no session, CSRF on)."""
        from django.test import Client

        token = self.access_token(user, **keywords)
        return Client(enforce_csrf_checks=True, HTTP_AUTHORIZATION=f"Bearer {token}")
