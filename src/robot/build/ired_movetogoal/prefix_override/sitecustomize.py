import sys
if sys.prefix == '/usr':
    sys.real_prefix = sys.prefix
    sys.prefix = sys.exec_prefix = '/home/pp/RoboCup_Parking/src/robot/install/ired_movetogoal'
