import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from geometry_msgs.msg import PoseStamped, TwistStamped, Vector3
from std_msgs.msg import Bool, String  # 🌟 เปลี่ยนมารับ String แทน ArucoMarkers
from nav2_msgs.action import NavigateToPose
from enum import Enum
import math

class MissionState(Enum):
    INIT = 0
    NAV_TO_A = 1
    CHECK_ID_A = 2
    DOCKING_A = 3
    CHARGING_A = 4
    UNDOCKING_A = 5
    NAV_TO_B = 6
    CHECK_ID_B = 7
    DOCKING_B = 8
    CHARGING_B = 9
    UNDOCKING_B = 10
    WAITING_FOR_NAV = 99

class MissionControlNode(Node):
    def __init__(self):
        super().__init__('mission_control_node')

        # ── 1. ตั้งค่า Waypoint และชื่อสถานีเป้าหมาย ───────────────────────────
        # 🎯 เอาพิกัดจาก RViz2 (Position X, Y และ Angle) มาใส่ตรงนี้ครับ
        self.waypoint_b = self.create_pose(x=-2.1245, y=1.6124, yaw=-1.6553) # หน้าแท่นฝั่งบน
        self.waypoint = self.create_pose(x=-1.7430, y=-0.5356, yaw=1.5436)
        
        # 🎯 ตั้งชื่อสถานีให้ตรงกับที่ Wizard เขียนไว้ในฐานข้อมูล
        self.target_station_a = "Cyan_CS1_Input"   
        self.target_station_b = "Magenta_CS1_Input"

        # ── 2. Publishers & Subscribers & Action Clients ──────────────────────
        self.nav_client = ActionClient(self, NavigateToPose, 'navigate_to_pose')
        
        self.enable_pid_pub = self.create_publisher(Bool, '/enable_docking', 10)
        self.cmd_vel_pub = self.create_publisher(TwistStamped, '/cmd_vel', 10)
        
        # รับระยะจาก Lidar เพื่อดูว่า PID จอดเสร็จหรือยัง
        self.station_vector_sub = self.create_subscription(Vector3, '/station_vector', self.vector_callback, 10)
        self.current_distance_x = 999.0

        # 🌟 รับชื่อสถานีจาก The Perception Wizard
        self.station_name_sub = self.create_subscription(String, '/current_station_name', self.station_name_callback, 10)
        self.current_visible_station = ""

        # ── 3. State Machine Variables ────────────────────────────────────────
        self.state = MissionState.INIT
        self.next_state = MissionState.INIT
        self.state_start_time = 0.0

        # รัน State Machine Loop 10Hz
        self.timer = self.create_timer(0.1, self.state_machine_loop)

        self.get_logger().info('🚀 Mission Control is READY! Waiting for Nav2 Server...')
        self.nav_client.wait_for_server()
        self.get_logger().info('✅ Nav2 Server is UP! Starting Mission...')
        self.state = MissionState.NAV_TO_A

    # ── 🧠 State Machine Loop ─────────────────────────────────────────────────
    def state_machine_loop(self):
        now = self.get_clock().now().nanoseconds / 1e9

        # ------------------- สถานี A -------------------
        if self.state == MissionState.NAV_TO_A:
            self.get_logger().info(f'🗺️ Navigating to {self.target_station_a}...')
            self.current_visible_station = "" # เคลียร์ความจำเก่าก่อนเริ่มวิ่ง
            self.send_nav_goal(self.waypoint_a)
            self.next_state = MissionState.CHECK_ID_A
            self.state = MissionState.WAITING_FOR_NAV

        elif self.state == MissionState.CHECK_ID_A:
            # 🌟 เช็คว่าชื่อสถานีที่กล้องเห็น ตรงกับเป้าหมายของเราไหม
            if self.current_visible_station == self.target_station_a:
                self.get_logger().info(f'🎯 Confirmed {self.target_station_a}! Commencing Docking...')
                self.publish_enable_pid(True)
                self.state = MissionState.DOCKING_A
            else:
                self.get_logger().warn(f'👀 Looking for {self.target_station_a}... (Currently seeing: {self.current_visible_station or "Nothing"})', throttle_duration_sec=2.0)

        elif self.state == MissionState.DOCKING_A:
            if self.current_distance_x < 0.055:  # เข้าใกล้กว่า 5.5 cm
                self.get_logger().info('🔋 Docking Complete! Starting charge...')
                self.state_start_time = now
                self.state = MissionState.CHARGING_A

        elif self.state == MissionState.CHARGING_A:
            if (now - self.state_start_time) > 5.0: # รอ 5 วิ
                self.get_logger().info('⚡ Action complete. Undocking...')
                self.publish_enable_pid(False)  # ปิด PID
                self.state_start_time = now
                self.state = MissionState.UNDOCKING_A

        elif self.state == MissionState.UNDOCKING_A:
            self.publish_reverse_velocity()
            if (now - self.state_start_time) > 3.0: # ถอยหลัง 3 วิ
                self.publish_stop()
                self.state = MissionState.NAV_TO_B

        # ------------------- สถานี B -------------------
        elif self.state == MissionState.NAV_TO_B:
            self.get_logger().info(f'🗺️ Navigating to {self.target_station_b}...')
            self.current_visible_station = "" # เคลียร์ความจำเก่าก่อนเริ่มวิ่ง
            self.send_nav_goal(self.waypoint_b)
            self.next_state = MissionState.CHECK_ID_B
            self.state = MissionState.WAITING_FOR_NAV

        elif self.state == MissionState.CHECK_ID_B:
            # 🌟 เช็คชื่อเป้าหมายที่ 2
            if self.current_visible_station == self.target_station_b:
                self.get_logger().info(f'🎯 Confirmed {self.target_station_b}! Commencing Docking...')
                self.publish_enable_pid(True)
                self.state = MissionState.DOCKING_B
            else:
                self.get_logger().warn(f'👀 Looking for {self.target_station_b}... (Currently seeing: {self.current_visible_station or "Nothing"})', throttle_duration_sec=2.0)

        elif self.state == MissionState.DOCKING_B:
            if self.current_distance_x < 0.055:
                self.get_logger().info('🔋 Docking Complete! Starting charge...')
                self.state_start_time = now
                self.state = MissionState.CHARGING_B

        elif self.state == MissionState.CHARGING_B:
            if (now - self.state_start_time) > 5.0:
                self.get_logger().info('⚡ Action complete. Undocking...')
                self.publish_enable_pid(False)  
                self.state_start_time = now
                self.state = MissionState.UNDOCKING_B

        elif self.state == MissionState.UNDOCKING_B:
            self.publish_reverse_velocity()
            if (now - self.state_start_time) > 3.0:
                self.publish_stop()
                self.state = MissionState.NAV_TO_A  # วนลูปกลับไปที่ A ใหม่!

        elif self.state == MissionState.WAITING_FOR_NAV:
            pass

    # ── ฟังก์ชันตัวช่วยต่างๆ ───────────────────────────────────────────────────

    def send_nav_goal(self, pose):
        goal_msg = NavigateToPose.Goal()
        goal_msg.pose = pose
        send_goal_future = self.nav_client.send_goal_async(goal_msg)
        send_goal_future.add_done_callback(self.nav_goal_response_callback)

    def nav_goal_response_callback(self, future):
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.get_logger().error('❌ Nav2 rejected the goal!')
            return
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(self.nav_result_callback)

    def nav_result_callback(self, future):
        self.get_logger().info('✅ Arrived at Waypoint!')
        self.state = self.next_state

    # 🌟 ฟังก์ชันรับชื่อสถานีจากโหนดของ Wizard
    def station_name_callback(self, msg):
        self.current_visible_station = msg.data

    def vector_callback(self, msg):
        self.current_distance_x = abs(msg.x)

    def publish_enable_pid(self, is_enable):
        msg = Bool()
        msg.data = is_enable
        self.enable_pid_pub.publish(msg)

    def publish_reverse_velocity(self):
        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'
        cmd.twist.linear.x = -0.15
        self.cmd_vel_pub.publish(cmd)

    def publish_stop(self):
        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'
        self.cmd_vel_pub.publish(cmd)

    def create_pose(self, x, y, yaw):
        pose = PoseStamped()
        pose.header.frame_id = 'map'
        pose.pose.position.x = float(x)
        pose.pose.position.y = float(y)
        pose.pose.orientation.z = math.sin(yaw / 2.0)
        pose.pose.orientation.w = math.cos(yaw / 2.0)
        return pose

def main(args=None):
    rclpy.init(args=args)
    node = MissionControlNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()