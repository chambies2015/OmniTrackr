"""The 2027 hosting calendar (Dec 2026): a year of hosting drawn as 365 days, filled in as Ko-fi money comes in.

How the money becomes days
--------------------------
A year of hosting costs ``monthly bill x 12`` (``KOFI_MONTHLY_COSTS``, or ``KOFI_MONTHLY_GOAL`` when the costs
aren't listed), so one day costs that over 365. Every Ko-fi payment received from ``COUNT_FROM`` until the
year ends counts, except Ko-fi tests and payments the owner set aside. Payments are grouped by who gets the
credit:

* a payment linked to a member (and not a gift) belongs to that member. Their total buys
  ``floor(total / day cost)`` days, so two $3 coffees make more days than two separate roundings would;
* everything else (gifts, payments nobody has linked yet) goes in one shared pot, drawn as "A supporter".

A member can pick which of their days they want, for a birthday or a release day. Picks are the only thing
stored (``HostingDay``). Days nobody picked are placed on the earliest free days when the calendar is drawn,
in the order the money arrived, so a member who never picks loses nothing and a picked day never moves.

Nothing here changes perks, linking or the monthly goal meter. It's a different way of drawing the same
payments.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, not_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, supporters

YEAR = 2027
FIRST_DAY = date(YEAR, 1, 1)
LAST_DAY = date(YEAR, 12, 31)
DAYS_IN_YEAR = (LAST_DAY - FIRST_DAY).days + 1
# Money from the start of December 2026 goes to 2027. Dan paid every bill before that himself.
COUNT_FROM = datetime(2026, 12, 1)
COUNT_UNTIL = datetime(YEAR + 1, 1, 1)
PATH = f"/supporters/{YEAR}"
# Picks close when the year is over; the calendar stays up as a record.
PICKS_CLOSE = datetime(YEAR + 1, 1, 1)
EPSILON = 1e-9


class PickError(Exception):
    """``code`` names the problem for the page's notice: closed, bad, none, full, mine or taken."""

    def __init__(self, status: int, code: str, detail: str):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def monthly_bill() -> Optional[float]:
    total = sum(item["amount"] for item in supporters.monthly_costs())
    if total > 0:
        return round(total, 2)
    return supporters.monthly_goal()


def year_cost() -> Optional[float]:
    bill = monthly_bill()
    return round(bill * 12, 2) if bill else None


def day_cost() -> Optional[float]:
    cost = year_cost()
    return cost / DAYS_IN_YEAR if cost else None


def days_for(amount: float, cost: Optional[float] = None) -> int:
    cost = cost if cost is not None else day_cost()
    if not cost or amount <= 0:
        return 0
    return int(math.floor(amount / cost + EPSILON))


def coffee_days(cost: Optional[float] = None) -> float:
    cost = cost if cost is not None else day_cost()
    return 3 / cost if cost else 0.0


def coffee_words(cost: Optional[float] = None) -> str:
    """What a $3 coffee buys on the calendar, in words: "a day", "almost two days", "three days"."""
    days = coffee_days(cost)
    if days <= 0:
        return ""
    if days < 1:
        return f"about {max(1, round(days * 24))} hours"
    whole = int(math.floor(days + EPSILON))
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}
    if days - whole >= 0.6 and whole + 1 in words:
        return f"almost {words[whole + 1]} days"
    if whole == 1:
        return "a day and a bit" if days - whole >= 0.25 else "a day"
    return f"{words.get(whole, str(whole))} days"


def in_year(value: date) -> bool:
    return FIRST_DAY <= value <= LAST_DAY


def parse_day(text: str) -> Optional[date]:
    try:
        value = date.fromisoformat((text or "").strip()[:10])
    except ValueError:
        return None
    return value if in_year(value) else None


# ---------------------------------------------------------------- money

def _payments(db: Session) -> list:
    payment = models.KofiPayment
    return (db.query(payment.id, payment.amount, payment.user_id, payment.gift, payment.received_at)
            .filter(payment.received_at >= COUNT_FROM, payment.received_at < COUNT_UNTIL,
                    not_(supporters.is_test_payment()), payment.dismissed_at.is_(None),
                    func.coalesce(func.upper(payment.currency), "USD") == "USD")
            .order_by(payment.received_at, payment.id).all())


@dataclass
class Owner:
    user_id: Optional[int]  # None is the shared pot
    first: datetime
    money: float = 0.0
    days: int = 0
    picked: list = field(default_factory=list)


def _owners(db: Session, cost: float) -> list[Owner]:
    owners: dict = {}
    for _id, amount, user_id, gift, received_at in _payments(db):
        value = supporters._amount(amount)
        if value <= 0:
            continue
        key = None if gift or user_id is None else user_id
        owner = owners.get(key)
        if owner is None:
            owner = owners[key] = Owner(user_id=key, first=received_at)
        owner.money += value
    for owner in owners.values():
        owner.days = days_for(owner.money, cost)
    return sorted(owners.values(), key=lambda owner: (owner.first, owner.user_id or 0))


def earned_days(db: Session, user_id: int) -> int:
    cost = day_cost()
    if not cost:
        return 0
    payment = models.KofiPayment
    amounts = (db.query(payment.amount)
               .filter(payment.user_id == user_id, payment.gift.is_(False),
                       payment.received_at >= COUNT_FROM, payment.received_at < COUNT_UNTIL,
                       not_(supporters.is_test_payment()), payment.dismissed_at.is_(None),
                       func.coalesce(func.upper(payment.currency), "USD") == "USD").all())
    return days_for(sum(supporters._amount(amount) for (amount,) in amounts), cost)


def picks_of(db: Session, user_id: int) -> list[date]:
    rows = (db.query(models.HostingDay.day).filter(models.HostingDay.user_id == user_id)
            .order_by(models.HostingDay.created_at, models.HostingDay.id).all())
    return [day for (day,) in rows]


# ---------------------------------------------------------------- the calendar

@dataclass
class Calendar:
    cost: Optional[float]
    year_cost: Optional[float]
    days: dict  # date -> {"user_id": int|None, "picked": bool}
    covered: int
    through: Optional[date]  # covered without a gap from January 1 to here
    money: float
    people: dict  # user_id -> display info for named days

    @property
    def percent(self) -> int:
        return min(100, int(self.covered * 100 / DAYS_IN_YEAR))

    def month_counts(self) -> list[int]:
        counts = [0] * 12
        for day in self.days:
            counts[day.month - 1] += 1
        return counts


def _people(db: Session, user_ids) -> dict:
    """How each member is named on their days: their username when they're on the supporter wall, else their
    supporter number, else nothing (drawn as "A supporter")."""
    from .public_profiles import enabled_profile_paths  # avoids a circular import

    ids = [user_id for user_id in user_ids if user_id]
    if not ids:
        return {}
    rows = (db.query(models.User.id, models.User.username, models.User.is_active, models.Supporter.on_wall,
                     models.Supporter.number)
            .outerjoin(models.Supporter, models.Supporter.user_id == models.User.id)
            .filter(models.User.id.in_(ids)).all())
    paths = enabled_profile_paths(db, ids)
    people = {}
    for user_id, username, active, on_wall, number in rows:
        named = bool(on_wall and active)
        people[user_id] = {"name": username if named else None, "path": paths.get(user_id) if named else None,
                           "number": number}
    return people


def build(db: Session) -> Calendar:
    cost = day_cost()
    days: dict = {}
    money = 0.0
    if cost:
        owners = _owners(db, cost)
        money = sum(owner.money for owner in owners)
        by_user = {owner.user_id: owner for owner in owners if owner.user_id is not None}
        picks = (db.query(models.HostingDay.user_id, models.HostingDay.day)
                 .order_by(models.HostingDay.created_at, models.HostingDay.id).all())
        for user_id, day in picks:
            owner = by_user.get(user_id)
            # A pick only stands while the member's money still covers it (a refund set aside shrinks it).
            if owner is None or len(owner.picked) >= owner.days or not in_year(day) or day in days:
                continue
            owner.picked.append(day)
            days[day] = {"user_id": user_id, "picked": True}
        cursor = FIRST_DAY
        for owner in owners:
            left = owner.days - len(owner.picked)
            while left > 0 and cursor <= LAST_DAY:
                if cursor not in days:
                    days[cursor] = {"user_id": owner.user_id, "picked": False}
                    left -= 1
                cursor += timedelta(days=1)
    through = None
    cursor = FIRST_DAY
    while cursor in days:
        through = cursor
        cursor += timedelta(days=1)
    people = _people(db, {info["user_id"] for info in days.values()})
    return Calendar(cost=cost, year_cost=year_cost(), days=days, covered=len(days), through=through,
                    money=money, people=people)


# ---------------------------------------------------------------- a member's days

def member_view(db: Session, user_id: int) -> dict:
    earned = earned_days(db, user_id)
    picked = picks_of(db, user_id)[:earned]
    return {"earned": earned, "picked": picked, "free": max(0, earned - len(picked))}


def picks_open(now: Optional[datetime] = None) -> bool:
    return (now or _now()) < PICKS_CLOSE


def pick(db: Session, user, day: date) -> models.HostingDay:
    if not picks_open():
        raise PickError(409, "closed", f"The {YEAR} calendar is closed.")
    if not in_year(day):
        raise PickError(422, "bad", f"Pick a day in {YEAR}.")
    view = member_view(db, user.id)
    if view["earned"] <= 0:
        raise PickError(403, "none", "Your Ko-fi support isn't linked to this account yet, so there are no days to pick.")
    if view["free"] <= 0:
        raise PickError(409, "full", "You've placed all your days. Take one back to move it.")
    taken = db.query(models.HostingDay).filter(models.HostingDay.day == day).first()
    if taken is not None:
        if taken.user_id == user.id:
            raise PickError(409, "mine", "That day is already yours.")
        standing = build(db).days.get(day)
        if standing and standing["picked"] and standing["user_id"] == taken.user_id:
            raise PickError(409, "taken", "Someone already picked that day. Try another one.")
        # A pick the other member's money no longer covers (a payment set aside since) isn't on the calendar,
        # so it mustn't keep the day from someone who can pay for it.
        db.delete(taken)
        db.flush()
    row = models.HostingDay(day=day, user_id=user.id)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise PickError(409, "taken", "Someone picked that day a moment ago. Try another one.")
    db.refresh(row)
    return row


def unpick(db: Session, user, day: date) -> bool:
    if not picks_open():
        raise PickError(409, "closed", f"The {YEAR} calendar is closed.")
    deleted = (db.query(models.HostingDay)
               .filter(models.HostingDay.user_id == user.id, models.HostingDay.day == day)
               .delete(synchronize_session=False))
    db.commit()
    return bool(deleted)


def long_date(value: date) -> str:
    return f"{value:%A}, {value:%B} {value.day}"


def short_date(value: date) -> str:
    return f"{value:%B} {value.day}"
