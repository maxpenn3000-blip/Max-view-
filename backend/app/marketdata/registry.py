"""Adapter registry: the single place that knows which vendors exist and their status."""

from __future__ import annotations

from pydantic import BaseModel

from app.marketdata.adapters.descriptors import ALL_DESCRIPTORS
from app.marketdata.base import AdapterStatus, CostTier, ProviderDescriptor


class ProviderState(BaseModel):
    descriptor: ProviderDescriptor
    status: AdapterStatus
    credentials_configured: bool
    paid_enabled: bool

    @property
    def id(self) -> str:
        return self.descriptor.id


def _configured(names: list[str], secrets: dict[str, str]) -> bool:
    return all(secrets.get(n, "") for n in names)


def resolve_status(
    d: ProviderDescriptor, secrets: dict[str, str], approved_paid: frozenset[str]
) -> ProviderState:
    """Status precedence: paid-and-unapproved > not implemented > missing key > ready."""
    configured = _configured(d.credential_settings, secrets)
    paid_enabled = d.cost_tier is CostTier.PAID and d.id in approved_paid
    if d.cost_tier is CostTier.PAID and not paid_enabled:
        status = AdapterStatus.DISABLED_PAID
    elif not d.implemented:
        status = AdapterStatus.NOT_IMPLEMENTED
    elif not configured:
        status = AdapterStatus.NEEDS_CREDENTIALS
    else:
        status = AdapterStatus.READY
    return ProviderState(descriptor=d, status=status, credentials_configured=configured,
                         paid_enabled=paid_enabled)


class ProviderRegistry:
    def __init__(
        self,
        descriptors: tuple[ProviderDescriptor, ...] = ALL_DESCRIPTORS,
        *,
        secrets: dict[str, str] | None = None,
        approved_paid: frozenset[str] = frozenset(),
    ) -> None:
        ids = [d.id for d in descriptors]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate provider id")
        self._states = {
            d.id: resolve_status(d, secrets or {}, approved_paid) for d in descriptors
        }

    def all(self) -> list[ProviderState]:
        return list(self._states.values())

    def get(self, provider_id: str) -> ProviderState:
        return self._states[provider_id]

    def __contains__(self, provider_id: str) -> bool:
        return provider_id in self._states
