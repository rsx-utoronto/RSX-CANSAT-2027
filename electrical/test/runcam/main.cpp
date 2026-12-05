
#include <Arduino.h>
#include "runcam.hpp"

HardwareSerial CameraUART(1);

// ESP32 TX = GPIO 17, ESP32 RX = GPIO 16
RunCam camera(CameraUART, 17, 16);

bool camera_detected = false;
bool recording_commanded = false;

void printMenu()
{
    Serial.println();
    Serial.println("========== RunCam Controller ==========");
    Serial.println("s - Start recording");
    Serial.println("x - Stop recording");
    Serial.println("p - Check camera communication");
    Serial.println("r - Display current software state");
    Serial.println("=======================================");
}

void setup()
{
    Serial.begin(115200);
    delay(1000);

    Serial.println();
    Serial.println("Starting RunCam test...");

    camera.Init();

    Serial.println("UART initialized.");
    delay(2000);

    // Check whether the camera responds
    camera_detected = camera.probeDevice();

    if (camera_detected)
    {
        Serial.println("[SUCCESS] RunCam responded!");
    }
    else
    {
        Serial.println("[ERROR] No response from RunCam.");
    }

    printMenu();
}
    /*

void loop()
{
    if (Serial.available() > 0)
    {
        char command = Serial.read();

        // Ignore Enter key characters
        if (command == '\n' || command == '\r')
        {
            return;
        }

        Serial.print("Received command: ");
        Serial.println(command);

        switch (command)
        {
            case 's':
            case 'S':
                Serial.println("Starting recording...");
                camera.startRecording();
                recording_commanded = true;
                Serial.println("Start command transmitted!");
                break;

            case 'x':
            case 'X':
                Serial.println("Stopping recording...");
                camera.stopRecording();
                recording_commanded = false;
                Serial.println("Stop command transmitted!");
                break;

            case 'p':
            case 'P':
                Serial.println("Checking camera...");
                camera_detected = camera.probeDevice();
                Serial.println(camera_detected ?
                    "Camera responded!" : "Camera not responding!");
                break;

            case 'r':
            case 'R':
                Serial.println("Recording command state: ");
                Serial.println(recording_commanded ?
                    "START sent" : "STOP / not started");
                break;

            default:
                Serial.println("Unknown command.");
                break;
        }
    }
}

*/
void loop()
{
    if (Serial.available() > 0)
    {
        char command = Serial.read();

        // Ignore Enter and newline characters
        if (command == '\n' || command == '\r')
        {
            return;
        }

        Serial.print("Received character: ");
        Serial.println(command);

        if (command == 's')
        {
            Serial.println("Start command selected!");
            camera.startRecording();
            Serial.println("Start command transmitted!");
        }
        else if (command == 'x')
        {
            Serial.println("Stop command selected!");
            camera.stopRecording();
            Serial.println("Stop command transmitted!");
        }
        else if (command == 'p')
        {
            Serial.println("Checking camera...");

            if (camera.probeDevice())
            {
                Serial.println("RunCam responded!");
            }
            else
            {
                Serial.println("RunCam did not respond!");
            }
        }
        else if (command == 'r')
        {
            Serial.print("Software recording state: ");
            Serial.println(camera.getRecordingState() ? "Recording" : "Stopped");
        }
        else
        {
            Serial.println("Unknown command.");
        }
    }
}