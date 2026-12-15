import unittest
import struct
from test_capacity import layout
from manager import growth_plan, check_data_layout


class Growth(unittest.TestCase):
    def test_grow(self):
        h,t,n=layout(16)
        total,old,start,front,back=growth_plan(h,t,64)
        self.assertEqual((total-old,old,start),(48*2097152,n,2048))
        self.assertEqual(struct.unpack_from('<I',front,458)[0],total-1)
        check_data_layout(front,back,total,64)
        growth_plan(front,back,128)

    def test_refuse(self):
        h,t,n=layout(16)
        for a,b,g in [(h,t,8),(h,t,16),(h,t,1025),(h,t[:-2],32),(h,b'X'+t[1:],32)]:
            with self.assertRaises(ValueError):
                growth_plan(a,b,g)
