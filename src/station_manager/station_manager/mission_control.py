import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from geometry_msgs.msg import PoseStamped, TwistStamped, Vector3
from std_msgs.msg import Bool
from nav2_msgs.action import NavigateToPose
# ⚠️ สมมติว่าใช้ ros2_aruco_interfaces ถ้าของคุณใช้ชื่ออื่นให้แก้ตรงนี้นะครับ
from ros2_aruco_interfaces.msg import ArucoMarkers 
from enum import Enum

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

        # ── 1. ตั้งค่า Waypoint (พิกัดหน้าแท่นชาร์จ) ───────────────────────────
        # 🎯 ต้องเปลี่ยนตัวเลขพวกนี้ให้ตรงกับแผนที่ของคุณใน RViz2 นะครับ!
        self.waypoint_b = self.create_pose(x=-2.1245, y=1.6124, yaw=-1.6553) # หน้าแท่นฝั่งบน
        self.waypoint = self.create_pose(x=-1.7430, y=-0.5356, yaw=1.5436)
        
        self.station_a_id = 1
        self.station_b_id = 2

        # ── 2. Publishers & Subscribers & Action Clients ──────────────────────
        self.nav_client = ActionClient(self, NavigateToPose, 'navigate_to_pose')
        
        self.enable_pid_pub = self.create_publisher(Bool, '/enable_docking', 10)
        self.cmd_vel_pub = self.create_publisher(TwistStamped, '/cmd_vel', 10)
        
        # คอยสอดแนมระยะจาก Lidar เพื่อดูว่า PID จอดเสร็จหรือยัง (X < 0.05)
        self.station_vector_sub = self.create_subscription(Vector3, '/station_vector', self.vector_callback, 10)
        self.current_distance_x = 999.0

        # คอยดูป้าย Aruco
        self.aruco_sub = self.create_subscription(ArucoMarkers, '/aruco_markers', self.aruco_callback, 10)
        self.visible_aruco_ids = []

        # ── 3. State Machine Variables ────────────────────────────────────────
        self.state = MissionState.INIT
        self.next_state = MissionState.INIT
        self.state_start_time = 0.0

        # รัน State Machine Loop ทุกๆ 0.1 วินาที (10Hz)
        self.timer = self.create_timer(0.1, self.state_machine_loop)

        self.get_logger().info('🚀 Mission Control is READY! Waiting for Nav2 Server...')
        self.nav_client.wait_for_server()
        self.get_logger().info('✅ Nav2 Server is UP! Starting Mission...')
        self.state = MissionState.NAV_TO_A

    # ── 🧠 หัวใจหลัก: State Machine Loop ──────────────────────────────────────
    def state_machine_loop(self):
        now = self.get_clock().now().nanoseconds / 1e9

        # ---------------------------------------------------------
        # สเต็ปที่ 1: สั่ง Nav2 วิ่งไปแท่น A
        if self.state == MissionState.NAV_TO_A:
            self.get_logger().info('🗺️ Navigating to Station A...')
            self.send_nav_goal(self.waypoint_a)
            self.next_state = MissionState.CHECK_ID_A
            self.state = MissionState.WAITING_FOR_NAV

        # สเต็ปที่ 2: ถึงที่หมาย เช็คป้าย Aruco ID=1
        elif self.state == MissionState.CHECK_ID_A:
            if self.station_a_id in self.visible_aruco_ids:
                self.get_logger().info('🎯 Found Aruco ID 1! Commencing Docking A...')
                self.publish_enable_pid(True)
                self.state = MissionState.DOCKING_A
            else:
                self.get_logger().warn('👀 Looking for Station A (ID 1)...', throttle_duration_sec=2.0)

        # สเต็ปที่ 3: รอ PID เสียบเข้าจอดจนจบ (เช็คจากระยะ X)
        elif self.state == MissionState.DOCKING_A:
            if self.current_distance_x < 0.055:  # เข้าใกล้กว่า 5.5 cm ถือว่าเสร็จ!
                self.get_logger().info('🔋 Docking A Complete! Starting charge...')
                self.state_start_time = now
                self.state = MissionState.CHARGING_A

        # สเต็ปที่ 4: ชาร์จแบต 5 วินาที
        elif self.state == MissionState.CHARGING_A:
            if (now - self.state_start_time) > 5.0:
                self.get_logger().info('⚡ Charge A complete. Undocking...')
                self.publish_enable_pid(False)  # สั่งปิด PID
                self.state_start_time = now
                self.state = MissionState.UNDOCKING_A

        # สเต็ปที่ 5: ถอยรถออกจากแท่น 3 วินาที
        elif self.state == MissionState.UNDOCKING_A:
            self.publish_reverse_velocity()
            if (now - self.state_start_time) > 3.0:
                self.publish_stop()
                self.state = MissionState.NAV_TO_B

        # ---------------------------------------------------------
        # สเต็ปที่ 6: สั่ง Nav2 วิ่งไปแท่น B
        elif self.state == MissionState.NAV_TO_B:
            self.get_logger().info('🗺️ Navigating to Station B...')
            self.send_nav_goal(self.waypoint_b)
            self.next_state = MissionState.CHECK_ID_B
            self.state = MissionState.WAITING_FOR_NAV

        # สเต็ปที่ 7: ถึงที่หมาย เช็คป้าย Aruco ID=2
        elif self.state == MissionState.CHECK_ID_B:
            if self.station_b_id in self.visible_aruco_ids:
                self.get_logger().info('🎯 Found Aruco ID 2! Commencing Docking B...')
                self.publish_enable_pid(True)
                self.state = MissionState.DOCKING_B
            else:
                self.get_logger().warn('👀 Looking for Station B (ID 2)...', throttle_duration_sec=2.0)

        # สเต็ปที่ 8: รอ PID เสียบเข้าจอด
        elif self.state == MissionState.DOCKING_B:
            if self.current_distance_x < 0.055:
                self.get_logger().info('🔋 Docking B Complete! Starting charge...')
                self.state_start_time = now
                self.state = MissionState.CHARGING_B

        # สเต็ปที่ 9: ชาร์จแบต 5 วินาที
        elif self.state == MissionState.CHARGING_B:
            if (now - self.state_start_time) > 5.0:
                self.get_logger().info('⚡ Charge B complete. Undocking...')
                self.publish_enable_pid(False)  # สั่งปิด PID
                self.state_start_time = now
                self.state = MissionState.UNDOCKING_B

        # สเต็ปที่ 10: ถอยรถออกจากแท่น 3 วินาที แล้ววนกลับไปแท่น A ใหม่!
        elif self.state == MissionState.UNDOCKING_B:
            self.publish_reverse_velocity()
            if (now - self.state_start_time) > 3.0:
                self.publish_stop()
                self.state = MissionState.NAV_TO_A  # 🌟 วนลูปกลับไปเริ่มต้นใหม่!

        elif self.state == MissionState.WAITING_FOR_NAV:
            # รอเงียบๆ จนกว่า Nav2 Action จะทำงานเสร็จ
            pass

    # ── ฟังก์ชันตัวช่วยต่างๆ (Helpers) ─────────────────────────────────────────

    def send_nav_goal(self, pose):
        goal_msg = NavigateToPose.Goal()
        goal_msg.pose = pose
        
        # ส่งเป้าหมายไปหา Nav2 และผูกฟังก์ชันแจ้งเตือนตอนเสร็จ
        send_goal_future = self.nav_client.send_goal_async(goal_msg)
        send_goal_future.add_done_callback(self.nav_goal_response_callback)

    def nav_goal_response_callback(self, future):
        goal_handle = future.result()
        if not goal_handle.accepted:
            self.get_logger().error('❌ Nav2 rejected the goal!')
            return
        # ถ้า Nav2 ยอมรับเป้าหมาย ให้รอจนกว่าจะวิ่งถึง
        result_future = goal_handle.get_result_async()
        result_future.add_done_callback(self.nav_result_callback)

    def nav_result_callback(self, future):
        self.get_logger().info('✅ Arrived at Waypoint!')
        # พอวิ่งถึงที่หมายปุ๊บ ให้ State Machine ไปทำสเต็ปต่อไป (CHECK_ID)
        self.state = self.next_state

    def aruco_callback(self, msg):
        self.visible_aruco_ids = list(msg.marker_ids)

    def vector_callback(self, msg):
        # สอดแนมระยะจาก Lidar เพื่อดูว่า PID วิ่งเข้าใกล้เป้าหมายหรือยัง
        self.current_distance_x = abs(msg.x)

    def publish_enable_pid(self, is_enable):
        msg = Bool()
        msg.data = is_enable
        self.enable_pid_pub.publish(msg)

    def publish_reverse_velocity(self):
        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'
        cmd.twist.linear.x = -0.15  # ถอยหลังด้วยความเร็ว -0.15 m/s
        self.cmd_vel_pub.publish(cmd)

    def publish_stop(self):
        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'
        self.cmd_vel_pub.publish(cmd)

    def create_pose(self, x, y, yaw):
        # แปลง x,y,yaw เป็น PoseStamped สำหรับ Nav2
        pose = PoseStamped()
        pose.header.frame_id = 'map'
        pose.pose.position.x = float(x)
        pose.pose.position.y = float(y)
        # คำนวณ Quaternion จากมุม Yaw (แกน Z)
        import math
        pose.pose.orientation.z = math.sin(yaw / 2.0)
        pose.pose.orientation.w = math.cos(yaw / 2.0)
        return pose

def main(args=None):
    rclpy.init(args=args)
    node = MissionControlNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        node.get_logger().info('Shutting down Mission Control...')
    finally:
        node.destroy_node()
        rclpy.shutdown()

if __name__ == '__main__':
    main()