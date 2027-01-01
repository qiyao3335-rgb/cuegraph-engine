"""Independent direct sums including every offset near FFT size changes."""
import sys
from pathlib import Path
from random import Random
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from alignment import _fft_dots


class PackedCorrelation(unittest.TestCase):
    def test_each_dot_against_integer_products(self):
        rng = Random(527)
        for length, width in [(257,128),(267,256),(301,240),(302,240),
                              (301,45),(302,15),(512,500),(1025,1024),
                              (1114,980),(1115,980),(1115,1040),(1103,201)]:
            for low,high in [(32764,32767),(-32768,32767)]:
                x=[rng.randint(low,high) for _ in range(width)]
                y=[rng.randint(low,high) for _ in range(length)]
                a,b = round(sum(x)/width),round(sum(y)/length)
                wanted = [sum((v-a)*(y[i+j]-b) for i,v in enumerate(x))
                          for j in range(length-width+1)]
                self.assertEqual(list(_fft_dots(x,y,a,b)),wanted,(length,width))


if __name__=="__main__":
    unittest.main()
