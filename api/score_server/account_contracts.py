"""Account contracts matching Cards Private v1."""

from dataclasses import dataclass
from typing import Iterable, Optional


ACCOUNT_CONTRACT_VERSION = 1


@dataclass(frozen=True)
class AccountIdentity:
    id: int
    username: str
    profile_icon: str
    email_verified: bool


@dataclass(frozen=True)
class AccountSession:
    csrf_token: str


class AccountsUnavailable(RuntimeError):
    """Raised when the shared accounts service cannot complete validation."""


class LocalNullAccounts:
    """Standalone development adapter when REQUIRE_ACCOUNTS=0."""

    remote = False

    def cookie_user(self) -> Optional[AccountIdentity]:
        return None

    def session(self) -> Optional[AccountSession]:
        return None

    def valid_origin(self) -> bool:
        return True

    def valid_csrf(self) -> bool:
        return True

    def public_profiles(self, user_ids: Iterable[int]) -> dict[int, AccountIdentity]:
        return {}

    def refresh(self) -> None:
        return None
