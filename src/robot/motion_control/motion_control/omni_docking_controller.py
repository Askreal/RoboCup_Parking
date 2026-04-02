# /home/pi/tawanpe_comback/RoboCup_Parking/src/robot/motion_control/motion_control/omni_docking_controller.py
import rclpy
from rclpy.node import Node
# 🎯 เปลี่ยนจาก Twist เป็น TwistStamped
from geometry_msgs.msg import TwistStamped, Vector3
import math

class OmniDockingController(Node):
    def __init__(self):
        super().__init__('omni_docking_controller')

        # Add to __init__
        self.min_vel_x = 0.08  # tune this to just above your motor deadzone

        # ── Publishers & Subscribers ──────────────────────────────────────────
        # 🎯 เปลี่ยนชนิดข้อความเป็น TwistStamped
        self.cmd_pub = self.create_publisher(TwistStamped, '/cmd_vel', 10)
        self.error_sub = self.create_subscription(
            Vector3, 
            '/station_vector', 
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
        self.deadband_xy  = 0.008 
        self.deadband_yaw = 0.01 

        # ── Docking Complete Thresholds (ประตูชัย) ────────────────────────────
        self.goal_x   = 0.069  # (ใช้ค่าเดิมที่คุณตั้งไว้ได้เลยครับ)
        self.goal_y   = 0.012   # ขยายให้กว้างนิดนึง จะได้ประกาศจบงานง่ายขึ้น
        
        # ✅ ขยายประตูแกน Z ให้กว้างระดับ -0.1 ถึง 0.1 ตามที่คุณต้องการ!
        self.goal_yaw = 0.15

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

        # ── Phase Thresholds ──────────────────────────────────
        self.phase_1_threshold = 0.50   # beyond 50cm: X only
        self.phase_2_threshold = 0.40   # 40–50cm: Yaw only  
        self.phase_3_threshold = 0.15   # 15–40cm: Yaw + Y
        self.goal_x            = 0.05   # 5cm: docking complete

        # ── Speed per phase ───────────────────────────────────
        self.x_speed_phase1 = self.max_linear          # full
        self.x_speed_phase2 = self.max_linear * 0.3    # creep
        self.x_speed_phase3 = self.max_linear * 0.3    # creep
        self.x_speed_phase4 = self.max_linear * 0.15   # crawl

        # ── Relax gate thresholds (wider than docking complete thresholds) ──
        self.gate_y   = 0.015   # was goal_y=0.03, but noise is ~0.006
        self.gate_yaw = 0.15    # was goal_yaw=0.10, relax a bit more

        # ── Stability counter: must pass gate N consecutive cycles ──────────
        self.gate_pass_count    = 0
        self.gate_pass_required = 3   # 3 consecutive passes = stable

        # ── Add to __init__ ──────────────────────────────────
        self.bailout_y   = 0.05   # if Y this bad inside phase4 zone → back up
        self.bailout_yaw = 0.20   # if Yaw this bad inside phase4 zone → back up
        self.backup_target = 0.20 # back up to this X distance

        # ── Add state flag ───────────────────────────────────
        self.backing_up = False

        self.get_logger().info('✅ Omni Docking Controller Ready! Waiting for errors...')

    # ─────────────────────────────────────────────────────────────────────────
    def error_callback(self, msg):
        if self.docking_complete:
            return

        self.last_msg_time = self.get_clock().now()

        error_x   = msg.x
        error_y   = msg.y
        error_yaw = msg.z

        # ── Docking complete check ────────────────────────
        if abs(error_x) < self.goal_x:
            self.get_logger().info('🎯 Docking Complete!')
            self.docking_complete = True
            self.publish_stop()
            return

        # ── Deadband ──────────────────────────────────────
        if abs(error_x)   < self.deadband_xy:  error_x   = 0.0
        if abs(error_y)   < self.deadband_xy:  error_y   = 0.0
        if abs(error_yaw) < self.deadband_yaw: error_yaw = 0.0

        # ── PID for all axes ──────────────────────────────
        errors = [error_x, error_y, error_yaw]
        gains_p = [self.kp_x, self.kp_y, self.kp_yaw]
        gains_i = [self.ki_x, self.ki_y, self.ki_yaw]
        gains_d = [self.kd_x, self.kd_y, self.kd_yaw]

        outputs = []
        for i in range(3):
            self.integral[i] += errors[i] * self.dt
            self.integral[i] = max(min(self.integral[i],
                                self.integral_limit), -self.integral_limit)
            derivative = (errors[i] - self.prev_error[i]) / self.dt
            output = (gains_p[i] * errors[i]
                    + gains_i[i] * self.integral[i]
                    + gains_d[i] * derivative)
            outputs.append(output)

        self.prev_error = errors

        # ── In error_callback, BEFORE phase logic ────────────
        current_x = abs(msg.x)

        # Detect trapped condition: inside phase4 zone but badly misaligned
        if (current_x < self.phase_3_threshold and 
            not self.docking_complete and
            (abs(msg.y) > self.bailout_y or abs(msg.z) > self.bailout_yaw)):
            self.backing_up = True
            self.gate_pass_count = 0
            self.get_logger().warn(
                f'🔴 Trapped! Backing up. Y={msg.y:.3f}, Yaw={msg.z:.3f}'
            )

        # ── Backing up mode ──────────────────────────────────
        if self.backing_up:
            if current_x < self.backup_target:
                # Still need to back up — send negative X
                cmd = TwistStamped()
                cmd.header.stamp = self.get_clock().now().to_msg()
                cmd.header.frame_id = 'base_link'
                cmd.twist.linear.x = -self.x_speed_phase3  # reverse
                self.cmd_pub.publish(cmd)
                self.get_logger().warn(f'⏪ Backing up... X={current_x:.3f}')
                return
            else:
                # Reached safe distance — resume normal phases
                self.backing_up = False
                self.get_logger().info('✅ Backed up to safe distance, resuming.')

            # ── Phase Logic ───────────────────────────────────
            current_x = abs(msg.x)
            # if current_x > self.phase_1_threshold:
            #     # Phase I: X only — drive straight toward station
            #     phase = 1
            #     x_limit = self.x_speed_phase1
            #     outputs[1] = 0.0    # kill Y
            #     outputs[2] = 0.0    # kill Yaw
            #     self.integral[1] = 0.0
            #     self.integral[2] = 0.0
            # elif current_x > self.phase_2_threshold:
            #     # Phase II: Yaw only — fix heading, creep forward
            #     phase = 2
            #     x_limit = self.x_speed_phase2
            #     outputs[1] = 0.0    # kill Y
            #     self.integral[1] = 0.0
            # elif current_x > self.phase_3_threshold: 
            #     # Phase III: Yaw + Y — full alignment, still creeping
            #     phase = 3
            #     x_limit = self.x_speed_phase3
            #     # all axes active
            # # ── Phase 4 gate check ───────────────────────────────────────────────
            # else:
            #     y_ready   = abs(error_y)   < self.gate_y
            #     yaw_ready = abs(error_yaw) < self.gate_yaw
            #     if y_ready and yaw_ready:
            #         self.gate_pass_count += 1
            #     else:
            #         self.gate_pass_count = 0   # reset on any failure
            #     if self.gate_pass_count >= self.gate_pass_required:
            #         # ✅ Stably aligned — commit
            #         phase = 4
            #         x_limit = self.x_speed_phase4
            #         outputs[1] = 0.0
            #         outputs[2] = 0.0
            #         self.integral[1] = 0.0
            #         self.integral[2] = 0.0
            #     else:
            #         # Still waiting for stability
            #         phase = 3
            #         x_limit = 0.0
            #         self.get_logger().warn(
            #             f'⚠️ Gate check: {self.gate_pass_count}/{self.gate_pass_required} '
            #             f'Y={error_y:.3f}, Yaw={error_yaw:.3f}'
            #         )
            # Replace gate check block
        if self.gate_pass_count >= self.gate_pass_required:
            # Already committed — don't re-check gate
            phase = 4
            x_limit = self.x_speed_phase4
            outputs[1] = 0.0
            outputs[2] = 0.0
            self.integral[1] = 0.0
            self.integral[2] = 0.0
        else:
            y_ready   = abs(error_y)   < self.gate_y
            yaw_ready = abs(error_yaw) < self.gate_yaw

            if y_ready and yaw_ready:
                self.gate_pass_count += 1
            else:
                self.gate_pass_count = 0

            if self.gate_pass_count >= self.gate_pass_required:
                phase = 4
                x_limit = self.x_speed_phase4
                outputs[1] = 0.0
                outputs[2] = 0.0
            else:
                phase = 3
                x_limit = 0.0
                self.get_logger().warn(
                    f'⚠️ Gate: {self.gate_pass_count}/{self.gate_pass_required} '
                    f'Y={error_y:.3f}, Yaw={error_yaw:.3f}'
                )

        # ── Publish ───────────────────────────────────────

        cmd = TwistStamped()
        cmd.header.stamp = self.get_clock().now().to_msg()
        cmd.header.frame_id = 'base_link'
        cmd.twist.linear.x  = self._clamp(outputs[0], x_limit)
        cmd.twist.linear.y  = self._clamp(outputs[1], self.max_linear)
        cmd.twist.angular.z = self._clamp(outputs[2], self.max_angular)
        
        # In Phase 4 section, after clamping:
        if abs(cmd.twist.linear.x) > 0.001:  
            # PID wants to move
            # inject minimum velocity, preserve direction
            if cmd.twist.linear.x > 0:
                    cmd.twist.linear.x = max(cmd.twist.linear.x, self.min_vel_x)
            else:
                    cmd.twist.linear.x = min(cmd.twist.linear.x, -self.min_vel_x)

        # After computing cmd.twist.linear.x in Phase 4
        if phase == 4 and abs(cmd.twist.linear.x) > 0.001:
            cmd.twist.linear.x = math.copysign(
                max(abs(cmd.twist.linear.x), 0.08),  # tune 0.08 to your motor deadzone
                cmd.twist.linear.x
            )

        self.cmd_pub.publish(cmd) 

        self.get_logger().info(
            f'[Phase {phase}] '
            f'err=({msg.x:.3f}, {msg.y:.3f}, {msg.z:.3f}) → '
            f'cmd=({cmd.twist.linear.x:.3f}, '
            f'{cmd.twist.linear.y:.3f}, '
            f'{cmd.twist.angular.z:.3f})'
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