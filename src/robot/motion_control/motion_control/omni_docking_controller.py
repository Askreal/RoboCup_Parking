import rclpy
from rclpy.node import Node
from geometry_msgs.msg import TwistStamped, Vector3
from std_msgs.msg import Bool   # 🌟 นำเข้าชนิดข้อความ Bool สำหรับสวิตช์เปิด/ปิด
import math
from docking_stopwatch import DockingStopwatch

class OmniDockingController(Node):
    def __init__(self):
        super().__init__('omni_docking_controller')

        # ── 🌟 State ควบคุมการเปิด/ปิด ───────────────────────────────────────
        self.is_enabled = False  # เริ่มต้นให้ "ปิด" ไว้ก่อน เพื่อให้ Nav2 ขับได้
        self.docking_complete = False
        self.stopwatch = DockingStopwatch(logger=self.get_logger())


        # ── Publishers & Subscribers ──────────────────────────────────────────
        self.cmd_pub = self.create_publisher(TwistStamped, '/cmd_vel', 10)
        
        self.error_sub = self.create_subscription(
            Vector3,
            '/station_vector',
            self.error_callback,
            10
        )

        # 🌟 สวิตช์กุญแจรถ (รับค่า True/False เพื่อเปิด/ปิดการทำงาน)
        self.enable_sub = self.create_subscription(
            Bool,
            '/enable_docking',
            self.enable_callback,
            10
        )
        
        # ── PID Gains ─────────────────────────────────────────────────────────
        self.kp_x   = 0.5;  self.ki_x   = 0.01;  self.kd_x   = 0.05
        self.kp_y   = 1.2;  self.ki_y   = 0.01;  self.kd_y   = 0.05
        self.kp_yaw = 0.8;  self.ki_yaw = 0.02;  self.kd_yaw = 0.1

        # ── Velocity Limits ───────────────────────────────────────────────────
        self.max_linear  = 0.3    # m/s
        self.max_angular = 0.5    # rad/s
        self.min_vel_x   = 0.08   
        self.min_vel_y   = 0.06   

        # ── Deadband ──────────────────────────────────────────────────────────
        self.deadband_xy  = 0.008
        self.deadband_yaw = 0.01

        # ── Phase Thresholds & Speed ──────────────────────────────────────────
        self.phase_1_threshold = 0.50
        self.phase_2_threshold = 0.40
        self.phase_3_threshold = 0.15

        self.x_speed_phase1 = self.max_linear           
        self.x_speed_phase2 = self.max_linear * 0.3     
        self.x_speed_phase3 = self.max_linear * 0.3     
        self.x_speed_phase4 = self.max_linear * 0.15    

        # ── Docking Settings ──────────────────────────────────────────────────
        self.goal_x = 0.05    
        
        self.gate_y   = 0.015   
        self.gate_yaw = 0.15
        self.gate_pass_required = 3   
        
        self.bailout_y      = 0.05    
        self.bailout_yaw    = 0.20    
        self.backup_target  = 0.20    

        # ── PID State ─────────────────────────────────────────────────────────
        self.integral_limit = 0.3
        self.dt = 0.05
        self.reset_internal_states() # 🌟 แยกฟังก์ชัน Reset ออกมาเพื่อให้เคลียร์ค่าได้ตอนถูกเปิดใหม่

        # ── Watchdog ──────────────────────────────────────────────────────────
        self.watchdog_timeout = 0.5
        self.last_msg_time = self.get_clock().now()
        self.watchdog_timer = self.create_timer(0.1, self.watchdog_callback)

        self.get_logger().info('✅ Omni Docking Controller Ready! (Currently DISABLED, waiting for Nav2)')

    # ── 🌟 ฟังก์ชันจัดการสวิตช์เปิด/ปิด ─────────────────────────────────────────
    def enable_callback(self, msg: Bool):
        if msg.data and not self.is_enabled:
            # เปลี่ยนจาก ปิด -> เปิด
            self.get_logger().info('🟢 PID Docking ENABLED! Taking control from Nav2.')
            self.reset_internal_states()  # ล้างค่าเก่าทิ้งให้หมด เริ่มต้นใหม่แบบคลีนๆ
            self.is_enabled = True
            self.is_enabled = True
            self.stopwatch.start() 
        
        elif not msg.data and self.is_enabled:
            # เปลี่ยนจาก เปิด -> ปิด
            self.get_logger().info('🔴 PID Docking DISABLED! Yielding control back to Nav2.')
            self.is_enabled = False
            self.publish_stop() # เบรกหุ่นให้หยุดนิ่งก่อนคืนพวงมาลัยให้ Nav2

    # ── 🌟 ฟังก์ชันล้างความจำ ───────────────────────────────────────────────────
    def reset_internal_states(self):
        """ รีเซ็ตค่าสะสมต่างๆ ของ PID และระบบประตู เพื่อเตรียมเข้าจอดรอบใหม่ """
        self.integral   = [0.0, 0.0, 0.0]
        self.prev_error = [0.0, 0.0, 0.0]
        self.gate_pass_count = 0
        self.gate_committed  = False
        self.backing_up      = False
        self.docking_complete = False

    # ─────────────────────────────────────────────────────────────────────────
    def error_callback(self, msg):
        # 🌟 ถ้าสวิตช์ปิดอยู่ หรือจอดเสร็จแล้ว ให้เมินข้อความนี้ไปเลย! (ไม่แย่ง Nav2 ส่ง cmd_vel)
        if not self.is_enabled or self.docking_complete:
            return

        self.last_msg_time = self.get_clock().now()
        current_x = abs(msg.x)

        # ── 1. Docking complete check ─────────────────────────────────────────
        if current_x < self.goal_x:
            self.get_logger().info('🎯 Docking Complete!')
            self.docking_complete = True
            elapsed = self.stopwatch.stop() # ← stop and log time
            self.get_logger().info(
                f'🎯 Docking Complete in {DockingStopwatch.format(elapsed)}'
                f' | Sessions: {self.stopwatch.session_count}'
                f' | Best: {DockingStopwatch.format(self.stopwatch.best_time)}'
            )
            self.publish_stop()
            self.publish_stop()
            # ส่งค้างไว้แบบนี้ State Machine (ผู้จัดการ) จะเป็นคนรับรู้เองว่าจอดเสร็จแล้ว แล้วสั่ง Disable เราทีหลัง
            return

        # ── 2. Bailout check ──────────────────────────────────────────────────
        if (current_x < self.phase_3_threshold and
                not self.gate_committed and
                (abs(msg.y) > self.bailout_y or abs(msg.z) > self.bailout_yaw)):
            self.backing_up = True
            self.gate_pass_count = 0
            self.get_logger().warn(f'🔴 Trapped! Backing up. Y={msg.y:.3f}, Yaw={msg.z:.3f}')

        # ── 3. Backing up mode ────────────────────────────────────────────────
        if self.backing_up:
            if current_x < self.backup_target:
                cmd = TwistStamped()
                cmd.header.stamp = self.get_clock().now().to_msg()
                cmd.header.frame_id = 'base_link'
                cmd.twist.linear.x = -self.x_speed_phase3   # reverse
                self.cmd_pub.publish(cmd)
                return
            else:
                self.backing_up = False
                self.get_logger().info('✅ Backed up, resuming alignment.')

        # ── 4. Deadband ───────────────────────────────────────────────────────
        error_x   = msg.x   if abs(msg.x) >= self.deadband_xy  else 0.0
        error_y   = msg.y   if abs(msg.y) >= self.deadband_xy  else 0.0
        error_yaw = msg.z   if abs(msg.z) >= self.deadband_yaw else 0.0

        # ── 5. PID calculation ────────────────────────────────────────────────
        errors  = [error_x, error_y, error_yaw]
        gains_p = [self.kp_x,   self.kp_y,   self.kp_yaw]
        gains_i = [self.ki_x,   self.ki_y,   self.ki_yaw]
        gains_d = [self.kd_x,   self.kd_y,   self.kd_yaw]

        outputs = []
        for i in range(3):
            self.integral[i] += errors[i] * self.dt
            self.integral[i] = max(min(self.integral[i], self.integral_limit),
                                   -self.integral_limit)
            derivative = (errors[i] - self.prev_error[i]) / self.dt
            outputs.append(gains_p[i] * errors[i]
                         + gains_i[i] * self.integral[i]
                         + gains_d[i] * derivative)
        self.prev_error = errors

        # ── 6. Phase logic ────────────────────────────────────────────────────
        if current_x > self.phase_1_threshold:
            phase = 1; x_limit = self.x_speed_phase1
            outputs[1] = 0.0; outputs[2] = 0.0
            self.integral[1] = 0.0; self.integral[2] = 0.0

        elif current_x > self.phase_2_threshold:
            phase = 2; x_limit = self.x_speed_phase2
            outputs[1] = 0.0
            self.integral[1] = 0.0

        elif current_x > self.phase_3_threshold:
            phase = 3; x_limit = self.x_speed_phase3

        else:
            if self.gate_committed:
                phase = 4; x_limit = self.x_speed_phase4
                outputs[1] = 0.0; outputs[2] = 0.0
                self.integral[1] = 0.0; self.integral[2] = 0.0
            else:
                y_ready   = abs(error_y)   < self.gate_y
                yaw_ready = abs(error_yaw) < self.gate_yaw

                if y_ready and yaw_ready: self.gate_pass_count += 1
                else: self.gate_pass_count = 0

                if self.gate_pass_count >= self.gate_pass_required:
                    self.gate_committed = True
                    phase = 4; x_limit = self.x_speed_phase4
                    outputs[1] = 0.0; outputs[2] = 0.0
                    self.integral[1] = 0.0; self.integral[2] = 0.0
                    self.get_logger().info('🔒 Gate committed — blind docking!')
                else:
                    phase = 3; x_limit = 0.0

        # ── 7. Build command ──────────────────────────────────────────────────
        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'

        cmd.twist.linear.x  = self._clamp(outputs[0], x_limit)
        cmd.twist.linear.y  = self._clamp(outputs[1], self.max_linear)
        cmd.twist.angular.z = self._clamp(outputs[2], self.max_angular)

        # ── 8. Overcome motor deadzone ────────────────────────────────────────
        if phase == 3 and x_limit == 0.0 and abs(cmd.twist.linear.y) > 0.001:
            cmd.twist.linear.y = math.copysign(max(abs(cmd.twist.linear.y), self.min_vel_y), cmd.twist.linear.y)

        if phase == 4 and abs(cmd.twist.linear.x) > 0.001:
            cmd.twist.linear.x = math.copysign(max(abs(cmd.twist.linear.x), self.min_vel_x), cmd.twist.linear.x)

        # ── 9. Publish ────────────────────────────────────────────────────────
        self.cmd_pub.publish(cmd)

    # ─────────────────────────────────────────────────────────────────────────
    def watchdog_callback(self):
        # 🌟 ถ้าระบบโดนปิดอยู่ หรือจอดเสร็จแล้ว ไม่ต้องสน Watchdog
        if not self.is_enabled or self.docking_complete:
            return
            
        elapsed = (self.get_clock().now() - self.last_msg_time).nanoseconds / 1e9
        if elapsed > self.watchdog_timeout:
            self.get_logger().debug(f'⚠️ No message for {elapsed:.1f}s — stopping.')
            self.publish_stop()

    def publish_stop(self):
        if rclpy.ok():
            cmd = TwistStamped()
            cmd.header.stamp = self.get_clock().now().to_msg()
            cmd.header.frame_id = 'base_link'
            self.cmd_pub.publish(cmd)

    @staticmethod
    def _clamp(value: float, limit: float) -> float:
        return max(min(value, limit), -limit)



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