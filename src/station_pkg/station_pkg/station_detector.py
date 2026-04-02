import rclpy
from rclpy.node import Node
from sensor_msgs.msg import LaserScan
from geometry_msgs.msg import Vector3, Point
from visualization_msgs.msg import Marker
import numpy as np
import math
from sklearn.linear_model import RANSACRegressor, LinearRegression

# ปิด Warning รำคาญใจจาก sklearn
import warnings
warnings.filterwarnings("ignore")

class StationDetector(Node):
    def __init__(self):
        super().__init__('station_detector')
        
        self.subscription = self.create_subscription(LaserScan, '/scan', self.scan_callback, 10)
        self.publisher_ = self.create_publisher(Vector3, '/station_vector', 10)
        self.marker_pub = self.create_publisher(Marker, '/station_marker', 10)
        
        # --- การตั้งค่า (Calibration) ---
        self.robot_offset = 0.19    
        self.min_range = 0.05       
        self.max_range = 2.5        
        self.fov_deg = 50.0         
        self.target_frame = 'laser_frame' 

        # --- ตัวแปรสำหรับ Low-Pass Filter (EMA) ---
        self.alpha = 0.15  # ค่าน้ำหนัก (0.0 - 1.0) ค่าน้อย = นิ่งมากแต่ตามช้า, ค่ามาก = ตามไวแต่แกว่ง
        self.prev_x = None
        self.prev_y = None
        self.prev_z = None

        self.get_logger().info("Station Detector Started (Direct Topic + Low-Pass Filter)")

    def fit_line_to_points(self, points_xy):
        if len(points_xy) < 12: 
            return None
        
        X_feat = points_xy[:, 1].reshape(-1, 1) 
        y_target = points_xy[:, 0]              
        
        ransac = RANSACRegressor(
            estimator=LinearRegression(),
            min_samples=7,
            residual_threshold=0.03, 
            max_trials=50            
        )
        
        try:
            ransac.fit(X_feat, y_target)
            inliers = points_xy[ransac.inlier_mask_]
            
            if len(inliers) < 10:
                return None

            y_min, y_max = inliers[:, 1].min(), inliers[:, 1].max()
            x_min, x_max = inliers[:, 0].min(), inliers[:, 0].max()
            line_width = math.sqrt((y_max - y_min)**2 + (x_max - x_min)**2)

            if not (0.55 <= line_width <= 0.90):
                return None

            centroid_y = np.mean(inliers[:, 1]) 
            centroid_x = ransac.predict([[centroid_y]])[0]
            m = ransac.estimator_.coef_[0]
            heading_err = np.degrees(np.arctan(m))
            
            return centroid_x, centroid_y, heading_err, line_width
        except:
            return None

    def publish_marker(self, cx, cy, herr):
        m = Marker()
        m.header.frame_id = self.target_frame
        m.header.stamp = self.get_clock().now().to_msg()
        m.type = Marker.LINE_STRIP
        m.id = 0
        m.scale.x = 0.02
        m.color.a, m.color.g = 1.0, 1.0
        
        a_rad = math.radians(herr)
        dx, dy = 0.35 * math.sin(a_rad), 0.35 * math.cos(a_rad)
        m.points = [Point(x=float(cx-dx), y=float(cy+dy), z=0.0), 
                    Point(x=float(cx+dx), y=float(cy-dy), z=0.0)]
        self.marker_pub.publish(m)

    def scan_callback(self, msg):
        ranges = np.array(msg.ranges)
        angles = np.linspace(msg.angle_min, msg.angle_max, len(ranges))
        
        mask = (ranges > self.min_range) & (ranges < self.max_range) & \
               (angles > -math.radians(self.fov_deg)) & (angles < math.radians(self.fov_deg))
        
        filtered_ranges = ranges[mask]
        filtered_angles = angles[mask]

        if len(filtered_ranges) < 15:
            # ทางเลือก: ถ้าระยะใกล้มากจนมองไม่เห็น (Blind spot) อาจจะคงค่า prev_x,y,z เดิมส่งไปก่อน
            # แต่เพื่อความปลอดภัย ให้คืนค่ากลับไปเป็น None ถ้าหายไปนานๆ (ในโค้ดนี้ปล่อยผ่านไปก่อน)
            return

        x_pts = filtered_ranges * np.cos(filtered_angles)
        y_pts = filtered_ranges * np.sin(filtered_angles)
        points_np = np.column_stack((x_pts, y_pts))

        result = self.fit_line_to_points(points_np)
        
        if result:
            cx, cy, herr, l_width = result
            
            # 1. ค่าดิบที่ได้จาก RANSAC
            raw_x = float(cx - self.robot_offset) 
            raw_y = float(cy)
            raw_z = float(math.radians(herr))

            # 2. กระบวนการ Low-Pass Filter (EMA)
            if self.prev_x is None:
                self.prev_x = raw_x
                self.prev_y = raw_y
                self.prev_z = raw_z
            else:
                # 1. ตั้งค่า Deadzone (ปรับแต่งได้ตามความเหมาะสม)
                deadzone_dist = 0.015  # 1.5 เซนติเมตร
                deadzone_angle = math.radians(1.5)  # 1.5 องศา

                # 2. เช็คว่าค่าเปลี่ยนไปเกิน Deadzone ไหม? ถ้าไม่เกิน ให้ยึดค่าเดิมไว้
                if abs(raw_x - self.prev_x) < deadzone_dist:
                    raw_x = self.prev_x
                if abs(raw_y - self.prev_y) < deadzone_dist:
                    raw_y = self.prev_y
                if abs(raw_z - self.prev_z) < deadzone_angle:
                    raw_z = self.prev_z

                self.prev_x = (self.alpha * raw_x) + ((1.0 - self.alpha) * self.prev_x)
                self.prev_y = (self.alpha * raw_y) + ((1.0 - self.alpha) * self.prev_y)
                self.prev_z = (self.alpha * raw_z) + ((1.0 - self.alpha) * self.prev_z)

            # 3. ส่ง Topic ที่ถูกกรองแล้วให้ The Motion Master
            vec = Vector3()
            vec.x = float(self.prev_x) 
            vec.y = float(self.prev_y)
            vec.z = float(self.prev_z)
            self.publisher_.publish(vec)

            # 4. แปลงค่ากลับเพื่อใช้วาด Marker สีเขียวให้นิ่งตามไปด้วย
            filtered_cx = self.prev_x + self.robot_offset
            filtered_cy = self.prev_y
            filtered_herr = math.degrees(self.prev_z)
            self.publish_marker(filtered_cx, filtered_cy, filtered_herr)

            self.get_logger().info(f"STATION (Filtered) -> X:{vec.x:.3f}m, Y:{vec.y:.3f}m, Z(Ang):{vec.z:.3f}rad")

def main(args=None):
    rclpy.init(args=args)
    node = StationDetector()
    try: rclpy.spin(node)
    except KeyboardInterrupt: pass
    node.destroy_node()
    rclpy.shutdown()

if __name__ == '__main__':
    main()