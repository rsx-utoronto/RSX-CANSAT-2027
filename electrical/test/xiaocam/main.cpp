#include "esp_camera.h"
#include "FS.h"
#include "SD.h"
#include "SPI.h"

// XIAO ESP32S3 Sense Camera Pins
#define PWDN_GPIO_NUM     -1
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM     10 
#define SIOD_GPIO_NUM     40  
#define SIOC_GPIO_NUM     39
#define Y9_GPIO_NUM       48
#define Y8_GPIO_NUM       11
#define Y7_GPIO_NUM       12
#define Y6_GPIO_NUM       14
#define Y5_GPIO_NUM       16
#define Y4_GPIO_NUM       18
#define Y3_GPIO_NUM       17
#define Y2_GPIO_NUM       15
#define VSYNC_GPIO_NUM    38
#define HREF_GPIO_NUM     47
#define PCLK_GPIO_NUM     13

#define SD_CS_PIN         21
#define TRIGGER_PIN       1   // Pin D0 (GPIO1): Goes HIGH when 1st frame is written

File videoFile;
bool camera_sign = false;
bool sd_sign = false;
bool isRecording = false;
unsigned long bootToRecordMs = 0;
unsigned long recordStartTime = 0;
uint32_t frameCount = 0;
int videoCount = 0;
char filename[32];

void printMenu() {
  Serial.println();
  Serial.println("========== Camera Controller ==========");
  Serial.println("s - Start recording");
  Serial.println("x - Stop recording");
  Serial.println("p - Check camera & SD communication");
  Serial.println("r - Display state & boot-to-record time");
  Serial.println("=======================================");
}

bool startRecording(bool isInitialBoot) {
  if (isRecording || !camera_sign || !sd_sign) return false;

  snprintf(filename, sizeof(filename), "/video%d.mjpeg", videoCount);
  videoFile = SD.open(filename, FILE_WRITE);
  if (!videoFile) {
    Serial.println("Error opening video file!");
    return false;
  }

  // Capture and write the very first frame immediately
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("Error getting first framebuffer!");
    videoFile.close();
    return false;
  }

  videoFile.write(fb->buf, fb->len);
  esp_camera_fb_return(fb);

  unsigned long now = millis();
  if (isInitialBoot) {
    digitalWrite(TRIGGER_PIN, HIGH); // Signal oscilloscope Ch2
    bootToRecordMs = now;
  }

  isRecording = true;
  frameCount = 1;
  recordStartTime = now;
  Serial.printf("Recording started: %s\n", filename);
  return true;
}

void setup() {
  // Set trigger LOW immediately upon entering setup()
  pinMode(TRIGGER_PIN, OUTPUT);
  digitalWrite(TRIGGER_PIN, LOW);

  Serial.begin(115200);

  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0       = Y2_GPIO_NUM;
  config.pin_d1       = Y3_GPIO_NUM;
  config.pin_d2       = Y4_GPIO_NUM;
  config.pin_d3       = Y5_GPIO_NUM;
  config.pin_d4       = Y6_GPIO_NUM;
  config.pin_d5       = Y7_GPIO_NUM;
  config.pin_d6       = Y8_GPIO_NUM;
  config.pin_d7       = Y9_GPIO_NUM;
  config.pin_xclk     = XCLK_GPIO_NUM;
  config.pin_pclk     = PCLK_GPIO_NUM;
  config.pin_vsync    = VSYNC_GPIO_NUM;
  config.pin_href     = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn     = PWDN_GPIO_NUM;
  config.pin_reset    = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size   = FRAMESIZE_SVGA;
  config.grab_mode    = CAMERA_GRAB_LATEST;
  config.fb_location  = CAMERA_FB_IN_PSRAM;
  config.jpeg_quality = 12;
  config.fb_count     = 2;

  if (esp_camera_init(&config) != ESP_OK) {
    Serial.println("Camera init failed!");
    return;
  }
  camera_sign = true;

  if (!SD.begin(SD_CS_PIN) || SD.cardType() == CARD_NONE) {
    Serial.println("SD card init failed!");
    return;
  }
  sd_sign = true;

  // Auto-start recording immediately after init to measure boot time
  startRecording(true);
  Serial.printf("BOOT-TO-RECORD TIME (Software): %lu ms\n", bootToRecordMs);
  printMenu();
}

void loop() {
  if (Serial.available() > 0) {
    char command = Serial.read();
    if (command == '\n' || command == '\r') return;

    if (command == 's') {
      if (isRecording) Serial.println("Already recording!");
      else startRecording(false);
    } 
    else if (command == 'x') {
      if (!isRecording) {
        Serial.println("Not currently recording.");
      } else {
        isRecording = false;
        digitalWrite(TRIGGER_PIN, LOW);
        videoFile.close();
        float durationSec = (millis() - recordStartTime) / 1000.0;
        Serial.printf("Video saved: %s | Frames: %lu | Duration: %.2fs (%.1f FPS)\n",
                      filename, frameCount, durationSec, frameCount / durationSec);
        videoCount++;
      }
    } 
    else if (command == 'p') {
      sensor_t *s = esp_camera_sensor_get();
      Serial.printf("Camera: %s (PID: 0x%02X) | SD Card: %s\n",
                    (camera_sign && s) ? "OK" : "FAIL",
                    s ? s->id.PID : 0,
                    sd_sign ? "OK" : "FAIL");
    } 
    else if (command == 'r') {
      Serial.printf("State: %s | Boot-to-Record: %lu ms | File: %s | Frames: %lu\n",
                    isRecording ? "RECORDING" : "IDLE",
                    bootToRecordMs,
                    isRecording ? filename : "None",
                    frameCount);
    } 
    else {
      Serial.println("Unknown command.");
      printMenu();
    }
  }

  if (isRecording) {
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) return;
    videoFile.write(fb->buf, fb->len);
    esp_camera_fb_return(fb);
    frameCount++;
  }
}
