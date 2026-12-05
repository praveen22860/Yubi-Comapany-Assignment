"""Term sheet model, strict parsing and cash-flow generation."""
from __future__ import annotations

import math
from dataclasses import dataclass, fields
from datetime import date
from typing import TYPE_CHECKING, Any

from .calendars import Calendar, Roll
from .daycount import DayCount
from .errors import TermSheetError
from .schedule import Period, accrual_fraction, build_schedule, period_length

if TYPE_CHECKING:
    from .curve import ZeroCurve

MAX_TENOR_YEARS = 100
MIN_YEAR, MAX_YEAR = 1900, 2300
MAX_FACE = 1e12


@dataclass(frozen=True)
class BondSpec:
    """Immutable instrument definition. Rates are decimals (0.075 == 7.5%)."""

    isin: str
    issue_date: date
    maturity_date: date
    coupon_rate: float = 0.0
    frequency: int = 2
    day_count: DayCount = DayCount.THIRTY_360_BOND
    face_value: float = 100.0
    business_day_roll: Roll = Roll.FOLLOWING
    end_of_month: bool = True
    first_coupon_date: date | None = None
    ex_coupon_days: int = 0                          # business days before payment
    step_coupons: tuple[tuple[date, float], ...] = ()  # (period start from, rate)
    amortization: tuple[tuple[date, float], ...] = ()  # (coupon date, % of face repaid)
    call_schedule: tuple[tuple[date, float], ...] = ()  # (coupon date, price per 100)
    floating: bool = False
    spread: float = 0.0
    current_fixing: float | None = None
    rate_floor: float | None = None
    rate_cap: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.isin, str) or not self.isin:
            raise TermSheetError("isin is required")
        for name in ("issue_date", "maturity_date"):
            value = getattr(self, name)
            if not isinstance(value, date) or not MIN_YEAR <= value.year <= MAX_YEAR:
                raise TermSheetError(f"{name} must be a date between {MIN_YEAR} and {MAX_YEAR}")
        for name in ("coupon_rate", "face_value", "spread", "current_fixing",
                     "rate_floor", "rate_cap"):
            value = getattr(self, name)
            if value is not None and not math.isfinite(value):
                raise TermSheetError(f"{name} must be finite")
        if not 0 <= self.coupon_rate <= 1:
            raise TermSheetError("coupon_rate must be a decimal in [0, 1]")
        if not 0 < self.face_value <= MAX_FACE:
            raise TermSheetError(f"face_value must be in (0, {MAX_FACE:g}]")
        if abs(self.spread) > 1:
            raise TermSheetError("spread must be a decimal in [-1, 1]")
        if self.maturity_date.year - self.issue_date.year > MAX_TENOR_YEARS:
            raise TermSheetError(f"tenor above {MAX_TENOR_YEARS} years is not supported")
        if not 0 <= self.ex_coupon_days <= 30:
            raise TermSheetError("ex_coupon_days must be in [0, 30]")
        if self.rate_floor is not None and self.rate_cap is not None \
                and self.rate_floor > self.rate_cap:
            raise TermSheetError("rate_floor exceeds rate_cap")
        for date_, rate in self.step_coupons:
            if not (math.isfinite(rate) and 0 <= rate <= 1):
                raise TermSheetError(f"step coupon on {date_} out of range")
        for name in ("step_coupons", "amortization", "call_schedule"):
            dates = [d for d, _ in getattr(self, name)]
            if dates != sorted(set(dates)):
                raise TermSheetError(f"{name} dates must be unique and increasing")
        for _, pct in self.amortization:
            if not (math.isfinite(pct) and 0 < pct <= 100):
                raise TermSheetError("amortization percentages must be in (0, 100]")
        if sum(p for _, p in self.amortization) > 100 + 1e-9:
            raise TermSheetError("amortization repays more than 100% of face")
        for _, price in self.call_schedule:
            if not (math.isfinite(price) and price > 0):
                raise TermSheetError("call prices must be positive")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BondSpec":
        """Strict parser: unknown keys are rejected so typos never price silently."""
        if not isinstance(raw, dict):
            raise TermSheetError("term sheet must be a JSON object")
        known = {f.name for f in fields(cls)}
        unknown = set(raw) - known
        if unknown:
            raise TermSheetError(f"unknown term sheet fields: {sorted(unknown)}")
        data = dict(raw)
        try:
            for key in ("issue_date", "maturity_date", "first_coupon_date"):
                if data.get(key) is not None:
                    data[key] = date.fromisoformat(data[key])
            if "day_count" in data:
                data["day_count"] = DayCount(data["day_count"])
            if "business_day_roll" in data:
                data["business_day_roll"] = Roll(data["business_day_roll"])
            for key in ("step_coupons", "amortization", "call_schedule"):
                if key in data:
                    data[key] = tuple((date.fromisoformat(d), float(v)) for d, v in data[key])
            for key in ("coupon_rate", "face_value", "spread", "current_fixing",
                        "rate_floor", "rate_cap"):
                if data.get(key) is not None:
                    data[key] = float(data[key])
            for key in ("frequency", "ex_coupon_days"):
                if key in data and (not isinstance(data[key], int) or isinstance(data[key], bool)):
                    raise TermSheetError(f"{key} must be an integer")
            for key in ("floating", "end_of_month"):
                if key in data and not isinstance(data[key], bool):
                    raise TermSheetError(f"{key} must be true or false")
            return cls(**data)
        except TermSheetError:
            raise
        except (TypeError, ValueError, KeyError, ArithmeticError) as exc:
            raise TermSheetError(f"invalid term sheet: {exc}") from exc


@dataclass(frozen=True)
class CashFlow:
    period_start: date
    period_end: date       # unadjusted accrual end
    payment_date: date     # business-day adjusted
    rate: float
    outstanding: float     # percent of original face outstanding during the period
    interest: float        # per 100 original face
    principal: float       # per 100 original face


@dataclass(frozen=True)
class PricingFlows:
    """Everything needed to price one instrument for one settlement date.

    ``times`` are in coupon periods (street convention); amounts are per 100 of
    principal outstanding at settlement.
    """

    times: tuple[float, ...]
    amounts: tuple[float, ...]
    payment_dates: tuple[date, ...]
    accrued: float
    frequency: int
    settlement: date
    redemption_date: date
    ex_coupon: bool


@dataclass(frozen=True)
class Bond:
    spec: BondSpec
    calendar: Calendar
    periods: tuple[Period, ...]

    @classmethod
    def build(cls, spec: BondSpec, calendar: Calendar | None = None) -> "Bond":
        calendar = calendar or Calendar()
        periods = tuple(build_schedule(
            spec.issue_date, spec.maturity_date, spec.frequency,
            end_of_month=spec.end_of_month, first_coupon=spec.first_coupon_date))
        ends = {p.end for p in periods}
        for name in ("amortization", "call_schedule"):
            for d, _ in getattr(spec, name):
                if d not in ends:
                    raise TermSheetError(f"{name} date {d} is not an unadjusted coupon date")
        return cls(spec, calendar, periods)

    def _fixed_rate(self, period: Period) -> float:
        rate = self.spec.coupon_rate
        for effective, stepped in self.spec.step_coupons:
            if period.start >= effective:
                rate = stepped
        return rate

    def _floating_rate(self, period: Period, settlement: date | None,
                       projection: "ZeroCurve | None") -> float:
        spec = self.spec
        if settlement is None or projection is None:
            raise TermSheetError("floating-rate instruments require a projection curve")
        if period.start <= settlement:
            if spec.current_fixing is None:
                raise TermSheetError("current_fixing is required for the running period")
            index = spec.current_fixing
        else:
            index = projection.simple_forward(period.start, period.end)
        rate = index + spec.spread
        if spec.rate_floor is not None:
            rate = max(rate, spec.rate_floor)
        if spec.rate_cap is not None:
            rate = min(rate, spec.rate_cap)
        return rate

    def cashflows(self, settlement: date | None = None,
                  projection: "ZeroCurve | None" = None) -> list[CashFlow]:
        """Full contractual schedule. For floaters only unpaid periods are listed."""
        spec = self.spec
        repayments = dict(spec.amortization)
        outstanding = 100.0
        flows: list[CashFlow] = []
        for i, period in enumerate(self.periods):
            last = i == len(self.periods) - 1
            repaid = outstanding if last else min(repayments.get(period.end, 0.0), outstanding)
            if outstanding <= 1e-12:
                break
            past = settlement is not None and period.end <= settlement
            if not (spec.floating and past):
                rate = (self._floating_rate(period, settlement, projection)
                        if spec.floating else self._fixed_rate(period))
                alpha = accrual_fraction(period, period.end, spec.day_count,
                                         spec.frequency, spec.maturity_date)
                flows.append(CashFlow(
                    period.start, period.end,
                    self.calendar.adjust(period.end, spec.business_day_roll),
                    rate, outstanding, outstanding * rate * alpha, repaid))
            outstanding -= repaid
        return flows

    def pricing_flows(self, settlement: date, *,
                      projection: "ZeroCurve | None" = None,
                      redeem_on: date | None = None,
                      redemption_price: float = 100.0) -> PricingFlows:
        """Cash flows to the buyer settling on ``settlement``.

        ``redeem_on``/``redemption_price`` truncate the bond at a call date.
        """
        spec = self.spec
        if not spec.issue_date <= settlement < spec.maturity_date:
            raise TermSheetError(
                f"settlement {settlement} outside [{spec.issue_date}, {spec.maturity_date})")
        if redeem_on is not None and redeem_on <= settlement:
            raise TermSheetError("redemption date must be after settlement")
        all_flows = [f for f in self.cashflows(settlement, projection)
                     if f.period_end > settlement]
        if not all_flows:
            raise TermSheetError("no cash flows remain after settlement")
        current = all_flows[0]
        by_start = {p.start: p for p in self.periods}
        period = by_start[current.period_start]
        alpha_full = accrual_fraction(period, period.end, spec.day_count,
                                      spec.frequency, spec.maturity_date)
        alpha_elapsed = accrual_fraction(period, settlement, spec.day_count,
                                         spec.frequency, spec.maturity_date)
        ex_date = self.calendar.add_business_days(current.payment_date, -spec.ex_coupon_days)
        ex_coupon = spec.ex_coupon_days > 0 and settlement >= ex_date
        # Per 100 of principal outstanding at settlement.
        scale = 100.0 / current.outstanding
        accrued_alpha = alpha_elapsed - alpha_full if ex_coupon else alpha_elapsed
        accrued = 100.0 * current.rate * accrued_alpha

        if alpha_full > 0:
            remaining_part = max(0.0, 1.0 - alpha_elapsed / alpha_full)
        else:  # e.g. 30/360 stub from the 30th to the 31st counts zero days
            remaining_part = (period.end - settlement).days / (period.end - period.start).days
        first_t = period_length(period) * remaining_part
        if ex_coupon and current.principal > 0:
            # Who receives principal in a shut period is market specific.
            raise TermSheetError(
                "settlement in the ex-coupon window of a principal repayment is not supported")
        times: list[float] = []
        amounts: list[float] = []
        pay_dates: list[date] = []
        t = first_t
        redemption = current.period_end
        for i, flow in enumerate(all_flows):
            if i:
                t += period_length(by_start[flow.period_start])
            interest = 0.0 if (i == 0 and ex_coupon) else flow.interest
            principal = flow.principal
            final = False
            if redeem_on is not None and flow.period_end == redeem_on:
                # The scheduled instalment is repaid at par; only the balance
                # still outstanding afterwards is called at the call price.
                balance = flow.outstanding - flow.principal
                if i == len(all_flows) - 1:
                    balance = 0.0
                principal = flow.principal + balance * redemption_price / 100.0
                final = True
            times.append(t)
            amounts.append((interest + principal) * scale)
            pay_dates.append(flow.payment_date)
            redemption = flow.period_end
            if final:
                break
        if redeem_on is not None and redemption != redeem_on:
            raise TermSheetError(f"{redeem_on} is not a coupon date of {spec.isin}")
        return PricingFlows(tuple(times), tuple(amounts), tuple(pay_dates), accrued,
                            spec.frequency, settlement, redemption, ex_coupon)
