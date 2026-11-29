"""No entity has a device, every entity keeps the name and id 0.9.5 gave it, and the move off
0.9.5's one shared device.

Since Home Assistant 2026.8 a device has at most one subentry. 0.9.5 put the entities of every row
on the account's device, so each row's entities moved the device to that row's subentry, and each
move removed the entities of the subentry it left: of a whole setup, one entity survived.

The registries under `registries/` are what 0.9.5 left behind, saved from Home Assistant after
setting it up with two lists, a button, a switch and a sensor: on 2026.2, before the change, and
on 2026.10, where it had already removed all but one entity.
"""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from typing import Any

from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    category_registry as cr,
    device_registry as dr,
    entity_registry as er,
    floor_registry as fr,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from stand_in import ACCOUNT, SERVER

REGISTRIES = Path(__file__).parent / "registries"
ENTRY_ID = "entry0951"
SHARED_DEVICE_WARNING = "assigns an existing device to a different config subentry"
# `via_device_id` arrived with the one-subentry rule, and a registry Home Assistant 2026.10 saved
# cannot be loaded by one from before it.
SINGLE_OWNER_DEVICES = "via_device_id" in dr.DeviceInfo.__optional_keys__

# The entity ids and friendly names 0.9.5 gave this setup, read from 0.9.5 itself running in Home
# Assistant 2026.3 with the same stand-in server, in English and in Turkish. Automations and
# dashboards name them.
ENTITY_IDS = {
    f"{ACCOUNT}-groceries": "todo.progresscove_home_shopping_groceries",
    f"{ACCOUNT}-garden": "todo.progresscove_home_garden",
    f"{ACCOUNT}-my-day": "todo.progresscove_my_day",
    f"{ACCOUNT}-{ACCOUNT}": "todo.progresscove_inbox",
    f"{ACCOUNT}-button-chores": "button.progresscove_chores",
    f"{ACCOUNT}-switch-milk": "switch.progresscove_milk",
    f"{ACCOUNT}-progress-shopping": "sensor.progresscove_shopping",
}
FRIENDLY_NAMES = {
    "todo.progresscove_home_shopping_groceries": "ProgressCove Home › Shopping › Groceries",
    "todo.progresscove_home_garden": "ProgressCove Home › Garden",
    "todo.progresscove_my_day": "ProgressCove My Day",
    "todo.progresscove_inbox": "ProgressCove Inbox",
    "button.progresscove_chores": "ProgressCove Chores",
    "switch.progresscove_milk": "ProgressCove Milk",
    "sensor.progresscove_shopping": "ProgressCove Shopping",
}
# A Home Assistant set up in Turkish makes the ids of My Day and the inbox from their Turkish names.
TURKISH_IDS = ENTITY_IDS | {
    f"{ACCOUNT}-my-day": "todo.progresscove_gunum",
    f"{ACCOUNT}-{ACCOUNT}": "todo.progresscove_gelen_kutusu",
}
TURKISH_NAMES = {
    entity_id: name
    for entity_id, name in FRIENDLY_NAMES.items()
    if entity_id not in ("todo.progresscove_my_day", "todo.progresscove_inbox")
} | {
    "todo.progresscove_gunum": "ProgressCove Günüm",
    "todo.progresscove_gelen_kutusu": "ProgressCove Gelen kutusu",
}
ROW_ENTITIES = {
    f"{ACCOUNT}-groceries": "subgroceries",
    f"{ACCOUNT}-garden": "subgarden",
    f"{ACCOUNT}-button-chores": "subbutton",
    f"{ACCOUNT}-switch-milk": "subswitch",
    f"{ACCOUNT}-progress-shopping": "subsensor",
}


# The registries are loaded by the test rather than at start, so Home Assistant's device cleanup
# listens from then on and takes the entity removals of the harness's own stop as a reason to run
# once more, after the test has ended.
FROM_SAVED_REGISTRIES = pytest.mark.parametrize(
    ("load_registries", "expected_lingering_timers"), [(False, True)]
)


def _row(kind: str, node_id: str, title: str, subentry_id: str) -> dict[str, Any]:
    return {"data": {"node_id": node_id}, "subentry_type": kind, "title": title,
            "unique_id": f"{kind}_{node_id}", "subentry_id": subentry_id}


def _entry(hass: HomeAssistant, minor_version: int) -> MockConfigEntry:
    """The entry the saved registries belong to: same entry id, same subentry ids."""
    entry = MockConfigEntry(
        domain="progresscove", title="ProgressCove", unique_id=ACCOUNT, entry_id=ENTRY_ID,
        minor_version=minor_version,
        data={CONF_URL: SERVER, CONF_TOKEN: "pat_x", "device_id": "device-1",
              "token_scope": "read_write"},
        subentries_data=[
            _row("list", "groceries", "Groceries", "subgroceries"),
            _row("list", "garden", "Garden", "subgarden"),
            _row("button", "chores", "Chores", "subbutton"),
            _row("switch", "milk", "Milk", "subswitch"),
            _row("sensor", "shopping", "Shopping", "subsensor"),
        ],
    )
    entry.add_to_hass(hass)
    return entry


async def _load_saved(hass: HomeAssistant, hass_storage: dict[str, Any], name: str) -> None:
    """Load the registries from a saved copy, the way Home Assistant loads them at start, so its
    own storage migrations run on them first. The test harness otherwise starts them empty."""
    hass_storage.update(json.loads((REGISTRIES / name).read_text()))
    # Set up apart from loading since 2026.8; loading set it up before.
    if hasattr(dr, "async_setup"):
        dr.async_setup(hass)
    for registry in (ar, cr, dr, er, fr, ir, lr):
        await registry.async_load(hass)


async def _set_up(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up, then let Home Assistant's registry cleanup run, as it would a few seconds after a
    real start."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=dr.CLEANUP_DELAY + 1))
    await hass.async_block_till_done()


def _our_devices(hass: HomeAssistant) -> list[dr.DeviceEntry]:
    return [
        device for device in dr.async_entries_for_config_entry(dr.async_get(hass), ENTRY_ID)
        if any(domain == "progresscove" for domain, _ in device.identifiers)
    ]


def _account_device(hass: HomeAssistant) -> dr.DeviceEntry:
    [account] = [
        device for device in _our_devices(hass) if ("progresscove", ACCOUNT) in device.identifiers
    ]
    return account


def _registry_ids(hass: HomeAssistant) -> dict[str, str]:
    return {
        entity.entity_id: entity.id
        for entity in er.async_get(hass).entities.values()
        if entity.platform == "progresscove"
    }


def _assert_every_entity_without_a_device(
    hass: HomeAssistant,
    ids: dict[str, str] = ENTITY_IDS,
    names: dict[str, str] = FRIENDLY_NAMES,
) -> None:
    """Every entity present under its 0.9.5 id and name, in its own subentry, and no device."""
    entities = er.async_get(hass)
    assert _our_devices(hass) == []
    for unique_id, entity_id in ids.items():
        domain = entity_id.split(".")[0]
        assert entities.async_get_entity_id(domain, "progresscove", unique_id) == entity_id
        registered = entities.async_get(entity_id)
        assert registered.device_id is None, entity_id
        assert registered.config_subentry_id == ROW_ENTITIES.get(unique_id), entity_id
        state = hass.states.get(entity_id)
        assert state is not None, entity_id
        assert state.attributes["friendly_name"] == names[entity_id]


@pytest.fixture
def every_kind_of_row(hass: HomeAssistant, stand_in_server) -> MockConfigEntry:
    return _entry(hass, minor_version=2)


async def test_a_new_install_has_the_names_and_ids_of_0_9_5_and_no_device(
    hass: HomeAssistant, every_kind_of_row, caplog
):
    """Ids made from the names alone, on an empty registry: what a list added later gets too."""
    await _set_up(hass, every_kind_of_row)
    _assert_every_entity_without_a_device(hass)
    assert SHARED_DEVICE_WARNING not in caplog.text


async def test_a_new_install_in_turkish_has_the_names_and_ids_of_0_9_5(
    hass: HomeAssistant, every_kind_of_row
):
    """My Day and the inbox are still named by their translations."""
    hass.config.language = "tr"
    await _set_up(hass, every_kind_of_row)
    _assert_every_entity_without_a_device(hass, TURKISH_IDS, TURKISH_NAMES)


async def test_reloading_keeps_every_entity(hass: HomeAssistant, every_kind_of_row, caplog):
    await _set_up(hass, every_kind_of_row)
    before = _registry_ids(hass)
    for _ in range(2):
        assert await hass.config_entries.async_reload(every_kind_of_row.entry_id)
        await hass.async_block_till_done()
    _assert_every_entity_without_a_device(hass)
    assert _registry_ids(hass) == before
    assert SHARED_DEVICE_WARNING not in caplog.text


async def test_removing_a_row_removes_its_entity_and_nothing_else(
    hass: HomeAssistant, every_kind_of_row
):
    await _set_up(hass, every_kind_of_row)
    hass.config_entries.async_remove_subentry(every_kind_of_row, "subgarden")
    await hass.async_block_till_done()
    left = set(FRIENDLY_NAMES) - {"todo.progresscove_home_garden"}
    assert set(_registry_ids(hass)) == left
    assert hass.states.get("todo.progresscove_home_garden") is None
    for entity_id in left:
        assert hass.states.get(entity_id) is not None, entity_id
    assert _our_devices(hass) == []


@FROM_SAVED_REGISTRIES
async def test_an_install_of_0_9_5_upgrades_with_every_entity_and_id(
    hass: HomeAssistant, hass_storage, stand_in_server, caplog
):
    """0.9.5 set up before 2026.8, then Home Assistant and the integration upgraded together:
    on 2026.8 and later Home Assistant's own registry migration runs first."""
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.2.json")
    before = _registry_ids(hass)
    assert len(before) == 7
    assert _our_devices(hass)
    await _set_up(hass, entry)
    assert entry.minor_version == 2
    _assert_every_entity_without_a_device(hass)
    assert _registry_ids(hass) == before
    assert SHARED_DEVICE_WARNING not in caplog.text


@pytest.mark.skipif(not SINGLE_OWNER_DEVICES,
                    reason="saved by Home Assistant 2026.10, which an older one cannot load")
@FROM_SAVED_REGISTRIES
async def test_an_install_that_2026_8_already_emptied_gets_every_entity_back(
    hass: HomeAssistant, hass_storage, stand_in_server, caplog
):
    """0.9.5 on 2026.10 kept one entity of seven; the others wait as deleted entities, which
    Home Assistant restores under their old ids when they are added again."""
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.10.json")
    assert len(_registry_ids(hass)) == 1
    await _set_up(hass, entry)
    assert entry.minor_version == 2
    _assert_every_entity_without_a_device(hass)
    assert SHARED_DEVICE_WARNING not in caplog.text


@FROM_SAVED_REGISTRIES
async def test_the_upgrade_carries_the_account_device_area_and_labels(
    hass: HomeAssistant, hass_storage, stand_in_server
):
    """A room-wide or label-wide automation still reaches every entity afterwards."""
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.2.json")
    kitchen = ar.async_get(hass).async_create("Kitchen")
    chores = lr.async_get(hass).async_create("Chores")
    dr.async_get(hass).async_update_device(
        _account_device(hass).id, area_id=kitchen.id, labels={chores.label_id}
    )
    await _set_up(hass, entry)
    entities = er.async_get(hass)
    for entity_id in FRIENDLY_NAMES:
        registered = entities.async_get(entity_id)
        assert (registered.area_id, registered.labels) == (kitchen.id, {chores.label_id}), entity_id
    assert _our_devices(hass) == []


@pytest.mark.skipif(not SINGLE_OWNER_DEVICES,
                    reason="saved by Home Assistant 2026.10, which an older one cannot load")
@FROM_SAVED_REGISTRIES
async def test_entities_2026_8_removed_come_back_with_the_device_area_and_labels(
    hass: HomeAssistant, hass_storage, stand_in_server
):
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.10.json")
    kitchen = ar.async_get(hass).async_create("Kitchen")
    chores = lr.async_get(hass).async_create("Chores")
    dr.async_get(hass).async_update_device(
        _account_device(hass).id, area_id=kitchen.id, labels={chores.label_id}
    )
    await _set_up(hass, entry)
    entities = er.async_get(hass)
    for entity_id in FRIENDLY_NAMES:
        registered = entities.async_get(entity_id)
        assert (registered.area_id, registered.labels) == (kitchen.id, {chores.label_id}), entity_id


@FROM_SAVED_REGISTRIES
async def test_entities_of_a_device_turned_off_stay_off(
    hass: HomeAssistant, hass_storage, stand_in_server
):
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.2.json")
    dr.async_get(hass).async_update_device(
        _account_device(hass).id, disabled_by=dr.DeviceEntryDisabler.USER
    )
    await hass.async_block_till_done()
    await _set_up(hass, entry)
    entities = er.async_get(hass)
    for entity_id in FRIENDLY_NAMES:
        registered = entities.async_get(entity_id)
        assert registered.disabled_by is er.RegistryEntryDisabler.USER, entity_id
        assert hass.states.get(entity_id) is None, entity_id
    assert _our_devices(hass) == []


@FROM_SAVED_REGISTRIES
async def test_the_upgrade_removes_a_device_per_row_too(
    hass: HomeAssistant, hass_storage, stand_in_server, caplog
):
    """A build that gave each row a device of its own was tested but never released; an entry it
    touched is taken off those devices as well."""
    entry = _entry(hass, minor_version=1)
    await _load_saved(hass, hass_storage, "v0.9.5-on-ha-2026.2.json")
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    for unique_id, subentry_id in ROW_ENTITIES.items():
        row = devices.async_get_or_create(
            config_entry_id=entry.entry_id, config_subentry_id=subentry_id,
            identifiers={("progresscove", f"{ACCOUNT}-row-{subentry_id}")}, name="ProgressCove",
        )
        entity_id = ENTITY_IDS[unique_id]
        entities.async_update_entity(entity_id, device_id=row.id)
    assert len(_our_devices(hass)) == 1 + len(ROW_ENTITIES)
    before = _registry_ids(hass)
    await _set_up(hass, entry)
    _assert_every_entity_without_a_device(hass)
    assert _registry_ids(hass) == before
    assert SHARED_DEVICE_WARNING not in caplog.text
