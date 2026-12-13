import unittest
from unittest.mock import patch
from vmops import ProcessMeter


class MeterTest(unittest.TestCase):
    def test_rates(self):
        meter = ProcessMeter()
        with patch('vmops.os.cpu_count', return_value=4), patch('vmops.process_sample') as sample:
            for n in range(70):
                sample.return_value = (n, 32 << 20, n << 20, n << 21)
                result = meter.sample(None, n)
                if not n:
                    self.assertEqual(result, {})
            self.assertEqual(result['History'], [25]*60)
            self.assertEqual((result['Resident'],result['Reads'],result['Writes']), (32,1,2))
            sample.side_effect = OSError()
            self.assertEqual(meter.sample(None, 71), {})
