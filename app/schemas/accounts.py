"""Accounts that a school or a Super Admin manages for someone else (contract §6.9, §10.14)."""

from pydantic import BaseModel

from app.models import UserStatus


class AccountStatusUpdate(BaseModel):
    status: UserStatus


class Account(BaseModel):
    """Shown once (§6.9). Never store or log it."""

    username: str
    temporary_password: str


class AccountData(BaseModel):
    account: Account
