"""Bluetooth link to the band with Bumble, a user-space Bluetooth stack.

Windows has no public API for BLE L2CAP connection-oriented channels, which the
band uses (PSM 255). Bumble drives a USB Bluetooth dongle directly (WinUSB
driver, assigned once with Zadig) and implements the whole stack itself,
L2CAP CoC included.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Callable

from bumble.core import AdvertisingData, UUID
from bumble.device import Device, Peer
from bumble.hci import Address, OwnAddressType
from bumble.keys import JsonKeyStore
from bumble.l2cap import LeCreditBasedChannelSpec
from bumble.pairing import PairingConfig, PairingDelegate

from .meta import MetaSession, MetaSessionInvalidError, PairClient
from .protocol import BandIdentityMismatchError, BandProtocolError
from .protocol.ceremony import EnrollmentIdentity, OwnershipCeremony
from .protocol.session import BandSession, Event

log = logging.getLogger("bandcontrol.bluetooth")

BAND_SERVICE = UUID.from_16_bits(0xFEB8)
PSM_CHARACTERISTIC = UUID("2D41DA7C-82B6-42AA-B34E-E2E01DF8CC1A")
BATTERY_SERVICE = UUID.from_16_bits(0x180F)
BATTERY_LEVEL = UUID.from_16_bits(0x2A19)
NAME_PREFIX = "meta band"


class LinkError(Exception):
    pass


def own_address(directory: Path) -> Address:
    """A static random address for this PC, created once, so the band's bond stays valid."""
    path = directory / "bluetooth_address.txt"
    if path.exists():
        text = path.read_text().strip()
    else:
        raw = bytearray(os.urandom(6))
        raw[0] |= 0xC0  # static random address: two top bits set
        text = ":".join(f"{b:02X}" for b in raw)
        path.write_text(text)
    return Address(text)


def configure_device(device: Device, directory: Path) -> None:
    device.keystore = JsonKeyStore(namespace=None, filename=str(directory / "bluetooth_keys.json"))
    # The identity we hand out must be the static random address we connect from,
    # otherwise the band can't find our bond on the next connection.
    device.pairing_config_factory = lambda connection: PairingConfig(
        sc=True, mitm=False, bonding=True, identity_address_type=PairingConfig.AddressType.RANDOM,
        delegate=PairingDelegate(io_capability=PairingDelegate.IoCapability.NO_OUTPUT_NO_INPUT))


async def open_usb_device(spec: str, directory: Path):
    """Open the dongle. Returns (device, transport); close the transport when done."""
    from bumble.transport import open_transport
    transport = await open_transport(spec)
    device = Device.with_hci("BandControl", own_address(directory), transport.source, transport.sink)
    configure_device(device, directory)
    await device.power_on()
    try:
        await device.refresh_resolving_list()
    except Exception:
        log.debug("Keine Auflösungsliste", exc_info=True)
    return device, transport


class BandLink:
    """One connection attempt to the band, from scanning to streaming to disconnect."""

    def __init__(self, device: Device, on_event: Callable[[Event], None], on_status: Callable[[str], None],
                 enrollment: EnrollmentIdentity | None, meta_session: MetaSession | None = None,
                 band_address: str | None = None, on_enrolled: Callable[[EnrollmentIdentity, str], None] = None,
                 pair_client_factory=PairClient, clock=time.monotonic):
        self.device = device
        self.on_event = on_event
        self.on_status = on_status
        self.enrollment = enrollment
        self.meta_session = meta_session
        self.band_address = band_address
        self.on_enrolled = on_enrolled or (lambda identity, address: None)
        self.pair_client_factory = pair_client_factory
        self.clock = clock
        self.session: BandSession | None = None
        self.connection = None
        self.channel = None
        self.address: str | None = None
        self.band_name = ""
        self._closed = asyncio.Event()
        self._failure: BaseException | None = None
        self._last_traffic = 0.0
        self._last_sensor = 0.0
        self._last_status_query = 0.0
        self._next_battery = 0.0
        self._stopping = False
        self._tasks: list[asyncio.Task] = []

    @property
    def enrolling(self) -> bool:
        return self.enrollment is None

    # -- discovery -------------------------------------------------------------

    def _match(self, advertisement) -> str | None:
        """'known' for our band's address, 'name' for any band by name, else None."""
        name = (advertisement.data.get(AdvertisingData.COMPLETE_LOCAL_NAME)
                or advertisement.data.get(AdvertisingData.SHORTENED_LOCAL_NAME) or "")
        if isinstance(name, bytes):
            name = name.decode("utf-8", "replace")
        address = advertisement.address
        if self.band_address:
            if str(address) == self.band_address:
                return "known"
            resolver = self.device.address_resolver
            if address.is_resolvable and resolver is not None:
                resolved = resolver.resolve(address)
                if resolved is not None and str(resolved) == self.band_address:
                    return "known"
        if name.lower().startswith(NAME_PREFIX):
            return "name:" + name
        return None

    async def find(self, timeout: float) -> Address:
        """Our own band first; a band found only by its name after a few seconds (or right away when pairing)."""
        loop = asyncio.get_running_loop()
        found: asyncio.Future = loop.create_future()
        started = loop.time()
        name_wait = 0.0 if not self.band_address else 6.0
        candidates: list = []

        def on_advertisement(advertisement):
            if found.done():
                return
            match = self._match(advertisement)
            if match == "known":
                found.set_result(advertisement.address)
            elif match:
                if not candidates:
                    self.band_name = match[5:]
                    candidates.append(advertisement.address)
                if loop.time() - started >= name_wait:
                    found.set_result(candidates[0])

        self.device.on("advertisement", on_advertisement)
        try:
            await self.device.start_scanning(active=True, filter_duplicates=False)
            return await asyncio.wait_for(found, timeout)
        except asyncio.TimeoutError as error:
            raise LinkError("Band nicht gefunden") from error
        finally:
            self.device.remove_listener("advertisement", on_advertisement)
            if self.device.scanning:
                await self.device.stop_scanning()

    # -- connection ------------------------------------------------------------

    async def run(self, scan_timeout: float = 15.0) -> None:
        """Connect and stream until the link ends. Raises on failure."""
        self.on_status("Suche Band ..." if not self.enrolling else "Suche Band im Kopplungsmodus ...")
        address = await self.find(scan_timeout)
        self.on_status("Verbinde ...")
        connection = await self.device.connect(address, own_address_type=OwnAddressType.RANDOM, timeout=15)
        self.connection = connection
        connection.on("disconnection", lambda reason: self._close(LinkError(f"Verbindung getrennt ({reason})")))
        try:
            await self._secure(connection)
            self.address = str(connection.peer_address)
            peer = Peer(connection)
            try:
                await peer.request_mtu(247)
            except Exception:
                log.debug("MTU-Anfrage abgelehnt", exc_info=True)
            psm = await self._read_psm(peer)
            await self._subscribe_battery(peer)
            self.on_status("Öffne Eingabekanal ...")
            self.channel = await self.device.create_l2cap_channel(
                connection, LeCreditBasedChannelSpec(psm=psm, mtu=2048, mps=1024, max_credits=64))
            self.channel.on("close", lambda: self._close(LinkError("Eingabekanal geschlossen")))
            if self.enrolling:
                self.session = BandSession(ceremony=OwnershipCeremony())
                self.on_status("Band wird mit deinem Meta-Konto gekoppelt ...")
            else:
                self.session = BandSession(enrollment=self.enrollment)
                self.on_status("Handshake ...")
            self.channel.sink = self._on_sdu
            now = self.clock()
            self._last_traffic = self._last_sensor = self._last_status_query = now
            deadline = now + (180 if self.enrolling else 30)
            self.channel.write(self.session.request())
            await self._loop(deadline)
        finally:
            for task in self._tasks:
                task.cancel()
            await self._shutdown()

    async def _secure(self, connection) -> None:
        keys = await self.device.keystore.get(str(connection.peer_address)) if self.device.keystore else None
        if keys is not None:
            try:
                self.on_status("Verschlüssele Verbindung ...")
                await connection.encrypt()
                return
            except Exception as error:
                log.warning("Gespeicherte Bluetooth-Kopplung passt nicht mehr (%s) - koppele neu", error)
        self.on_status("Bluetooth-Kopplung ...")
        await connection.pair()
        try:
            # Learn the band's identity key now, so its rotating addresses resolve next time.
            await self.device.refresh_resolving_list()
        except Exception:
            log.debug("Auflösungsliste nicht aktualisiert", exc_info=True)

    async def _read_psm(self, peer: Peer) -> int:
        services = await peer.discover_service(BAND_SERVICE)
        if not services:
            raise LinkError("Dieses Gerät hat keinen Band-Eingabedienst")
        characteristics = await peer.discover_characteristics([PSM_CHARACTERISTIC], services[0])
        if not characteristics:
            raise LinkError("Band-Eingabekanal nicht verfügbar")
        value = bytes(await characteristics[0].read_value())
        if value != b"\xff\x00":
            log.warning("Unerwarteter PSM-Wert %s", value.hex())
            if len(value) != 2:
                raise LinkError("Nicht unterstützter Band-Eingabekanal")
        return int.from_bytes(value, "little")

    async def _subscribe_battery(self, peer: Peer) -> None:
        try:
            services = await peer.discover_service(BATTERY_SERVICE)
            if not services:
                return
            characteristics = await peer.discover_characteristics([BATTERY_LEVEL], services[0])
            if not characteristics:
                return
            level = characteristics[0]

            def on_level(value):
                value = bytes(value)
                if len(value) == 1 and value[0] <= 100:
                    self.on_event(Event("battery", value[0], self.clock()))

            on_level(await level.read_value())
            try:
                await peer.subscribe(level, on_level)
            except Exception:
                log.debug("Akku-Benachrichtigungen nicht verfügbar", exc_info=True)
        except Exception:
            log.debug("Akkustand nicht lesbar", exc_info=True)

    def _write(self, data: bytes) -> None:
        if data and self.channel is not None:
            self.channel.write(data)

    def _on_sdu(self, sdu: bytes) -> None:
        if self.session is None or self._closed.is_set():
            return
        now = self.clock()
        self._last_traffic = now
        try:
            outgoing, events = self.session.feed(bytes(sdu), now)
        except BaseException as error:  # protocol errors end this connection
            self._close(error)
            return
        self._write(outgoing)
        for event in events:
            self._dispatch(event)

    def _dispatch(self, event: Event) -> None:
        if event.kind in ("gesture", "gyro", "orientation", "data_seen"):
            self._last_sensor = event.at
        if event.kind == "ceremony_http":
            self._tasks.append(asyncio.ensure_future(self._ceremony_http(*event.value)))
            return
        if event.kind == "ceremony_stage":
            self.on_status(str(event.value) + " ...")
        if event.kind == "enrolled":
            self.enrollment = event.value
            self.on_enrolled(event.value, self.address or "")
        if event.kind == "connected":
            self.on_status("Verbunden")
        self.on_event(event)

    async def _ceremony_http(self, step: str, data) -> None:
        if self.meta_session is None:
            self._close(MetaSessionInvalidError("Keine Meta-Anmeldung vorhanden."))
            return
        client = self.pair_client_factory(self.meta_session)
        loop = asyncio.get_running_loop()
        try:
            if step == "pair_request":
                signature, receipt = await loop.run_in_executor(None, client.pair_request, data)
                self._write(self.session.ceremony_pair_request_completed(signature, receipt))
            else:
                signature, receipt, device_key = await loop.run_in_executor(None, client.pair, data)
                self._write(self.session.ceremony_pair_completed(signature, receipt, device_key))
        except BaseException as error:
            self._close(error)

    def _close(self, error: BaseException | None) -> None:
        if not self._closed.is_set():
            if error is not None and not self._stopping:
                self._failure = error
            self._closed.set()

    async def _loop(self, deadline: float) -> None:
        while not self._closed.is_set():
            try:
                await asyncio.wait_for(self._closed.wait(), 0.05)
                break
            except asyncio.TimeoutError:
                pass
            now = self.clock()
            session = self.session
            for event in session.tick(now):
                self._dispatch(event)
            if not session.streams_enabled:
                if now >= deadline:
                    raise LinkError("Das Band hat zu lange nicht geantwortet")
                continue
            if now >= self._next_battery:
                self._next_battery = now + 5
                self._write(session.query_battery_status(now))
            if now - self._last_sensor >= 2 and now - self._last_status_query >= 2:
                self._last_status_query = now
                self._write(session.query_stream_state())
            if now - self._last_traffic >= 6:
                raise LinkError("Das Band antwortet nicht mehr")
        if self._failure is not None:
            raise self._failure

    async def stop(self) -> None:
        """Ask the band to stop its streams, then disconnect."""
        self._stopping = True
        if self.session is not None and self.channel is not None:
            try:
                self._write(self.session.stop())
                end = self.clock() + 3
                while not self.session.stop_acknowledged and self.clock() < end and not self._closed.is_set():
                    await asyncio.sleep(0.05)
            except Exception:
                log.debug("Stoppen fehlgeschlagen", exc_info=True)
        self._close(None)

    async def _shutdown(self) -> None:
        connection = self.connection
        self.connection = None
        if connection is not None:
            try:
                await asyncio.wait_for(connection.disconnect(), 3)
            except (Exception, asyncio.CancelledError):
                pass


__all__ = ["BandLink", "LinkError", "open_usb_device", "configure_device", "own_address",
           "BandIdentityMismatchError", "BandProtocolError"]
