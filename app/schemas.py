"""Request bodies (Pydantic validates them before any code runs)."""
from decimal import Decimal
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

NO_CONTROL = r"^[^\x00-\x1f\x7f]+$"
Email = Annotated[str, StringConstraints(strip_whitespace=True, to_lower=True, max_length=120,
                                         pattern=r"^[^\s@\x00-\x1f\x7f]+@[^\s@\x00-\x1f\x7f]+\.[^\s@\x00-\x1f\x7f]+$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100, pattern=NO_CONTROL)]
City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50, pattern=NO_CONTROL)]
Device = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30, pattern=NO_CONTROL)]


def _strong(password: str) -> str:
    if len(password.encode()) > 72:                 # bcrypt ignores everything after 72 bytes
        raise ValueError("Password is too long (72 bytes at most)")
    if "\x00" in password or not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        raise ValueError("Password needs at least one letter and one digit")
    return password


NewPassword = Annotated[str, Field(min_length=8, max_length=72), AfterValidator(_strong)]


class LoginIn(BaseModel):
    email: Email
    password: str = Field(min_length=1, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: NewPassword


class CustomerIn(BaseModel):
    full_name: Name
    email: Email
    password: NewPassword
    opening_balance: Decimal = Field(default=Decimal(0), ge=0, max_digits=14, decimal_places=2)


class PasswordResetIn(BaseModel):
    password: NewPassword


class AccountStatusIn(BaseModel):
    status: Literal["active", "frozen"]


class TransferIn(BaseModel):
    from_account: int
    to_account: int
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    city: City                    # required: rule R3 compares them with the account's history
    device_id: Device


class AlertStatusIn(BaseModel):
    status: Literal["reviewing", "confirmed", "dismissed"]


class RuleUpdateIn(BaseModel):
    threshold: Optional[Decimal] = Field(default=None, gt=0)
    is_active: Optional[bool] = None
