"""Take an entry set up before 0.9.6 off its devices, keeping every entity and its id.

Up to 0.9.5 every entity sat on the account's device, including the entities of list, button,
switch and sensor rows. Home Assistant 2026.8 gave a device at most one subentry, so the shared
device was moved to each row's subentry in turn as its entities were added, and every move removed
the entities of the subentry it left. Entities have no device now: each is detached, and then the
devices are removed. Detaching comes first because removing a device removes the entities still on
it.

Nothing else is removed. An entity keeps its registry entry, so its entity id, name, icon and
everything an automation or dashboard names it by stay as they were. One that Home Assistant
already removed is restored with its id when setup adds it again.
"""

from __future__ import annotations

from collections.abc import Iterable
import logging
from typing import Any

import attr
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MINOR_VERSION_NO_DEVICES = 2


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring an entry up to this version's layout.

    Home Assistant itself refuses an entry from a newer major version. One from a newer minor
    version is left as it is, as Home Assistant's minor versions promise.
    """
    if entry.minor_version < MINOR_VERSION_NO_DEVICES:
        _remove_devices(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=MINOR_VERSION_NO_DEVICES)
    return True


def _remove_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    device_registry = dr.async_get(hass)
    entity_registry = er.async_get(hass)
    devices = {
        device.id: device
        for device in dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        if any(domain == DOMAIN for domain, _ in device.identifiers)
    }
    detached = [
        entity_registry.async_update_entity(
            entity.entity_id, device_id=None, **_carried_from(device, entity)
        )
        for entity in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
        if (device := devices.get(entity.device_id or ""))
    ]
    _carry_to_removed_entities(entity_registry, entry, devices.values())
    for device_id in devices:
        device_registry.async_remove_device(device_id)
    _LOGGER.info("Took %s entities off %s devices, then removed the devices",
                 len(detached), len(devices))


def _carried_from(device: dr.DeviceEntry, entity: er.RegistryEntry) -> dict[str, Any]:
    """What an entity had through its device and would lose with it.

    The device's area and labels are what a room-wide or label-wide automation reaches the entity
    by. A device the person turned off kept its entities off, and they stay off.
    """
    carried: dict[str, Any] = {"labels": entity.labels | device.labels}
    if entity.area_id is None:
        carried["area_id"] = device.area_id
    if entity.disabled_by is er.RegistryEntryDisabler.DEVICE:
        carried["disabled_by"] = (
            er.RegistryEntryDisabler.USER
            if device.disabled_by is dr.DeviceEntryDisabler.USER
            else None
        )
    return carried


def _carry_to_removed_entities(
    entity_registry: er.EntityRegistry, entry: ConfigEntry, devices: Iterable[dr.DeviceEntry]
) -> None:
    """Give the entities Home Assistant 2026.8 already removed the account device's area and labels.

    They come back from these entries when setup adds them again, and they were on that device
    when they were removed: 0.9.5 had no other.
    """
    account = next(
        (device for device in devices if (DOMAIN, entry.unique_id) in device.identifiers), None
    )
    if account is None or (account.area_id is None and not account.labels):
        return
    for key, removed in list(entity_registry.deleted_entities.items()):
        if removed.config_entry_id != entry.entry_id:
            continue
        entity_registry.deleted_entities[key] = attr.evolve(
            removed,
            area_id=removed.area_id or account.area_id,
            labels=removed.labels | account.labels,
        )
    entity_registry.async_schedule_save()
