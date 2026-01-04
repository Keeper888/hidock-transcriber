#!/usr/bin/env python3
"""
HiDock P1 Focused Probe - based on discovered responses at 0x45 and 0x52
"""

import usb.core
import usb.util
import struct
import time

VENDOR_ID = 0x10d6
PRODUCT_ID = 0xb00e
EP_OUT = 0x01
EP_IN = 0x82

class HiDockFocusedProbe:
    def __init__(self):
        self.dev = None

    def connect(self):
        self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)
        if self.dev is None:
            raise RuntimeError("HiDock P1 not found")
        print(f"Connected: {self.dev.serial_number}")

        for cfg in self.dev:
            for intf in cfg:
                if self.dev.is_kernel_driver_active(intf.bInterfaceNumber):
                    self.dev.detach_kernel_driver(intf.bInterfaceNumber)
        self.dev.set_configuration()

    def ctrl_read(self, bRequest, wValue=0, wIndex=0, length=64):
        """Vendor IN control transfer"""
        try:
            data = self.dev.ctrl_transfer(0xC0, bRequest, wValue, wIndex, length, timeout=1000)
            return bytes(data)
        except:
            return None

    def ctrl_write(self, bRequest, data, wValue=0, wIndex=0):
        """Vendor OUT control transfer"""
        try:
            return self.dev.ctrl_transfer(0x40, bRequest, wValue, wIndex, data, timeout=1000)
        except:
            return None

    def probe_ascii_commands(self):
        """Try ASCII letter commands via control transfers"""
        print("\n=== ASCII Command Probing ===\n")

        # 0x45 = 'E', 0x52 = 'R' responded
        # Try other letters that might be commands
        ascii_cmds = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

        for c in ascii_cmds:
            req = ord(c)
            resp = self.ctrl_read(req)
            if resp:
                print(f"'{c}' (0x{req:02X}): {resp.hex()} = {list(resp)}")

    def probe_wvalue_variations(self):
        """Probe different wValue/wIndex for known good requests"""
        print("\n=== wValue/wIndex Variations for 0x45 and 0x52 ===\n")

        for bReq in [0x45, 0x52]:
            print(f"bRequest 0x{bReq:02X}:")

            # Try different wValue
            for wVal in [0, 1, 2, 0x100, 0x1000, 0xFFFF]:
                resp = self.ctrl_read(bReq, wValue=wVal)
                if resp:
                    print(f"  wValue=0x{wVal:04X}: {resp.hex()}")

            # Try different wIndex
            for wIdx in [0, 1, 2, 0x100]:
                resp = self.ctrl_read(bReq, wIndex=wIdx)
                if resp:
                    print(f"  wIndex=0x{wIdx:04X}: {resp.hex()}")

            # Try larger reads
            for length in [64, 128, 256, 512, 1024, 4096]:
                resp = self.ctrl_read(bReq, length=length)
                if resp and len(resp) > 1:
                    print(f"  length={length}: {len(resp)} bytes - {resp[:32].hex()}...")
                    if len(resp) > 32:
                        # Check for patterns
                        if resp[32:64] != resp[:32]:
                            print(f"    (data varies)")

    def probe_sequences(self):
        """Try command sequences that might unlock file access"""
        print("\n=== Command Sequences ===\n")

        sequences = [
            # Login/auth type sequences
            [('E', None), ('R', None)],  # E then R
            [('R', None), ('E', None)],  # R then E
            [('I', None), ('E', None)],  # Info + E
            [('L', None), ('E', None)],  # List + E
            [('S', None), ('E', None)],  # Status + E

            # With writes
            [('E', b'\x00'), ('R', None)],
            [('E', b'\x01'), ('R', None)],
        ]

        for seq in sequences:
            print(f"Sequence: {[s[0] for s in seq]}")
            for cmd, data in seq:
                req = ord(cmd)
                if data is not None:
                    result = self.ctrl_write(req, data)
                    print(f"  Write '{cmd}': {result}")
                else:
                    result = self.ctrl_read(req, length=512)
                    if result:
                        print(f"  Read  '{cmd}': {result[:64].hex()}")

            # Check if bulk endpoint now has data
            try:
                bulk_data = self.dev.read(EP_IN, 4096, timeout=500)
                if len(bulk_data) > 0:
                    print(f"  BULK DATA: {bytes(bulk_data)[:128].hex()}")
            except:
                pass
            print()

    def probe_actions_protocol(self):
        """Try Actions-specific protocol patterns"""
        print("\n=== Actions Protocol Patterns ===\n")

        # Based on Actions SDK patterns
        patterns = [
            # ADFU (Actions Device Firmware Upgrade) protocol
            (0xB0, "ADFU Get Status"),
            (0xB1, "ADFU Get Info"),
            (0xB2, "ADFU Read"),
            (0xB3, "ADFU Write"),
            (0x10, "Actions Read Flash"),
            (0x11, "Actions Write Flash"),
            (0x12, "Actions Erase Flash"),
            (0x20, "Actions Read Memory"),
            (0x21, "Actions Write Memory"),
            (0x30, "Actions Execute"),
            (0xA0, "Actions Auth"),
            (0xA1, "Actions Challenge"),

            # File operations (guesses)
            (0x60, "File Open"),
            (0x61, "File Read"),
            (0x62, "File Write"),
            (0x63, "File Close"),
            (0x64, "File List"),
            (0x65, "File Info"),
            (0x66, "File Delete"),
        ]

        for bReq, desc in patterns:
            resp = self.ctrl_read(bReq)
            if resp:
                print(f"0x{bReq:02X} ({desc}): {resp.hex()}")

    def probe_bulk_after_ctrl(self):
        """Send control commands then check bulk for data"""
        print("\n=== Bulk Read After Control Commands ===\n")

        # Try various control writes then bulk reads
        cmds = [0x45, 0x52, 0x4C, 0x49, 0x53, 0x54]  # E, R, L, I, S, T

        for cmd in cmds:
            # Write command
            try:
                self.ctrl_write(cmd, b'\x00\x00\x00\x00')
            except:
                pass

            time.sleep(0.1)

            # Check bulk endpoint
            try:
                data = self.dev.read(EP_IN, 4096, timeout=1000)
                if data:
                    print(f"After 0x{cmd:02X}: {len(data)} bytes bulk data")
                    print(f"  {bytes(data)[:128].hex()}")
            except usb.core.USBTimeoutError:
                pass

    def dump_firmware_info(self):
        """Try to get firmware/device info"""
        print("\n=== Firmware/Device Info Probe ===\n")

        # Standard USB string descriptors
        for idx in range(10):
            try:
                s = usb.util.get_string(self.dev, idx)
                if s:
                    print(f"String {idx}: {s}")
            except:
                pass

        # Try to read from offset 0 (might be flash contents)
        for offset in [0, 0x1000, 0x10000, 0x100000]:
            resp = self.ctrl_read(0x20, wValue=offset & 0xFFFF, wIndex=offset >> 16, length=64)
            if resp and any(b != 0 and b != 0xFF for b in resp):
                print(f"Memory @ 0x{offset:X}: {resp.hex()}")

def main():
    probe = HiDockFocusedProbe()
    probe.connect()

    probe.probe_ascii_commands()
    probe.probe_wvalue_variations()
    probe.probe_actions_protocol()
    probe.probe_sequences()
    probe.probe_bulk_after_ctrl()
    probe.dump_firmware_info()

if __name__ == "__main__":
    main()
