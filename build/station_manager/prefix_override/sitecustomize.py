import sys
if sys.prefix == '/usr':
    sys.real_prefix = sys.prefix
    sys.prefix = sys.exec_prefix = '/home/pi/tawanpe_comback/RoboCup_Parking/install/station_manager'
