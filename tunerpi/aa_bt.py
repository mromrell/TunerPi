#!/usr/bin/env python3
"""Wireless Android Auto Bluetooth handshake for the TunerPi (BlueZ RFCOMM profile).

A phone finds a wireless head unit through Bluetooth: it opens the Android Auto
RFCOMM service, the head unit tells it where to connect (IP + port 5277), and
sends the Wi-Fi network name and key.  The phone then joins the Pi's hotspot
and opens the TCP connection that crankshaft-core is already listening on.
crankshaft-core on this Pi does not register that Bluetooth service, so this
small daemon does.  Run it only while Android Auto mode is active
(tunerpi-mode starts and stops tunerpi-aa-bt.service).

Frames are  [u16 length][u16 message id][protobuf payload]  (big endian).
"""
import json
import os
import struct
import subprocess
import sys

AA_UUID = '4de17a00-52cb-11e6-bdf4-0800200c9a66'
PROFILE_JSON = '/etc/crankshaft/profiles/host_profiles.json'

WIFI_START_REQUEST = 1      # head unit -> phone: ip, port
WIFI_INFO_REQUEST = 2       # phone -> head unit
WIFI_INFO_RESPONSE = 3      # head unit -> phone: ssid, key, bssid, security
WIFI_CONNECT_STATUS = 6     # phone -> head unit
WIFI_START_RESPONSE = 7     # phone -> head unit
SECURITY_WPA2_PERSONAL = 8
AP_TYPE_DYNAMIC = 1


# ---------------------------------------------------------------- tiny protobuf + framing
def varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb_string(field, text):
    raw = text.encode()
    return varint(field << 3 | 2) + varint(len(raw)) + raw


def pb_varint(field, value):
    return varint(field << 3) + varint(value)


def frame(msg_id, payload=b''):
    return struct.pack('>HH', len(payload), msg_id) + payload


def parse_frames(buf):
    """Return ([(msg_id, payload), ...], remaining_bytes)."""
    out = []
    while len(buf) >= 4:
        length, msg_id = struct.unpack('>HH', buf[:4])
        if len(buf) < 4 + length:
            break
        out.append((msg_id, buf[4:4 + length]))
        buf = buf[4 + length:]
    return out, buf


def start_request(ip, port):
    return frame(WIFI_START_REQUEST, pb_string(1, ip) + pb_varint(2, port))


def info_response(ssid, key, bssid):
    return frame(WIFI_INFO_RESPONSE, pb_string(1, ssid) + pb_string(2, key) + pb_string(3, bssid)
                 + pb_varint(4, SECURITY_WPA2_PERSONAL) + pb_varint(5, AP_TYPE_DYNAMIC))


class Session:
    """One phone connection; feed() takes bytes from the phone and returns bytes to send back."""

    def __init__(self, ip, port, ssid, key, bssid, log=print):
        self.ip, self.port, self.ssid, self.key, self.bssid, self.log = ip, port, ssid, key, bssid, log
        self.buf = b''
        self.done = False

    def hello(self):
        return start_request(self.ip, self.port)

    def feed(self, data):
        msgs, self.buf = parse_frames(self.buf + data)
        out = b''
        for msg_id, payload in msgs:
            if msg_id == WIFI_INFO_REQUEST:
                self.log('phone asked for Wi-Fi info -> sending %s' % self.ssid)
                out += info_response(self.ssid, self.key, self.bssid)
            elif msg_id == WIFI_START_RESPONSE:
                self.log('phone accepted socket info (%d bytes)' % len(payload))
            elif msg_id == WIFI_CONNECT_STATUS:
                self.log('phone Wi-Fi connect status (%d bytes): %s' % (len(payload), payload.hex()))
                self.done = True
            else:
                self.log('unhandled message %d' % msg_id)
        return out


HFP_HF_UUID = '0000111e-0000-1000-8000-00805f9b34fb'


class HfpLink:
    """Minimal Hands-Free (HF role) service-level connection.

    Phones treat a paired car as "connected" once Hands-Free is up, and Android
    Auto's wireless flow starts from that connection.  We play the car: send the
    standard setup commands one at a time and wait for OK to each.
    """
    STEPS = [b'AT+BRSF=0\r', b'AT+CIND=?\r', b'AT+CIND?\r', b'AT+CMER=3,0,0,1\r']

    def __init__(self):
        self.step = 0
        self.buf = b''
        self.ready = False

    def hello(self):
        return self.STEPS[0]

    def feed(self, data):
        self.buf += data
        out = b''
        while b'\r\n' in self.buf:
            line, self.buf = self.buf.split(b'\r\n', 1)
            if line in (b'OK', b'ERROR') and not self.ready:
                self.step += 1
                if self.step < len(self.STEPS):
                    out += self.STEPS[self.step]
                else:
                    self.ready = True
        return out


def load_settings():
    ssid, key, port = 'TunerPi-AA', 'TunerPi-AA-325i', 5277
    try:
        for dev in json.load(open(PROFILE_JSON))[0]['devices']:
            if dev.get('type') == 'AndroidAuto':
                s = dev.get('settings', {})
                return (s.get('wireless.hotspot.ssid', ssid), s.get('wireless.hotspot.password', key),
                        int(s.get('wireless.port', port)))
    except Exception as exc:
        print('profile read failed (%s); using defaults' % exc, flush=True)
    return ssid, key, port


def free_rfcomm_channel(candidates=range(10, 31)):
    """First RFCOMM channel nothing else is listening on.

    The Android Auto SDP record must name a real channel (a record with only L2CAP
    makes the phone give up), and the default channel 8 is already taken here.
    """
    import socket
    for ch in candidates:
        s = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        try:
            s.bind(('00:00:00:00:00:00', ch))
            return ch
        except OSError:
            continue
        finally:
            s.close()
    return 22


def bssid_of(iface='wlan0'):
    try:
        return open('/sys/class/net/%s/address' % iface).read().strip().upper()
    except OSError:
        return '00:00:00:00:00:00'


# ---------------------------------------------------------------- BlueZ glue
def run():
    import dbus
    import dbus.mainloop.glib
    import dbus.service
    from gi.repository import GLib

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    ssid, key, port = load_settings()
    ip = os.environ.get('TUNERPI_AA_IP', '10.42.0.1')

    class Profile(dbus.service.Object):
        @dbus.service.method('org.bluez.Profile1', in_signature='oha{sv}', out_signature='')
        def NewConnection(self, device, fd, props):
            sock_fd = fd.take()
            print('phone connected over Bluetooth: %s' % device, flush=True)
            sess = Session(ip, port, ssid, key, bssid_of(), log=lambda m: print(m, flush=True))
            os.write(sock_fd, sess.hello())

            def on_data(source, cond):
                if cond & (GLib.IO_HUP | GLib.IO_ERR):
                    os.close(sock_fd)
                    return False
                data = os.read(sock_fd, 4096)
                if not data:
                    os.close(sock_fd)
                    return False
                reply = sess.feed(data)
                if reply:
                    os.write(sock_fd, reply)
                return True
            GLib.io_add_watch(sock_fd, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, on_data)

        @dbus.service.method('org.bluez.Profile1', in_signature='o', out_signature='')
        def RequestDisconnection(self, device):
            print('disconnect requested: %s' % device, flush=True)

        @dbus.service.method('org.bluez.Profile1', in_signature='', out_signature='')
        def Release(self):
            print('profile released', flush=True)

    class Agent(dbus.service.Object):
        """Auto-accepting pairing agent (Just Works) so a phone can pair without a keyboard on the Pi."""
        def _trust(self, device):
            try:
                props = dbus.Interface(bus.get_object("org.bluez", device), "org.freedesktop.DBus.Properties")
                props.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True))
            except Exception as exc:
                print("trust failed: %s" % exc, flush=True)

        @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
        def Release(self):
            pass

        @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="s")
        def RequestPinCode(self, device):
            print("pin requested by %s" % device, flush=True)
            self._trust(device)
            return "0000"

        @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
        def RequestPasskey(self, device):
            self._trust(device)
            return dbus.UInt32(0)

        @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
        def DisplayPasskey(self, device, passkey, entered):
            pass

        @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
        def DisplayPinCode(self, device, pincode):
            pass

        @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
        def RequestConfirmation(self, device, passkey):
            print("pairing confirmed for %s" % device, flush=True)
            self._trust(device)

        @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
        def RequestAuthorization(self, device):
            self._trust(device)

        @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
        def AuthorizeService(self, device, uuid):
            print("service %s authorised for %s" % (uuid, device), flush=True)
            self._trust(device)

        @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
        def Cancel(self):
            pass

    class Hfp(dbus.service.Object):
        @dbus.service.method('org.bluez.Profile1', in_signature='oha{sv}', out_signature='')
        def NewConnection(self, device, fd, props):
            sock_fd = fd.take()
            link = HfpLink()
            print('Hands-Free connection from %s' % device, flush=True)
            os.write(sock_fd, link.hello())

            def on_data(source, cond):
                try:
                    data = b'' if cond & (GLib.IO_HUP | GLib.IO_ERR) else os.read(sock_fd, 4096)
                except OSError:
                    data = b''
                if not data:
                    os.close(sock_fd)
                    print('Hands-Free link closed', flush=True)
                    return False
                was_ready = link.ready
                reply = link.feed(data)
                if reply:
                    os.write(sock_fd, reply)
                if link.ready and not was_ready:
                    print('Hands-Free link ready', flush=True)
                return True
            GLib.io_add_watch(sock_fd, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, on_data)

        @dbus.service.method('org.bluez.Profile1', in_signature='o', out_signature='')
        def RequestDisconnection(self, device):
            pass

        @dbus.service.method('org.bluez.Profile1', in_signature='', out_signature='')
        def Release(self):
            pass

    bus = dbus.SystemBus()
    Agent(bus, "/tunerpi/agent")
    Hfp(bus, "/tunerpi/hfp")
    agents = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.AgentManager1")
    agents.RegisterAgent("/tunerpi/agent", "NoInputNoOutput")
    agents.RequestDefaultAgent("/tunerpi/agent")
    Profile(bus, "/tunerpi/aa")
    manager = dbus.Interface(bus.get_object('org.bluez', '/org/bluez'), 'org.bluez.ProfileManager1')
    manager.RegisterProfile('/tunerpi/aa', AA_UUID, {
        'Name': 'Android Auto Wireless', 'Role': 'server', 'Channel': dbus.UInt16(free_rfcomm_channel()),
        'RequireAuthentication': False, 'RequireAuthorization': False, 'AutoConnect': True})
    try:
        manager.RegisterProfile('/tunerpi/hfp', HFP_HF_UUID, {
            'Name': 'Hands-Free', 'Version': dbus.UInt16(0x0107), 'Features': dbus.UInt16(0),
            'RequireAuthentication': False, 'RequireAuthorization': False})
    except dbus.DBusException as exc:
        print('Hands-Free profile not registered (%s)' % exc, flush=True)
    # a phone only auto-connects to devices it trusts
    try:
        for line in subprocess.check_output(['bluetoothctl', 'devices', 'Paired'], text=True).splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == 'Device':
                subprocess.call(['bluetoothctl', 'trust', parts[1]], stdout=subprocess.DEVNULL)
    except Exception:
        pass
    print('Android Auto Bluetooth profile registered; hotspot %s, %s:%d' % (ssid, ip, port), flush=True)
    GLib.MainLoop().run()


if __name__ == '__main__':
    sys.exit(run())
