#!/usr/bin/env python3
"""
HiDock Recording Extractor
Based on reverse-engineered Jensen protocol from hidock-next project
https://github.com/sgeraldes/hidock-next
"""

import struct
import sys
import time
from pathlib import Path

import usb.core
import usb.util

# HiDock P1 USB Constants
VENDOR_ID = 0x10D6
PRODUCT_IDS = [0xAF0E, 0xB00E]  # P1 variants
EP_OUT = 0x01
EP_IN = 0x82

# Jensen Protocol Commands
CMD_GET_DEVICE_INFO = 1
CMD_GET_FILE_LIST = 4
CMD_TRANSFER_FILE = 5
CMD_GET_FILE_COUNT = 6
CMD_DELETE_FILE = 8
CMD_GET_FILE_BLOCK = 13
CMD_GET_RECORDING_FILE = 18


class HiDockExtractor:
    def __init__(self):
        self.dev = None
        self.sequence_id = 0
        self.receive_buffer = bytearray()

    def connect(self):
        """Connect to HiDock device"""
        # Clear any stale data from previous operations
        self.receive_buffer.clear()
        self.sequence_id = 0

        for pid in PRODUCT_IDS:
            self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=pid)
            if self.dev:
                break

        if self.dev is None:
            raise RuntimeError("HiDock not found")

        print(f"Found: {self.dev.manufacturer} - {self.dev.product}")
        print(f"Serial: {self.dev.serial_number}")

        # Detach kernel driver if needed
        try:
            if self.dev.is_kernel_driver_active(0):
                self.dev.detach_kernel_driver(0)
        except:
            pass

        # Try to set configuration, reset if busy
        try:
            self.dev.set_configuration()
        except usb.core.USBError as e:
            if e.errno == 16:  # Resource busy
                print("Device busy, resetting...")
                self.dev.reset()
                time.sleep(3)  # Device needs time to re-enumerate after reset
                # Re-find device after reset (it re-enumerates)
                self.dev = None
                for pid in PRODUCT_IDS:
                    self.dev = usb.core.find(idVendor=VENDOR_ID, idProduct=pid)
                    if self.dev:
                        break
                if self.dev is None:
                    raise RuntimeError("Device lost after reset")
                self.dev.set_configuration()
            else:
                raise

        usb.util.claim_interface(self.dev, 0)

        # Flush any stale data from USB buffers
        try:
            while True:
                self.dev.read(EP_IN, 4096, timeout=100)
        except:
            pass  # Expected timeout when buffer is empty

        print("Connected!")

    def _build_packet(self, cmd_id, body=b""):
        """Build Jensen protocol packet"""
        self.sequence_id = (self.sequence_id + 1) & 0xFFFFFFFF
        header = bytearray([0x12, 0x34])  # Sync
        header.extend(struct.pack(">H", cmd_id))  # Command ID
        header.extend(struct.pack(">I", self.sequence_id))  # Sequence ID
        header.extend(struct.pack(">I", len(body)))  # Body length
        return bytes(header) + body

    def _send_command(self, cmd_id, body=b"", timeout=5000):
        """Send command to device"""
        packet = self._build_packet(cmd_id, body)
        self.dev.write(EP_OUT, packet, timeout=timeout)
        return self.sequence_id

    def _receive_response(self, timeout=5000):
        """Receive and parse response"""
        start = time.time()
        timeout_s = timeout / 1000.0

        while time.time() - start < timeout_s:
            # Try to read more data
            try:
                data = self.dev.read(EP_IN, 4096, timeout=min(1000, int((timeout_s - (time.time() - start)) * 1000)))
                self.receive_buffer.extend(data)
            except usb.core.USBTimeoutError:
                if len(self.receive_buffer) < 12:
                    continue

            # Need at least header
            if len(self.receive_buffer) < 12:
                continue

            # Check for sync marker
            if self.receive_buffer[0] != 0x12 or self.receive_buffer[1] != 0x34:
                # Find next sync marker
                idx = self.receive_buffer.find(b'\x12\x34')
                if idx > 0:
                    self.receive_buffer = self.receive_buffer[idx:]
                elif idx == -1:
                    self.receive_buffer.clear()
                continue

            # Parse header
            cmd_id = struct.unpack(">H", self.receive_buffer[2:4])[0]
            seq_id = struct.unpack(">I", self.receive_buffer[4:8])[0]
            body_len = struct.unpack(">I", self.receive_buffer[8:12])[0]

            total_len = 12 + body_len

            # Wait for complete packet
            while len(self.receive_buffer) < total_len and time.time() - start < timeout_s:
                try:
                    data = self.dev.read(EP_IN, 4096, timeout=1000)
                    self.receive_buffer.extend(data)
                except usb.core.USBTimeoutError:
                    break

            if len(self.receive_buffer) >= total_len:
                body = bytes(self.receive_buffer[12:total_len])
                self.receive_buffer = self.receive_buffer[total_len:]
                return {"id": cmd_id, "sequence": seq_id, "body": body}

        return None

    def get_device_info(self):
        """Get device information"""
        self._send_command(CMD_GET_DEVICE_INFO)
        resp = self._receive_response()
        if resp and resp["body"]:
            try:
                info = resp["body"].decode("utf-8", errors="ignore")
                return info
            except:
                return resp["body"].hex()
        return None

    def get_file_count(self):
        """Get number of recordings"""
        self._send_command(CMD_GET_FILE_COUNT)
        resp = self._receive_response()
        if resp and resp["body"]:
            if len(resp["body"]) >= 4:
                count = struct.unpack(">I", resp["body"][:4])[0]
                return count
        return 0

    def get_file_list(self):
        """Get list of recordings - parses Jensen protocol file list format"""
        self._send_command(CMD_GET_FILE_LIST)
        chunks = []

        # Collect all response chunks
        while True:
            resp = self._receive_response(timeout=5000)
            if not resp:
                break
            if resp["id"] == CMD_GET_FILE_LIST:
                if len(resp["body"]) == 0:
                    break
                chunks.append(resp["body"])

        if not chunks:
            return []

        # Combine chunks
        data = b"".join(chunks)
        files = []
        offset = 0

        # Check for header marker 0xFFFF
        if len(data) >= 6 and data[0] == 0xFF and data[1] == 0xFF:
            file_count = struct.unpack(">I", data[2:6])[0]
            print(f"File list header: {file_count} files expected")
            offset = 6

        # Parse file entries
        while offset < len(data):
            try:
                if offset + 4 > len(data):
                    break

                # Version (1 byte)
                version = data[offset]
                offset += 1

                # Name length (3 bytes, big-endian)
                if offset + 3 > len(data):
                    break
                name_len = struct.unpack(">I", b'\x00' + data[offset:offset+3])[0]
                offset += 3

                if offset + name_len > len(data):
                    break

                # Filename
                filename = data[offset:offset+name_len].rstrip(b'\x00').decode('ascii', errors='ignore')
                offset += name_len

                # File length (4 bytes)
                if offset + 4 > len(data):
                    break
                file_length = struct.unpack(">I", data[offset:offset+4])[0]
                offset += 4

                # Skip 6 bytes + 16 byte signature
                offset += 6 + 16

                files.append({
                    "name": filename,
                    "length": file_length,
                    "version": version,
                })

            except (struct.error, IndexError) as e:
                print(f"Parse error at offset {offset}: {e}")
                break

        return files

    def download_file(self, filename, output_path, file_length=None, progress_callback=None):
        """Download a recording by filename

        Args:
            filename: Name of file on device
            output_path: Local path to save file
            file_length: Optional expected file length (for progress)
            progress_callback: Optional callback(percent) for progress updates
        """
        print(f"Downloading: {filename}")

        # Request file transfer with filename
        self._send_command(CMD_TRANSFER_FILE, filename.encode('ascii', errors='ignore'))

        data_chunks = []
        total_bytes = 0
        empty_count = 0
        start_time = time.time()
        timeout_s = 180  # 3 minute timeout

        while time.time() - start_time < timeout_s:
            # Read raw USB data directly
            try:
                raw_data = self.dev.read(EP_IN, 8192, timeout=5000)
                self.receive_buffer.extend(raw_data)
                empty_count = 0
            except usb.core.USBTimeoutError:
                empty_count += 1
                if empty_count > 10:
                    break
                continue

            # Parse packets from buffer
            while len(self.receive_buffer) >= 12:
                # Check for sync
                if self.receive_buffer[0] != 0x12 or self.receive_buffer[1] != 0x34:
                    idx = self.receive_buffer.find(b'\x12\x34')
                    if idx > 0:
                        self.receive_buffer = self.receive_buffer[idx:]
                    else:
                        self.receive_buffer.clear()
                    break

                cmd_id = struct.unpack(">H", self.receive_buffer[2:4])[0]
                body_len = struct.unpack(">I", self.receive_buffer[8:12])[0]

                if cmd_id != CMD_TRANSFER_FILE:
                    self.receive_buffer = self.receive_buffer[12:]
                    continue

                # Extract body - handle case where body_len is chunk size
                available = len(self.receive_buffer) - 12
                chunk_size = min(body_len, available)

                if chunk_size > 0:
                    chunk = bytes(self.receive_buffer[12:12+chunk_size])
                    data_chunks.append(chunk)
                    total_bytes += len(chunk)
                    self.receive_buffer = self.receive_buffer[12+chunk_size:]

                    if file_length and file_length > 0:
                        pct = (total_bytes / file_length * 100)
                        print(f"\r  Progress: {total_bytes:,}/{file_length:,} bytes ({pct:.1f}%)", end="", flush=True)
                        if progress_callback:
                            progress_callback(pct)
                        if total_bytes >= file_length:
                            break
                else:
                    break

            if file_length and total_bytes >= file_length:
                break

        print()

        if data_chunks:
            file_data = b"".join(data_chunks)
            with open(output_path, "wb") as f:
                f.write(file_data)
            print(f"  Saved: {output_path} ({len(file_data):,} bytes)")
            if progress_callback:
                progress_callback(100)
            return True
        print(f"  Failed: no data received")
        return False

    def delete_file(self, filename):
        """Delete a recording from the device"""
        print(f"Deleting: {filename}")
        self._send_command(CMD_DELETE_FILE, filename.encode('ascii', errors='ignore'))
        resp = self._receive_response(timeout=5000)
        if resp:
            print(f"  Delete response: cmd={resp['id']}")
            return True
        return False

    def download_all(self, output_dir, limit=None):
        """Download all recordings (or up to limit)"""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        files = self.get_file_list()
        print(f"Found {len(files)} recording(s)")

        if not files:
            return []

        if limit:
            files = files[:limit]
            print(f"Downloading first {limit} files")

        downloaded = []
        for i, file_info in enumerate(files):
            src_filename = file_info.get("name", f"recording_{i}")
            file_length = file_info.get("length", 0)

            # .hda files are actually MP3 format
            out_filename = src_filename.replace('.hda', '.mp3')

            output_path = output_dir / out_filename
            print(f"\n[{i+1}/{len(files)}] ", end="")
            if self.download_file(src_filename, str(output_path), file_length=file_length):
                downloaded.append(str(output_path))

        return downloaded

    def disconnect(self):
        """Disconnect from device"""
        if self.dev:
            try:
                usb.util.release_interface(self.dev, 0)
            except:
                pass
            try:
                usb.util.dispose_resources(self.dev)
            except:
                pass
            self.dev = None
            print("Disconnected")


def main():
    output_dir = sys.argv[1] if len(sys.argv) > 1 else "./recordings"

    extractor = HiDockExtractor()

    try:
        print("="*50)
        print("HiDock Recording Extractor")
        print("="*50)

        extractor.connect()

        info = extractor.get_device_info()
        print(f"Device info: {info}")

        downloaded = extractor.download_all(output_dir)

        if downloaded:
            print(f"\nDownloaded {len(downloaded)} file(s):")
            for f in downloaded:
                print(f"  - {f}")
        else:
            print("\nNo files downloaded")

    except Exception as e:
        print(f"Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        extractor.disconnect()


if __name__ == "__main__":
    main()
