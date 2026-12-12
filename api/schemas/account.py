import datetime
from typing import Literal

from ninja import Schema

from api.schemas.auth import ActiveDivisionRef


class SubscriptionRef(Schema):
    ladder_id: int
    season_name: str
    year: int
    season_round: int
    division: int
    subscribed_at: datetime.date


class AccountOut(Schema):
    email: str
    player_id: int | None
    player_slug: str | None = None
    player_name: str | None
    current_season_name: str | None
    current_division: ActiveDivisionRef | None
    latest_division: ActiveDivisionRef | None
    whatsapp_invite_url: str | None = None
    subscriptions: list[SubscriptionRef]
    active_device_count: int


class UpdateEmailIn(Schema):
    email: str


class ChangePasswordIn(Schema):
    old_password: str
    new_password: str


class DeviceTokenIn(Schema):
    expo_push_token: str
    platform: Literal["ios", "android", "web"]


class DeviceTokenDeleteIn(Schema):
    expo_push_token: str


class DeviceTestPushIn(Schema):
    expo_push_token: str | None = None


class AccountDeletionRequestIn(Schema):
    email: str = ""
    full_name: str = ""
    reason: str = ""
    confirm: bool = False
    website: str = ""


class AccountDeletionStatusOut(Schema):
    has_pending_request: bool
    request_id: int | None = None
    requested_at: datetime.datetime | None = None
