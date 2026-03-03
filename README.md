The Motion Master has finished the low-level control stack!
1. 🧠 PID Docking Node: Ready to drive the Omni-wheels smoothly. Built-in safety (Watchdog) will stop the robot if it loses signal.
2. 🧭 EKF Fusion: Added robot_localization. The robot now knows its exact position smoothly without TF stuttering!
3. 🔌 Wiring Fixed: Fixed the TwistStamped format to match the real motor board.

🔮 To The Perception Wizard:
My node is waiting for your spell! Please publish your Lidar error data to:
- Topic: `/docking_error`
- Type: `geometry_msgs/msg/Vector3` (x, y, z as yaw)
Once you send it, the robot will drive itself to the goal!
