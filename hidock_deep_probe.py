#!/usr/bin/env python3
"""
HiDock P1 Deep USB Protocol Probe
Tries control transfers, alternate settings, and more command patterns
"""

import usb.core
import usb.util
import struct
import time
import sys

VENDOR_ID = 0x10d6
PRODUCT_ID = 0xb00e
EP_OUT = 0x01
EP_IN = 0x82

class HiDockDeepProbe:
    def __init__(self):
        self.dev = None

    def connect(self):
        self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)
        if self.dev is None:
            raise RuntimeError("HiDock P1 not found")

        print(f"Found: {self.dev.manufacturer} - {self.dev.product}")
        print(f"Serial: {self.dev.serial_number}")

        # Detach kernel driver
        for cfg in self.dev:
            for intf in cfg:
                if self.dev.is_kernel_driver_active(intf.bInterfaceNumber):
                    self.dev.detach_kernel_driver(intf.bInterfaceNumber)

        self.dev.set_configuration()
        print("Connected\n")

    def probe_control_transfers(self):
        """Try various USB control transfers"""
        print("=== Control Transfer Probing ===\n")

        # Standard request types
        requests = [
            # (bmRequestType, bRequest, wValue, wIndex, length, description)
            # Vendor IN requests
            (0xC0, 0x00, 0x0000, 0x0000, 64, "Vendor Read 0x00"),
            (0xC0, 0x01, 0x0000, 0x0000, 64, "Vendor Read 0x01"),
            (0xC0, 0x02, 0x0000, 0x0000, 64, "Vendor Read 0x02"),
            (0xC0, 0x03, 0x0000, 0x0000, 64, "Vendor Read 0x03"),
            (0xC0, 0x04, 0x0000, 0x0000, 64, "Vendor Read 0x04"),
            (0xC0, 0x05, 0x0000, 0x0000, 64, "Vendor Read 0x05"),
            (0xC0, 0x06, 0x0000, 0x0000, 64, "Vendor Read 0x06"),
            (0xC0, 0x10, 0x0000, 0x0000, 64, "Vendor Read 0x10"),
            (0xC0, 0x20, 0x0000, 0x0000, 64, "Vendor Read 0x20"),
            (0xC0, 0x30, 0x0000, 0x0000, 64, "Vendor Read 0x30"),
            (0xC0, 0x40, 0x0000, 0x0000, 64, "Vendor Read 0x40"),
            (0xC0, 0x50, 0x0000, 0x0000, 64, "Vendor Read 0x50"),
            (0xC0, 0x80, 0x0000, 0x0000, 64, "Vendor Read 0x80"),
            (0xC0, 0xA0, 0x0000, 0x0000, 64, "Vendor Read 0xA0"),
            (0xC0, 0xB0, 0x0000, 0x0000, 64, "Vendor Read 0xB0"),
            (0xC0, 0xC0, 0x0000, 0x0000, 64, "Vendor Read 0xC0"),
            (0xC0, 0xF0, 0x0000, 0x0000, 64, "Vendor Read 0xF0"),
            (0xC0, 0xFF, 0x0000, 0x0000, 64, "Vendor Read 0xFF"),

            # Actions-specific guesses (based on Actions SDK patterns)
            (0xC0, 0x55, 0x0000, 0x0000, 64, "Actions 0x55"),
            (0xC0, 0xAA, 0x0000, 0x0000, 64, "Actions 0xAA"),
            (0xC0, 0x5A, 0x0000, 0x0000, 64, "Actions 0x5A"),
            (0xC0, 0xA5, 0x0000, 0x0000, 64, "Actions 0xA5"),

            # Get status type requests
            (0xC0, 0x00, 0x0001, 0x0000, 64, "Get Status variant 1"),
            (0xC0, 0x00, 0x0000, 0x0001, 64, "Get Status variant 2"),

            # Interface-directed
            (0xC1, 0x00, 0x0000, 0x0000, 64, "Interface Vendor Read"),
            (0xC1, 0x01, 0x0000, 0x0000, 64, "Interface Vendor Read 0x01"),

            # Endpoint-directed
            (0xC2, 0x00, 0x0000, 0x0000, 64, "Endpoint Vendor Read"),
        ]

        results = []
        for bmReq, bReq, wVal, wIdx, length, desc in requests:
            try:
                data = self.dev.ctrl_transfer(bmReq, bReq, wVal, wIdx, length, timeout=500)
                if len(data) > 0:
                    print(f"[OK] {desc}: {bytes(data).hex()}")
                    results.append((desc, bytes(data)))
            except usb.core.USBError as e:
                if "pipe" not in str(e).lower() and "stall" not in str(e).lower():
                    print(f"[??] {desc}: {e}")

        return results

    def probe_vendor_write_then_read(self):
        """Try vendor OUT followed by IN"""
        print("\n=== Vendor Write-then-Read Probing ===\n")

        # Commands to try writing via control transfer, then reading
        test_cmds = [
            (b'\x00', "Zero"),
            (b'\x01', "One"),
            (b'\x55', "0x55"),
            (b'\xAA', "0xAA"),
            (b'ACTS', "ACTS magic"),
            (b'V', "Version query"),
            (b'S', "Status query"),
            (b'L', "List query"),
            (b'I', "Info query"),
            (b'\x00\x00\x00\x00', "4 zeros"),
        ]

        results = []
        for data, desc in test_cmds:
            try:
                # Try vendor OUT transfer
                self.dev.ctrl_transfer(0x40, 0x00, 0, 0, data, timeout=500)
                time.sleep(0.1)
                # Then try vendor IN
                response = self.dev.ctrl_transfer(0xC0, 0x00, 0, 0, 64, timeout=500)
                if len(response) > 0:
                    print(f"[OK] {desc}: wrote {data.hex()} -> read {bytes(response).hex()}")
                    results.append((desc, data, bytes(response)))
            except usb.core.USBError:
                pass

        return results

    def scan_control_request_space(self):
        """Scan all possible bRequest values with vendor IN"""
        print("\n=== Scanning All Vendor IN bRequest Values ===\n")

        results = []
        for req in range(256):
            try:
                data = self.dev.ctrl_transfer(0xC0, req, 0, 0, 64, timeout=200)
                if len(data) > 0:
                    print(f"bRequest 0x{req:02X}: {bytes(data).hex()}")
                    results.append((req, bytes(data)))
            except:
                pass

        return results

    def try_alternate_settings(self):
        """Check for alternate interface settings"""
        print("\n=== Checking Alternate Settings ===\n")

        cfg = self.dev.get_active_configuration()
        for intf in cfg:
            print(f"Interface {intf.bInterfaceNumber}:")
            print(f"  Class: {intf.bInterfaceClass}")
            print(f"  SubClass: {intf.bInterfaceSubClass}")
            print(f"  Protocol: {intf.bInterfaceProtocol}")
            print(f"  Num Endpoints: {intf.bNumEndpoints}")
            print(f"  Alt Setting: {intf.bAlternateSetting}")

            for ep in intf:
                print(f"    EP 0x{ep.bEndpointAddress:02X}: {usb.util.endpoint_type(ep.bmAttributes)} {'IN' if usb.util.endpoint_direction(ep.bEndpointAddress) else 'OUT'}")

    def probe_with_handshake(self):
        """Try a handshake sequence before sending commands"""
        print("\n=== Trying Handshake Sequences ===\n")

        handshakes = [
            # Possible handshake patterns
            [b'\x55\xAA', b'\x00\x00'],  # Sync + null
            [b'\xAA\x55'],  # Inverse sync
            [b'HIDOCK'],  # Device name
            [b'HiDock'],
            [b'\x00' * 16],  # Reset/init
            [b'\xFF' * 8],  # All ones
            [struct.pack('<I', 0x12345678)],  # Magic number
        ]

        for seq in handshakes:
            print(f"Trying handshake: {[s.hex() for s in seq]}")
            try:
                for cmd in seq:
                    self.dev.write(EP_OUT, cmd, timeout=500)
                    time.sleep(0.05)

                # Try to read response
                time.sleep(0.2)
                response = self.dev.read(EP_IN, 512, timeout=1000)
                if len(response) > 0:
                    print(f"  Response: {bytes(response).hex()}")
            except usb.core.USBTimeoutError:
                print(f"  No response")
            except usb.core.USBError as e:
                print(f"  Error: {e}")

    def probe_interrupt_endpoints(self):
        """Check if there are interrupt endpoints we missed"""
        print("\n=== Checking for Hidden Endpoints ===\n")

        cfg = self.dev.get_active_configuration()
        for intf in cfg:
            for ep in intf:
                ep_type = usb.util.endpoint_type(ep.bmAttributes)
                ep_dir = "IN" if usb.util.endpoint_direction(ep.bEndpointAddress) else "OUT"
                print(f"Endpoint 0x{ep.bEndpointAddress:02X}: Type={ep_type} Dir={ep_dir} MaxPacket={ep.wMaxPacketSize}")

                if ep_dir == "IN" and ep.bEndpointAddress != EP_IN:
                    print(f"  Trying read from alternate EP...")
                    try:
                        data = self.dev.read(ep.bEndpointAddress, 64, timeout=500)
                        print(f"  Got data: {bytes(data).hex()}")
                    except:
                        print(f"  No data")

    def bulk_with_structure(self):
        """Try structured bulk commands"""
        print("\n=== Trying Structured Bulk Commands ===\n")

        # Try different packet structures
        structures = [
            # Length-prefixed (little-endian)
            struct.pack('<H', 4) + b'LIST',
            struct.pack('<I', 4) + b'LIST',

            # Length-prefixed (big-endian)
            struct.pack('>H', 4) + b'LIST',
            struct.pack('>I', 4) + b'LIST',

            # Command + length + data
            b'\x01' + struct.pack('<H', 0),  # Read command, offset 0
            b'\x02' + struct.pack('<H', 0),  # List command
            b'\x03' + struct.pack('<H', 0),  # Info command

            # Fixed-size command blocks (64 bytes)
            b'\x01' + b'\x00' * 63,
            b'\x02' + b'\x00' * 63,
            b'\x10' + b'\x00' * 63,
            b'\x20' + b'\x00' * 63,

            # Actions-style (observed in similar devices)
            b'ADFUS' + b'\x00' * 27,  # Actions DFU signature
            b'ADFU' + struct.pack('<I', 0) + b'\x00' * 24,
        ]

        for cmd in structures:
            try:
                self.dev.write(EP_OUT, cmd, timeout=500)
                time.sleep(0.1)
                response = self.dev.read(EP_IN, 512, timeout=500)
                if len(response) > 0:
                    print(f"CMD {cmd[:16].hex()}... -> {bytes(response)[:32].hex()}")
            except usb.core.USBTimeoutError:
                pass
            except usb.core.USBError as e:
                if "pipe" in str(e).lower():
                    # Clear stall and continue
                    try:
                        self.dev.clear_halt(EP_OUT)
                        self.dev.clear_halt(EP_IN)
                    except:
                        pass

def main():
    probe = HiDockDeepProbe()

    try:
        probe.connect()
        probe.try_alternate_settings()
        probe.probe_interrupt_endpoints()
        results = probe.probe_control_transfers()
        probe.scan_control_request_space()
        probe.probe_vendor_write_then_read()
        probe.probe_with_handshake()
        probe.bulk_with_structure()

        if results:
            print("\n=== Summary: Commands with Responses ===")
            for desc, data in results:
                print(f"{desc}: {data.hex()}")

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
