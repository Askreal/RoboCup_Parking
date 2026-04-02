import rclpy
from rclpy.node import Node
# 🎯 เปลี่ยนจาก Twist เป็น TwistStamped
from geometry_msgs.msg import TwistStamped, Vector3
import math

class OmniDockingController(Node):
    def __init__(self):
        super().__init__('omni_docking_controller')

        # ── Publishers & Subscribers ──────────────────────────────────────────
        # 🎯 เปลี่ยนชนิดข้อความเป็น TwistStamped
        self.cmd_pub = self.create_publisher(
                TwistStamped, 
                '/cmd_vel', 10)
        self.error_sub = self.create_subscription(
            Vector3, 
            '/station_vector', 
            self.error_callback,  
            10
                )
        # ── PID Gains (V7: The Final Polish) ──────────────────────────────────
        self.kp_x   = 0.30   # 🏆 ลูกรักคนเดิม ห้ามแตะ!
        
        self.kp_y   = 0.30   # 📉 ลดลงนิดนึง เพื่อลดความเกรี้ยวกราด
        self.kp_yaw = 0.30   # 📉 ลดลงจาก 0.40 เพื่อกันไม่ให้มันเหวี่ยงทะลุเป้า

        self.ki_x   = 0.0    
        self.ki_y   = 0.01   # 📉 หรี่ลงครึ่งนึง ให้มันค่อยๆ ดึงกลับแบบผู้ดี
        self.ki_yaw = 0.01   # 📉 หรี่ลงครึ่งนึง ป้องกันอาการคลื่นทะเล

        self.kd_x   = 0.08   # 🏆 ลูกรัก ห้ามแตะ!
        self.kd_y   = 0.0    # 🚫 สั่งประหาร! ปิดโช้คอัพทิ้ง เพื่อฆ่าแถบสีแดงหนาๆ
        self.kd_yaw = 0.0    # 🚫 สั่งประหาร! ปิดทิ้งไปเลย ลดการแกว่งของเซ็นเซอร์
        
        self.get_logger().info("🔥 Running PID Update V7: Noisy Killer")

        # ── Velocity Limits ───────────────────────────────────────────────────
        self.max_linear  = 0.3
        self.max_angular = 0.5

        # ── Add these approach zones ──────────────────────────────────────────
        self.slow_zone   = 0.20   # meters — start slowing down
        self.crawl_zone  = 0.10   # meters — near-contact crawl speed
        self.max_linear_slow  = 0.10  # m/s in slow zone
        self.max_linear_crawl = 0.04  # m/s in crawl zone

        # ── Deadband (ด่านเมินเฉยต่อ Noise ป้องกันมอเตอร์สั่น) ───────────────────
        # ขยายขึ้นมานิดนึง เพื่อฆ่าก้อนสีแดงหนาๆ ทิ้ง หุ่นจะได้ไม่สั่นยุกยิกตอนสไลด์
        self.deadband_xy  = 0.03  
        self.deadband_yaw = 0.05  

        # ── Docking Complete Thresholds (ประตูชัย) ────────────────────────────
        self.goal_x   = 0.069  # (ใช้ค่าเดิมที่คุณตั้งไว้ได้เลยครับ)
        self.goal_y   = 0.03   # ขยายให้กว้างนิดนึง จะได้ประกาศจบงานง่ายขึ้น
        
        # ✅ ขยายประตูแกน Z ให้กว้างระดับ -0.1 ถึง 0.1 ตามที่คุณต้องการ!
        self.goal_yaw = 0.10
        

        # ── PID State ─────────────────────────────────────────────────────────
        self.integral  = [0.0, 0.0, 0.0]   
        self.prev_error = [0.0, 0.0, 0.0]
        self.integral_limit  = 0.3           

        # ── Watchdog: stop robot if perception node dies ──────────────────────
        self.watchdog_timeout = 0.5         
        self.last_msg_time = self.get_clock().now()
        self.watchdog_timer = self.create_timer(0.1, self.watchdog_callback)

        # ── State ─────────────────────────────────────────────────────────────
        self.docking_complete = False
        self.dt = 0.05  
        self.get_logger().info('✅ Omni Docking Controller Ready! Waiting for errors...')

    # ─────────────────────────────────────────────────────────────────────────
    def error_callback(self, msg): # Type hint อาจจะเอาออกหรือใส่ : Vector3 ตามเดิมก็ได้ครับ
        if self.docking_complete:
            return

        self.last_msg_time = self.get_clock().now()

        error_x   = msg.x
        error_y   = msg.y
        error_yaw = msg.z

        # ── 1. Check if docking is complete ───────────────────────────────────
        xy_error = math.hypot(error_x, error_y)
        if abs(error_x) < self.goal_x and abs(error_y) < self.goal_y and abs(error_yaw) < self.goal_yaw:            
            self.get_logger().info('🎯 Docking Complete! Robot stopped.')
            self.docking_complete = True
            self.publish_stop()
            return

        # ── 2. Apply Deadband (ignore noise near zero) ────────────────────────
        if abs(error_x)   < self.deadband_xy:  
            error_x   = 0.0
            # self.get_logger().info("error_x in deadband") # คอมเมนต์ไว้จะได้ไม่รกหน้าจอ
        
        if abs(error_y)   < self.deadband_xy:  
            error_y   = 0.0
            # self.get_logger().info("error_y in deadband") # แก้ชื่อให้ถูก
            
        if abs(error_yaw) < self.deadband_yaw: 
            error_yaw = 0.0
            # self.get_logger().info("error_yaw in deadband") # แก้ชื่อให้ถูก

        errors = [error_x, error_y, error_yaw]

        # ── 3. PID Calculation ────────────────────────────────────────────────
        gains_p = [self.kp_x,   self.kp_y,   self.kp_yaw]
        gains_i = [self.ki_x,   self.ki_y,   self.ki_yaw]
        gains_d = [self.kd_x,   self.kd_y,   self.kd_yaw]

        outputs = []
        for i in range(3):
            self.integral[i] += errors[i] * self.dt
            self.integral[i] = max(min(self.integral[i],  self.integral_limit), -self.integral_limit)
            
            derivative = (errors[i] - self.prev_error[i]) / self.dt
            output = (gains_p[i] * errors[i] + gains_i[i] * self.integral[i] + gains_d[i] * derivative)
            outputs.append(output)

        self.prev_error = errors

        # ── 4. Dynamic speed limit based on X distance ────────────────────────
        # เราใช้ msg.x (ระยะจริง) แทน error_x เพราะ error_x อาจโดน Deadband บังคับเป็น 0 ไปแล้ว
        current_distance_x = abs(msg.x) 

        if current_distance_x < self.crawl_zone:
            effective_max = self.max_linear_crawl   # Very close — crawl
        elif current_distance_x < self.slow_zone:
            # Linear interpolation between crawl and full speed
            t = (current_distance_x - self.crawl_zone) / (self.slow_zone - self.crawl_zone)
            effective_max = self.max_linear_crawl + t * (self.max_linear_slow - self.max_linear_crawl)
        else:
            effective_max = self.max_linear         # Far away — full speed

        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'

        cmd.twist.linear.x  = self._clamp(outputs[0], effective_max)   # ✅ Ramp limited
        cmd.twist.linear.y  = self._clamp(outputs[1], effective_max)   # ✅ Same limit
        cmd.twist.angular.z = self._clamp(outputs[2], self.max_angular)

        # ── 5. ท่าไม้ตาย V8 "หลับตาจอด" (Blind Docking Override) ────────────────
        # ถ้าระยะห่างน้อยกว่า 15 เซนติเมตร (ปรับระยะได้ตามความเหมาะสมของ Lidar คุณ)
        if current_distance_x < 0.15:
            # ห้ามพิมพ์ Log ตรงนี้โดยตรง ไม่งั้นมันจะสแปมหน้าจอรัวๆ (ถ้าจะพิมพ์ให้ใช้ info_once หรือ throttle)
            # สั่งเตะปลั๊ก Y และ Yaw ทิ้ง! ล็อกพวงมาลัยวิ่งตรงอย่างเดียว
            cmd.twist.linear.y = 0.0
            cmd.twist.angular.z = 0.0
            
            # เคลียร์ค่า Integral ทิ้งด้วย เพื่อไม่ให้มันสะสมพลังงานตอนหลับตา
            self.integral[1] = 0.0
            self.integral[2] = 0.0
        # ──────────────────────────────────────────────────────────────────────

        self.cmd_pub.publish(cmd)

        self.get_logger().info(
            f'err=({msg.x:.3f}, {msg.y:.3f}, {msg.z:.3f}) → '
            f'cmd=({cmd.twist.linear.x:.3f}, {cmd.twist.linear.y:.3f}, {cmd.twist.angular.z:.3f})'
        )

    # ─────────────────────────────────────────────────────────────────────────
    def watchdog_callback(self):
        if self.docking_complete:
            return

        elapsed = (self.get_clock().now() - self.last_msg_time).nanoseconds / 1e9
        if elapsed > self.watchdog_timeout:
            self.get_logger().debug(f'⚠️ No error message for {elapsed:.1f}s! Stopping robot.')
            self.publish_stop()

    # ─────────────────────────────────────────────────────────────────────────
    def publish_stop(self):
        if rclpy.ok():
            # 🎯 ตอนสั่งหยุดก็ต้องใส่ Stamp ด้วย!
            cmd = TwistStamped()
            cmd.header.stamp = self.get_clock().now().to_msg()
            cmd.header.frame_id = 'base_link'
            self.cmd_pub.publish(cmd)

    @staticmethod
    def _clamp(value: float, limit: float) -> float:
        return max(min(value, limit), -limit)


# ─────────────────────────────────────────────────────────────────────────────
def main(args=None):
    rclpy.init(args=args)
    node = OmniDockingController()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        node.get_logger().info('Shutting down gracefully...')
    finally:
        if rclpy.ok():
            node.publish_stop()
            node.destroy_node()
            rclpy.shutdown()

if __name__ == '__main__':
    main()
