#!/usr/bin/env python3
"""
HiDock P1 USB Protocol Explorer
Reverse engineering tool for Actions Semiconductor HiDock P1 (10d6:b00e)
"""

import usb.core
import usb.util
import struct
import time
import sys

# HiDock P1 USB IDs
VENDOR_ID = 0x10d6
PRODUCT_ID = 0xb00e

# Endpoints from lsusb
EP_OUT = 0x01  # Bulk OUT for commands
EP_IN = 0x82   # Bulk IN for responses

class HiDockProbe:
    def __init__(self):
        self.dev = None
        self.interface = 0

    def connect(self):
        """Find and connect to HiDock P1"""
        self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=PRODUCT_ID)

        if self.dev is None:
            raise RuntimeError("HiDock P1 not found. Is it connected?")

        try:
            print(f"Found HiDock P1: {self.dev.manufacturer} - {self.dev.product}")
            print(f"Serial: {self.dev.serial_number}")
        except:
            print(f"Found HiDock P1 (VID:PID = {hex(VENDOR_ID)}:{hex(PRODUCT_ID)})")

        # Detach kernel driver if attached
        if self.dev.is_kernel_driver_active(self.interface):
            print("Detaching kernel driver...")
            self.dev.detach_kernel_driver(self.interface)

        # Set configuration
        self.dev.set_configuration()

        # Claim interface
        usb.util.claim_interface(self.dev, self.interface)
        print("Interface claimed successfully")

        return True

    def send_command(self, data: bytes, timeout: int = 1000) -> bytes:
        """Send command and receive response"""
        try:
            # Send command
            written = self.dev.write(EP_OUT, data, timeout=timeout)
            print(f"  Sent {written} bytes: {data.hex()}")

            # Read response
            time.sleep(0.1)
            response = self.dev.read(EP_IN, 512, timeout=timeout)
            response_bytes = bytes(response)
            print(f"  Received {len(response_bytes)} bytes: {response_bytes[:64].hex()}...")
            return response_bytes

        except usb.core.USBTimeoutError:
            print("  Timeout - no response")
            return b''
        except usb.core.USBError as e:
            print(f"  USB Error: {e}")
            return b''

    def probe_common_commands(self):
        """Try common USB storage/device commands"""
        print("\n=== Probing Common Commands ===\n")

        # Common command patterns to try
        test_commands = [
            # SCSI-like commands
            (b'\x12\x00\x00\x00\x24\x00', "SCSI INQUIRY"),
            (b'\x00\x00\x00\x00\x00\x00', "Test Unit Ready"),
            (b'\x25\x00\x00\x00\x00\x00\x00\x00\x00\x00', "Read Capacity"),

            # Simple probes
            (b'\x00', "Single zero"),
            (b'\x01', "Single one"),
            (b'\xff', "Single 0xFF"),
            (b'\x00\x00\x00\x00', "Four zeros"),

            # Actions Semiconductor patterns (guesses based on similar devices)
            (b'ACTK', "ACTK magic"),
            (b'ACTS', "ACTS magic"),
            (b'\x55\xaa', "Boot signature"),

            # Common file system queries
            (b'LIST', "LIST command"),
            (b'INFO', "INFO command"),
            (b'STAT', "STAT command"),
            (b'READ', "READ command"),

            # Null-terminated strings
            (b'list\x00', "list null-term"),
            (b'info\x00', "info null-term"),
            (b'dir\x00', "dir null-term"),

            # Length-prefixed commands
            (b'\x04\x00LIST', "Length-prefixed LIST"),
            (b'\x04\x00INFO', "Length-prefixed INFO"),

            # Get device info patterns
            (b'\x80\x06\x00\x01\x00\x00\x12\x00', "USB Get Device Descriptor"),
            (b'\xc0\x00\x00\x00\x00\x00\x40\x00', "Vendor Read"),
        ]

        results = []
        for cmd, desc in test_commands:
            print(f"Testing: {desc}")
            response = self.send_command(cmd)
            if response:
                results.append((desc, cmd, response))
            print()

        return results

    def probe_bulk_read(self):
        """Try reading data without sending a command first"""
        print("\n=== Probing Raw Bulk Read ===\n")

        try:
            print("Attempting raw read from EP_IN...")
            response = self.dev.read(EP_IN, 4096, timeout=2000)
            response_bytes = bytes(response)
            print(f"Received {len(response_bytes)} bytes")
            print(f"Data: {response_bytes[:128].hex()}")

            # Check for ASCII content
            try:
                ascii_content = response_bytes.decode('ascii', errors='ignore')
                if ascii_content.strip():
                    print(f"ASCII: {ascii_content[:200]}")
            except:
                pass

            return response_bytes
        except usb.core.USBTimeoutError:
            print("No data available (timeout)")
            return b''
        except usb.core.USBError as e:
            print(f"USB Error: {e}")
            return b''

    def scan_command_space(self, prefix: bytes = b'', length: int = 1):
        """Scan a range of single-byte commands"""
        print(f"\n=== Scanning {length}-byte Command Space ===\n")

        responses = {}
        for i in range(256):
            cmd = prefix + bytes([i])
            try:
                self.dev.write(EP_OUT, cmd, timeout=500)
                time.sleep(0.05)
                response = self.dev.read(EP_IN, 512, timeout=500)
                response_bytes = bytes(response)
                if response_bytes:
                    responses[i] = response_bytes
                    print(f"0x{i:02x}: {len(response_bytes)} bytes - {response_bytes[:32].hex()}")
            except:
                pass

        return responses

    def disconnect(self):
        """Release interface and close connection"""
        if self.dev:
            usb.util.release_interface(self.dev, self.interface)
            print("Disconnected from HiDock")

def main():
    probe = HiDockProbe()

    try:
        print("="*60)
        print("HiDock P1 USB Protocol Probe")
        print("="*60)

        probe.connect()

        # Try raw bulk read first
        probe.probe_bulk_read()

        # Try common commands
        results = probe.probe_common_commands()

        if results:
            print("\n=== Commands with Responses ===")
            for desc, cmd, resp in results:
                print(f"{desc}: {cmd.hex()} -> {resp[:32].hex()}")

        # Optionally scan command space
        if len(sys.argv) > 1 and sys.argv[1] == '--scan':
            probe.scan_command_space()

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        probe.disconnect()

if __name__ == "__main__":
    main()
