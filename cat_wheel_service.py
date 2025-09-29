#!/usr/bin/env python3
"""
Cat Wheel Speedometer Service with MJPEG Stream Support
Runs as a standalone service and publishes data to Home Assistant via MQTT
"""

import os
import json
import time
import threading
import logging
from datetime import datetime
from dataclasses import dataclass, asdict
from typing import Optional
import signal
import sys
from dotenv import load_dotenv
import cv2
import numpy as np
import requests
import paho.mqtt.client as mqtt

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@dataclass
class CatWheelConfig:
    """Configuration for cat wheel monitoring."""
    esp32_ip: str
    mqtt_host: str
    mqtt_port: int = 1883
    mqtt_user: Optional[str] = None
    mqtt_password: Optional[str] = None
    cat_name: str = "Cat"
    wheel_circumference_mm: float = 1200.0
    num_lines: int = 16
    detection_threshold: float = 500.0  # Number of changed pixels to detect line
    mqtt_topic_prefix: str = "homeassistant/sensor/cat_wheel"
    max_frame_rate: int = 100  # Max frames per second to process
    
    @classmethod
    def from_env(cls):
        """Create config from environment variables."""
        return cls(
            esp32_ip=os.getenv('ESP32_IP', '192.168.1.100'),
            mqtt_host=os.getenv('MQTT_HOST', '192.168.1.50'),
            mqtt_port=int(os.getenv('MQTT_PORT', '1883')),
            mqtt_user=os.getenv('MQTT_USER'),
            mqtt_password=os.getenv('MQTT_PASSWORD'),
            cat_name=os.getenv('CAT_NAME', 'Cat'),
            wheel_circumference_mm=float(os.getenv('WHEEL_CIRCUMFERENCE_MM', '1200')),
            num_lines=int(os.getenv('NUM_LINES', '16')),
            max_frame_rate=int(os.getenv('MAX_FRAME_RATE', '100')),
        )

@dataclass
class CatWheelData:
    """Data structure for cat wheel measurements."""
    speed_meters_per_second: float = 0.0
    speed_mph: float = 0.0
    distance_meters: float = 0.0
    distance_km: float = 0.0
    line_crossings: int = 0
    is_active: bool = False
    session_start: Optional[str] = None
    session_duration_minutes: float = 0.0
    max_speed_session_meters_per_second: float = 0.0
    last_update: str = ""


class ESP32Camera:
    """Handle ESP32 camera operations with MJPEG stream support."""
    
    def __init__(self, config: CatWheelConfig):
        self.config = config
        self.stream_url = f"http://{config.esp32_ip}/stream"
        self.capture_url = f"http://{config.esp32_ip}/capture"
        self.control_url = f"http://{config.esp32_ip}/control"
        
        # Stream state
        self.is_streaming = False
        self.stream_thread = None
        self.current_frame = None
        self.frame_lock = threading.Lock()
        self.stream_response = None
        
        self._configure_camera()
    
    def _configure_camera(self):
        """Configure ESP32 camera for optimal detection."""
        logger.info("Configuring ESP32 camera...")
        
        settings = {
            "framesize": 5,
            "led_intensity": 5,
            "quality": 10,
            "contrast": 1,
            "brightness": 0,
            "aec": 0,
            "agc": 0,
        }
        
        for setting, value in settings.items():
            try:
                response = requests.get(
                    f"{self.control_url}?var={setting}&val={value}", 
                    timeout=5
                )
                if response.status_code == 200:
                    logger.debug(f"Set {setting} to {value}")
            except Exception as e:
                logger.error(f"Error setting {setting}: {e}")
    
    def test_connection(self) -> bool:
        """Test camera connection."""
        try:
            response = requests.get(self.stream_url, timeout=10, stream=True)
            if response.status_code == 200:
                response.close()
                logger.info("✓ Camera stream connection successful")
                return True
            else:
                logger.error(f"Camera connection failed: {response.status_code}")
                return False
        except Exception as e:
            logger.error(f"Camera connection error: {e}")
            return False
    
    def _read_mjpeg_stream(self):
        """Read MJPEG stream in background thread."""
        logger.info("Starting MJPEG stream reader...")
        
        try:
            self.stream_response = requests.get(self.stream_url, stream=True, timeout=10)
            
            if self.stream_response.status_code != 200:
                logger.error(f"Stream failed: {self.stream_response.status_code}")
                return
            
            # Extract boundary
            content_type = self.stream_response.headers.get('content-type', '')
            boundary = None
            
            for part in content_type.split(';'):
                if 'boundary=' in part:
                    boundary = part.split('boundary=')[1].strip()
                    break
            
            if not boundary:
                logger.error("No boundary found in stream")
                return
            
            logger.info(f"Stream boundary: {boundary}")
            boundary_bytes = f"--{boundary}".encode()
            buffer = b''
            
            for chunk in self.stream_response.iter_content(chunk_size=1024):
                if not self.is_streaming:
                    break
                
                buffer += chunk
                
                while True:
                    frame_start = buffer.find(boundary_bytes)
                    if frame_start == -1:
                        break
                    
                    next_frame_start = buffer.find(boundary_bytes, frame_start + len(boundary_bytes))
                    if next_frame_start == -1:
                        break
                    
                    frame_data = buffer[frame_start:next_frame_start]
                    buffer = buffer[next_frame_start:]
                    
                    headers_end = frame_data.find(b'\r\n\r\n')
                    if headers_end == -1:
                        continue
                    
                    image_data = frame_data[headers_end + 4:]
                    
                    if len(image_data) < 100:
                        continue
                    
                    try:
                        nparr = np.frombuffer(image_data, np.uint8)
                        frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                        
                        if frame is not None:
                            gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                            
                            with self.frame_lock:
                                self.current_frame = gray_frame
                    
                    except Exception as e:
                        logger.debug(f"Error decoding frame: {e}")
        
        except Exception as e:
            logger.error(f"Stream error: {e}")
        
        finally:
            if self.stream_response:
                self.stream_response.close()
            logger.info("MJPEG stream reader stopped")
    
    def start_streaming(self):
        """Start the background stream thread."""
        if self.is_streaming:
            return
        
        self.is_streaming = True
        self.stream_thread = threading.Thread(target=self._read_mjpeg_stream, daemon=True)
        self.stream_thread.start()
        time.sleep(0.5)
        logger.info("Camera streaming started")
    
    def stop_streaming(self):
        """Stop the background stream thread."""
        if not self.is_streaming:
            return
        
        logger.info("Stopping camera stream...")
        self.is_streaming = False
        
        if self.stream_thread and self.stream_thread.is_alive():
            self.stream_thread.join(timeout=5)
    
    def get_frame(self) -> Optional[np.ndarray]:
        """Get the most recent frame from the stream."""
        with self.frame_lock:
            if self.current_frame is not None:
                return self.current_frame.copy()
        return None


class CatWheelDetector:
    """Cat wheel line detection and speed calculation."""
    
    def __init__(self, config: CatWheelConfig):
        self.config = config
        self.distance_per_line = config.wheel_circumference_mm / config.num_lines
        
        self.bg_reference = None
        self.previous_line_state = False
        
        self.line_crossings = 0
        self.total_distance_mm = 0.0
        self.crossing_times = []
        self.last_crossing_time = time.time()
        
        self.session_start = None
        self.is_active = False
        self.max_speed_session = 0.0
        
        logger.info(f"Detector initialized: {config.wheel_circumference_mm}mm wheel, "
                   f"{config.num_lines} lines, {self.distance_per_line:.1f}mm per line")
    
    def set_background_reference(self, frame: np.ndarray):
        """Set background reference frame."""
        self.bg_reference = cv2.GaussianBlur(frame, (3, 3), 0)
        logger.info("Background reference updated")
    
    def detect_line(self, frame: np.ndarray) -> bool:
        """Detect if a line is present in the frame."""
        if self.bg_reference is None:
            self.set_background_reference(frame)
            return False
        
        blurred = cv2.GaussianBlur(frame, (3, 3), 0)
        diff = cv2.absdiff(self.bg_reference, blurred)
        thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)[1]
        white_pixel_count = np.sum(thresh == 255)
        threshold = self.config.detection_threshold
        return white_pixel_count > threshold
    
    def update(self, frame: np.ndarray) -> bool:
        """Update detector with new frame."""
        if frame is None:
            return False
        
        current_time = time.time()
        line_present = self.detect_line(frame)
        line_crossing_detected = False
        
        if line_present and not self.previous_line_state:
            self.line_crossings += 1
            self.total_distance_mm += self.distance_per_line
            self.crossing_times.append(current_time)
            self.last_crossing_time = current_time
            line_crossing_detected = True
            
            if len(self.crossing_times) > 10:
                self.crossing_times.pop(0)
            
            if not self.is_active:
                self.session_start = datetime.now()
                self.is_active = True
                self.max_speed_session = 0.0
                logger.info("Cat exercise session started")
            
            current_speed = self.get_speed_meters_per_second()
            if current_speed > self.max_speed_session:
                self.max_speed_session = current_speed
            
            logger.info(f"Line crossing #{self.line_crossings}: "
                       f"{self.get_distance_meters():.2f}m, {current_speed:.2f} m/s")
        
        if self.is_active and (current_time - self.last_crossing_time > 30):
            self.is_active = False
            duration = (datetime.now() - self.session_start).total_seconds()
            logger.info(f"Session ended: {duration:.1f}s, "
                       f"{self.get_distance_meters():.2f}m, "
                       f"max {self.max_speed_session:.2f} m/s")
        
        self.previous_line_state = line_present
        return line_crossing_detected
    
    def get_speed_mms(self) -> float:
        """Get current speed in mm/s."""
        if len(self.crossing_times) < 2:
            if time.time() - self.last_crossing_time > 3:
                return 0.0
            return getattr(self, '_last_speed', 0.0)
        
        time_window = self.crossing_times[-1] - self.crossing_times[0]
        crossings_in_window = len(self.crossing_times) - 1
        
        if time_window > 0:
            distance_in_window = crossings_in_window * self.distance_per_line
            speed = distance_in_window / time_window
            self._last_speed = speed
            return speed
        return 0.0
    
    def get_speed_meters_per_second(self) -> float:
        """Get current speed in m/s."""
        return self.get_speed_mms() / 1000
    
    def get_speed_mph(self) -> float:
        """Get current speed in mph."""
        return (self.get_speed_mms() * 2.237) / 1000
    
    def get_distance_meters(self) -> float:
        """Get total distance in meters."""
        return self.total_distance_mm / 1000
    
    def get_distance_km(self) -> float:
        """Get total distance in km."""
        return self.total_distance_mm / 1000000
    
    def get_data(self) -> CatWheelData:
        """Get current measurement data."""
        session_duration = 0.0
        session_start_iso = None
        
        if self.session_start:
            session_duration = (datetime.now() - self.session_start).total_seconds() / 60
            session_start_iso = self.session_start.isoformat()
        
        return CatWheelData(
            speed_meters_per_second=round(self.get_speed_meters_per_second(), 2),
            speed_mph=round(self.get_speed_mph(), 2),
            distance_meters=round(self.get_distance_meters(), 3),
            distance_km=round(self.get_distance_km(), 6),
            line_crossings=self.line_crossings,
            is_active=self.is_active,
            session_start=session_start_iso,
            session_duration_minutes=round(session_duration, 1),
            max_speed_session_meters_per_second=round(self.max_speed_session, 2),
            last_update=datetime.now().isoformat()
        )


class MQTTPublisher:
    """Handle MQTT communication with Home Assistant."""
    
    def __init__(self, config: CatWheelConfig):
        self.config = config
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.connected = False
        self.device_id = f"cat_wheel_{config.cat_name.lower().replace(' ', '_')}"
        
        if config.mqtt_user and config.mqtt_password:
            self.client.username_pw_set(config.mqtt_user, config.mqtt_password)
        
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
    
    def _on_connect(self, client, userdata, flags, rc, properties):
        if rc == 0:
            self.connected = True
            logger.info("✓ Connected to MQTT broker")
            self._publish_discovery_configs()
        else:
            logger.error(f"MQTT connection failed: {rc}")
    
    def _on_disconnect(self, client, userdata, flags, rc, properties):
        self.connected = False
        logger.warning("Disconnected from MQTT broker")
    
    def connect(self) -> bool:
        """Connect to MQTT broker."""
        try:
            self.client.connect(self.config.mqtt_host, self.config.mqtt_port, 60)
            self.client.loop_start()
            
            for _ in range(50):
                if self.connected:
                    return True
                time.sleep(0.1)
            
            logger.error("MQTT connection timeout")
            return False
        except Exception as e:
            logger.error(f"MQTT connection error: {e}")
            return False
    
    def _publish_discovery_configs(self):
        """Publish HA MQTT discovery configurations."""
        cat_name = self.config.cat_name
        device_info = {
            "identifiers": [self.device_id],
            "name": f"{cat_name} Wheel",
            "manufacturer": "Cat Wheel Speedometer",
            "model": "ESP32 Camera",
            "sw_version": "1.0.0"
        }
        
        speed_config = {
            "name": f"{cat_name} Running Speed",
            "unique_id": f"{self.device_id}_speed",
            "state_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/speed",
            "json_attributes_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/attributes",
            "unit_of_measurement": "m/s",
            "device_class": "speed",
            "state_class": "measurement",
            "icon": "mdi:run-fast",
            "device": device_info
        }
        
        distance_config = {
            "name": f"{cat_name} Running Distance",
            "unique_id": f"{self.device_id}_distance",
            "state_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/distance",
            "json_attributes_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/attributes",
            "unit_of_measurement": "m",
            "device_class": "distance",
            "state_class": "total_increasing",
            "icon": "mdi:map-marker-distance",
            "device": device_info
        }
        
        activity_config = {
            "name": f"{cat_name} Wheel Activity",
            "unique_id": f"{self.device_id}_activity",
            "state_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/activity",
            "json_attributes_topic": f"{self.config.mqtt_topic_prefix}/{self.device_id}/attributes",
            "icon": "mdi:run",
            "device": device_info
        }
        
        self.client.publish(f"homeassistant/sensor/{self.device_id}_speed/config", 
                           json.dumps(speed_config), retain=True)
        self.client.publish(f"homeassistant/sensor/{self.device_id}_distance/config", 
                           json.dumps(distance_config), retain=True)
        self.client.publish(f"homeassistant/sensor/{self.device_id}_activity/config", 
                           json.dumps(activity_config), retain=True)
        
        logger.info("MQTT discovery configurations published")
    
    def publish_data(self, data: CatWheelData):
        """Publish sensor data to MQTT."""
        if not self.connected:
            return
        
        prefix = f"{self.config.mqtt_topic_prefix}/{self.device_id}"
        
        self.client.publish(f"{prefix}/speed", data.speed_meters_per_second)
        self.client.publish(f"{prefix}/distance", data.distance_meters)
        self.client.publish(f"{prefix}/activity", "active" if data.is_active else "inactive")
        
        attributes = asdict(data)
        self.client.publish(f"{prefix}/attributes", json.dumps(attributes))
    
    def disconnect(self):
        """Disconnect from MQTT broker."""
        if self.connected:
            self.client.loop_stop()
            self.client.disconnect()


class CatWheelService:
    """Main service class."""
    
    def __init__(self, config: CatWheelConfig):
        self.config = config
        self.camera = ESP32Camera(config)
        self.detector = CatWheelDetector(config)
        self.mqtt = MQTTPublisher(config)
        self.running = False
        
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals."""
        logger.info(f"Received signal {signum}, shutting down...")
        self.stop()
    
    def start(self):
        """Start the service."""
        logger.info("Starting Cat Wheel Speedometer Service")
        
        if not self.camera.test_connection():
            logger.error("Cannot connect to camera, exiting")
            return False
        
        self.camera.start_streaming()
        
        if not self.mqtt.connect():
            logger.error("Cannot connect to MQTT broker, exiting")
            self.camera.stop_streaming()
            return False
        
        self.running = True
        
        last_publish = 0
        publish_interval = 1
        frame_count = 0
        last_frame_log = time.time()
        
        try:
            while self.running:
                frame = self.camera.get_frame()
                
                if frame is not None:
                    frame_count += 1
                    line_detected = self.detector.update(frame)
                    
                    current_time = time.time()
                    if current_time - last_frame_log > 30:
                        fps = frame_count / (current_time - last_frame_log)
                        logger.info(f"Processing at {fps:.1f} FPS")
                        frame_count = 0
                        last_frame_log = current_time
                    
                    if line_detected or (current_time - last_publish > publish_interval):
                        data = self.detector.get_data()
                        self.mqtt.publish_data(data)
                        last_publish = current_time
                    time.sleep(1 / self.config.max_frame_rate)
                else:
                    time.sleep(0.1)
                
        except Exception as e:
            logger.error(f"Service error: {e}", exc_info=True)
        finally:
            self.stop()
        
        return True
    
    def stop(self):
        """Stop the service."""
        if not self.running:
            return
            
        logger.info("Stopping Cat Wheel Speedometer Service")
        self.running = False
        self.camera.stop_streaming()
        self.mqtt.disconnect()
        logger.info("Service stopped")


def main():
    """Main entry point."""
    config = CatWheelConfig.from_env()
    
    logger.info("Cat Wheel Speedometer Service")
    logger.info(f"ESP32: {config.esp32_ip}")
    logger.info(f"MQTT: {config.mqtt_host}:{config.mqtt_port}")
    logger.info(f"Cat: {config.cat_name}")
    logger.info(f"Wheel: {config.wheel_circumference_mm}mm, {config.num_lines} lines")
    
    service = CatWheelService(config)
    
    try:
        if not service.start():
            sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Service interrupted")
    except Exception as e:
        logger.error(f"Service failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()