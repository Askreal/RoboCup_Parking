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
        self.cmd_pub = self.create_publisher(TwistStamped, '/cmd_vel', 10)
        self.error_sub = self.create_subscription(
            Vector3, 
            '/docking_error', 
            self.error_callback,  
            10
        )

        # ── PID Gains (tune these on real hardware!) ──────────────────────────
        self.kp_x   = 0.5
        self.kp_y   = 0.5
        self.kp_yaw = 0.8

        self.ki_x   = 0.01   
        self.ki_y   = 0.01
        self.ki_yaw = 0.02

        self.kd_x   = 0.05   
        self.kd_y   = 0.05
        self.kd_yaw = 0.1

        # ── Velocity Limits ───────────────────────────────────────────────────
        self.max_linear  = 0.3   # m/s
        self.max_angular = 0.5   # rad/s

        # ── Deadband (ด่านเมินเฉยต่อ Noise ป้องกันมอเตอร์สั่น) ───────────────────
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
        self.integral_limit = 0.3           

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

        # ── Phase thresholds ──────────────────────────────────
        self.phase_yaw_only  = 0.40   # m  — beyond this: yaw correction only
        self.phase_align     = 0.20   # m  — between 0.20–0.40: Y + Yaw
                                    #      below 0.20: X only (blind dock)

        if current_distance_x > self.phase_yaw_only:  # e.g. 0.40 m
            # Phase 1: Creep forward slowly, focus on Yaw
            x_limit = self.max_linear * 0.3   # only 30% forward speed
            outputs[1] = 0.0                  # no Y correction yet
            # Yaw runs at full gain

        elif current_distance_x > self.phase_align:   # e.g. 0.20 m
            # Phase 2: Medium forward, correct Y + Yaw
            x_limit = self.max_linear * 0.6   # 60% forward speed
            # Y and Yaw both run freely

        else:
            # Phase 3: Gate check
            y_ready   = abs(error_y)   < self.goal_y
            yaw_ready = abs(error_yaw) < self.goal_yaw

            if y_ready and yaw_ready:
                x_limit = self.max_linear     # full speed commit
                outputs[1] = 0.0
                outputs[2] = 0.0
                self.integral[1] = 0.0
                self.integral[2] = 0.0
            else:
                # Hold X, finish aligning
                x_limit = 0.0
                self.get_logger().warn(
                    f'⚠️ Holding X — aligning: '
                    f'Y={error_y:.3f}, Yaw={error_yaw:.3f}'
                )

        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'

        cmd.twist.linear.x  = self._clamp(outputs[0], x_limit)
        cmd.twist.linear.y  = self._clamp(outputs[1], self.max_linear)
        cmd.twist.angular.z = self._clamp(outputs[2], self.max_angular)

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