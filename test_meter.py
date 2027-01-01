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

    def test_peaks_outlive_chart(self):
        meter = ProcessMeter()
        with patch('vmops.os.cpu_count', return_value=1), patch('vmops.process_sample') as sample:
            for i in range(101):
                sample.return_value=(min(i,1), (512 if i==1 else 32)<<20,0,0)
                result=meter.sample(None,i)
            self.assertEqual(result['Samples'],100)
            self.assertEqual(result['MeanCPU'],1)
            self.assertEqual(result['PeakCPU'],100)
            self.assertEqual(result['PeakMiB'],512)
            self.assertEqual(max(result['History']),0)

    def test_variable_interval_and_io(self):
        meter = ProcessMeter()
        with patch('vmops.os.cpu_count', return_value=1), patch('vmops.process_sample',side_effect=[
            (0,0,0,0),(1,0,3<<20,0),(1,0,0,6<<20)]):
            for now in (0,1,4):
                value=meter.sample(None,now)
        self.assertEqual((value['MeanCPU'],value['HighSeconds']),(25,1))
        self.assertEqual((value['PeakRead'],value['PeakWrite']),(3,2))
