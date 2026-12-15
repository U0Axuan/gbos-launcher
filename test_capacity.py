import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

import manager
import vmops


def layout(size):
    # Same final partition geometry as the recovery builder. No real OS image needed.
    start = 2048
    sectors = start + size*2097152 + 33
    table = bytearray(16384)
    table[:16] = bytes(range(16))
    table[56:72] = 'userdata'.encode('utf-16le')
    struct.pack_into('<QQ', table, 32, start, sectors-34)

    def header(current, alternate, location):
        h = bytearray(512)
        h[:8] = b'EFI PART'
        struct.pack_into('<II', h, 8, 0x10000, 92)
        struct.pack_into('<QQQQ', h, 24, current, alternate, 34, sectors-34)
        struct.pack_into('<QIII', h, 72, location, 128, 128, zlib.crc32(table))
        struct.pack_into('<I', h, 16, zlib.crc32(h[:92]))
        return h
    return bytes(512)+header(1,sectors-1,2)+table, table+header(sectors-1,1,sectors-33), sectors


class CapacityTests(unittest.TestCase):
    def test_assembly_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/'script.py'
            script.write_bytes(b'    userdata_size = 16 * 1024 * 1024 * 1024\r\n')
            manager.set_data_size(script, 64)
            self.assertIn(b' = 64 *', script.read_bytes())
            for invalid in [True, -1, 12, 1024, '64', 32]:
                with self.assertRaises(ValueError):
                    manager.set_data_size(script, invalid)

    def test_reject_invalid_table(self):
        head, tail, n = layout(32)
        manager.check_data_layout(head, tail, n, 32)
        for offset in (540, 1150, 17000):
            bad = bytearray(head)
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                manager.check_data_layout(bad, tail, n, 32)
        for offset in (20, -490):
            bad = bytearray(tail)
            bad[offset] ^= 1
            with self.assertRaises(ValueError):
                manager.check_data_layout(head, bad, n, 32)
        with self.assertRaises(ValueError):
            manager.check_data_layout(head, tail, n, 16)

    def test_df(self):
        self.assertEqual(vmops.data_usage('Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/block/dm-9 16777216 4194304 12582912 25% /data'), '可用 12.0 GiB / 共 16.0 GiB')
        for text in ('denied','a 1 1 1 0% /system','a 1 0 2 0% /data'):
            self.assertEqual(vmops.data_usage(text),'')

    @unittest.skipUnless(shutil.which('qemu-img'), 'qemu-img not installed')
    def test_real_qcow2_sizes(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            folder = stage/'prepared'
            folder.mkdir()
            def image(*args):
                return subprocess.run(['qemu-img', *args],cwd=folder,check=True,timeout=30,capture_output=True)
            for size in manager.DATA_PRESETS:
                head, tail, n = layout(size)
                with (folder/'fixture.raw').open('wb') as f:
                    f.write(head)
                    f.seek(n*512-len(tail))
                    f.write(tail)
                image('convert','-f','raw','-O','qcow2','fixture.raw','base.qcow2')
                manager.verify_data_image(image,stage,n,size)

    def test_reuse_verified_archive(self):
        import hashlib
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'ruby-recovery.zip'
            data = b'local archive'
            p.write_bytes(data)
            cfg = {'RecoverySource':str(p)}
            self.assertIsNone(manager.shared_archive(cfg))
            self.assertEqual(data,p.read_bytes())
            with patch.object(manager,'DIGEST',hashlib.sha256(data).hexdigest()):
                with manager.shared_archive(cfg) as f:
                    self.assertEqual(data, f.read())
            self.assertEqual(data,p.read_bytes())
