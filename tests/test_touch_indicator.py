import unittest
from touch_indicator import TouchIndicator

class IndicatorTest(unittest.TestCase):
    def test_restore_previous_setting(self):
        for original in ('null','0','1'):
            i=TouchIndicator('adb','device');state=[original];calls=[]
            def command(*args):
                calls.append(args)
                if args[0]=='am':return '10'
                if args[3]=='get':return state[0]
                state[0]='null' if args[3]=='delete' else args[-1]
                return ''
            i.command=command;i.enable();self.assertEqual(state[0],'1')
            i.close();self.assertEqual(state[0],original)
            i.enable();self.assertEqual(state[0],original)

if __name__=='__main__':unittest.main()
