import rclpy
from rclpy.node import Node
from ros2_aruco_interfaces.msg import ArucoMarkers
from std_msgs.msg import String

class StationIdentifierNode(Node):
    def __init__(self):
        super().__init__('station_identifier_node')
        
        # 1. Subscriber: ฟังข้อมูล ArUco จากกล้องอย่างเดียว
        self.subscription = self.create_subscription(
            ArucoMarkers,
            '/aruco_markers',
            self.callback,
            10)
            
        # 2. Publisher: สร้างช่องทางส่งข้อมูลชื่อสถานี
        self.name_pub_ = self.create_publisher(String, '/current_station_name', 10)
        
        # 3. ฐานข้อมูล ID อ้างอิงตามกติกา RoboCup Logistics League
        self.station_db = {
            # ================= CYAN TEAM (1xx) =================
            102: "Cyan_CS1_Input",    101: "Cyan_CS1_Output",
            104: "Cyan_CS2_Input",    103: "Cyan_CS2_Output",
            112: "Cyan_RS1_Input",    111: "Cyan_RS1_Output",
            114: "Cyan_RS2_Input",    113: "Cyan_RS2_Output",
            122: "Cyan_BS_Input",     121: "Cyan_BS_Output",
            132: "Cyan_DS_Input",     131: "Cyan_DS_Output",
            142: "Cyan_SS_Input",     141: "Cyan_SS_Output",

            # ================ MAGENTA TEAM (2xx) ================
            202: "Magenta_CS1_Input", 201: "Magenta_CS1_Output",
            204: "Magenta_CS2_Input", 203: "Magenta_CS2_Output",
            212: "Magenta_RS1_Input", 211: "Magenta_RS1_Output",
            214: "Magenta_RS2_Input", 213: "Magenta_RS2_Output",
            222: "Magenta_BS_Input",  221: "Magenta_BS_Output",
            232: "Magenta_DS_Input",  231: "Magenta_DS_Output",
            242: "Magenta_SS_Input",  241: "Magenta_SS_Output"
        }
        
        self.get_logger().info('Perception Wizard is sipping coffee and watching for ArUco IDs...')

    def callback(self, msg):
        # ถ้าไม่เจอป้ายอะไรเลย ให้ข้ามไป
        if not msg.marker_ids:
            return

        # ดึงแค่ ID ออกมาใช้งาน (ไม่สนใจ Pose แล้ว)
        for marker_id in msg.marker_ids:
            
            # แปลง ID เป็นชื่อสถานี
            station_name = self.station_db.get(marker_id, f"Unknown_ID_{marker_id}")
            
            # ส่งข้อความออกไปให้ The Motion Master
            out_msg = String()
            out_msg.data = station_name
            self.name_pub_.publish(out_msg)
            
            # ตะโกนบอกใน Terminal โชว์ผลงานแบบชิลๆ
            self.get_logger().info(f'Marker ID = {marker_id} [{station_name}] ')

def main(args=None):
    rclpy.init(args=args)
    node = StationIdentifierNode()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()
