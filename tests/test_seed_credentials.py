import pytest
from django.contrib.auth.models import User

from apps.tenders.management.commands.seed_demo import Command

pytestmark = pytest.mark.django_db


def test_new_account_gets_a_generated_password():
    user, password = Command._ensure_user("fresh", "", is_staff=False)
    assert password, "a password must be generated for a new account"
    assert len(password) >= 12
    assert user.check_password(password)


def test_explicit_password_is_applied():
    user, password = Command._ensure_user("chosen", "s3cret-from-env", is_staff=False)
    assert password == "s3cret-from-env"
    assert user.check_password("s3cret-from-env")


def test_existing_account_password_is_left_alone():
    existing = User.objects.create_user("already", password="original")

    user, password = Command._ensure_user("already", "", is_staff=False)

    assert user.pk == existing.pk
    assert password is None, "nothing was set, so nothing may be reported"
    user.refresh_from_db()
    assert user.check_password("original")


def test_existing_account_is_reset_when_password_given():
    User.objects.create_user("resettable", password="original")

    user, password = Command._ensure_user("resettable", "brand-new", is_staff=False)

    assert password == "brand-new"
    assert user.check_password("brand-new")


def test_generated_passwords_are_unique():
    _, first = Command._ensure_user("one", "", is_staff=False)
    _, second = Command._ensure_user("two", "", is_staff=False)
    assert first != second
