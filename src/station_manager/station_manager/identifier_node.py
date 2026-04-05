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
            self.aruco_callback,
            10)
            
        # 2. Publisher: สร้างช่องทางส่งข้อมูลชื่อสถานี
        self.name_pub_ = self.create_publisher(String, '/current_station_name', 10)
        
        # --- ⏳ เวทมนตร์แห่งความทรงจำ (Debouncing Variables) ---
        self.current_station = "None"
        self.last_seen_time = self.get_clock().now()
        self.memory_timeout = 1.0  # ระยะเวลาจำชื่อสถานี (วินาที) ปรับลดได้ตามต้องการ
        
        # สร้าง Timer ให้ปากท่องชื่อสถานีออกไปตลอดเวลา (10 Hz หรือ ทุกๆ 0.1 วิ)
        self.timer = self.create_timer(0.1, self.timer_callback)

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
        
        self.get_logger().info('Perception Wizard is sipping coffee, with Debounce Spell activated! ☕✨')

    def aruco_callback(self, msg):
        """ ฟังก์ชันนี้ทำงานเฉพาะตอนที่กล้องมองเห็น ArUco (อัปเดตความจำ) """
        if not msg.marker_ids:
            return

        # เลือก ID ตัวแรกสุดที่เห็น (ป้องกันกรณีบังเอิญเห็น 2 ป้ายพร้อมกัน)
        marker_id = msg.marker_ids[0]
        
        # แปลง ID เป็นชื่อสถานี
        station_name = self.station_db.get(marker_id, f"Unknown_ID_{marker_id}")
        
        # จรดปากกาจดชื่อลงสมอง และรีเซ็ตนาฬิกาทราย!
        self.current_station = station_name
        self.last_seen_time = self.get_clock().now()

    def timer_callback(self):
        """ ฟังก์ชันนี้ทำงานตลอดเวลา ไม่แคร์ว่ากล้องจะดับหรือกระพริบ (ตีพิมพ์ค่าส่งให้ Motion) """
        now = self.get_clock().now()
        
        # คำนวณว่าเห็นสถานีครั้งล่าสุดผ่านมากี่วินาทีแล้ว
        time_since_last_seen = (now - self.last_seen_time).nanoseconds / 1e9
        
        out_msg = String()
        
        if time_since_last_seen <= self.memory_timeout:
            # ถ้าย้อนเวลาไปไม่เกิน 1.0 วินาที -> ให้ส่งชื่อที่จำไว้
            out_msg.data = self.current_station
        else:
            # ถ้าหายไปนานกว่า 1.0 วินาที -> ลืมมันซะ
            self.current_station = "None"
            out_msg.data = "None"
            
        # ส่งข้อความให้ Motion Master อย่างเสถียร
        self.name_pub_.publish(out_msg)

def main(args=None):
    rclpy.init(args=args)
    node = StationIdentifierNode()
    rclpy.spin(node)
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()
