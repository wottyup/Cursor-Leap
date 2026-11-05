import unittest
from wheel_gesture import wheel_bounds

class WheelGestureTest(unittest.TestCase):
    def test_direction_and_safe_bounds(self):
        for width,height in [(1080,2376),(2376,1080),(20,20)]:
            for x,y in [(0,0),(width,height),(width/2,height/2)]:
                for delta in [-120,120]:
                    x1,y1,x2,y2=wheel_bounds(x,y,delta,width,height)
                    self.assertEqual(x1,x2)
                    self.assertTrue(0<=x1<width and 0<=y1<height and 0<=y2<height)
                    self.assertGreater((y2-y1)*delta,0)

if __name__=='__main__':unittest.main()
