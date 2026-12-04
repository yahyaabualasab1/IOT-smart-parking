from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP


@dataclass(frozen=True)
class PricingPolicy:
    hourly_rate: Decimal | None = None
    grace_seconds: int = 0

    def __post_init__(self):
        if self.grace_seconds < 0 or (
            self.hourly_rate is not None and
            (not self.hourly_rate.is_finite() or self.hourly_rate < 0)
        ):
            raise ValueError("Pricing values must be finite and nonnegative")

    def calculate(self, duration_seconds: int) -> Decimal | None:
        if duration_seconds < 0:
            raise ValueError("Parking duration must be nonnegative")
        if self.hourly_rate is None:
            return None
        billable = max(0, duration_seconds - self.grace_seconds)
        return (Decimal(billable) * self.hourly_rate / Decimal(3600)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
