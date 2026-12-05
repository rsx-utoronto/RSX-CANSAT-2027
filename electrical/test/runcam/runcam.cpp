
#include "runcam.hpp"

RunCam::RunCam(HardwareSerial& serial, uint8_t tx, uint8_t rx)
    : uart(&serial),
      tx_pin(tx),
      rx_pin(rx),
      is_recording(false)
{
}

// Initialize ESP32 UART
void RunCam::Init()
{
    uart->begin(115200, SERIAL_8N1, rx_pin, tx_pin);
}

// CRC-8 DVB-S2
uint8_t RunCam::crc8_dvb_s2(uint8_t crc, unsigned char a)
{
    crc ^= a;

    for (int ii = 0; ii < 8; ii++) {
        if (crc & 0x80)
            crc = (crc << 1) ^ 0xD5;
        else
            crc = crc << 1;
    }

    return crc;
}

// Calculate packet CRC
uint8_t RunCam::compound_crc(uint8_t* data, int len)
{
    uint8_t crc = 0;

    for (int i = 0; i < len; i++) {
        crc = crc8_dvb_s2(crc, data[i]);
    }

    return crc;
}

// Send packet through ESP32 UART
void RunCam::sendPacket(uint8_t* packet, int length)
{
    uart->write(packet, length);
    uart->flush();
}

// Read one byte with timeout
uint8_t RunCam::readByte(uint32_t timeout_ms)
{
    uint32_t start = millis();

    while (millis() - start < timeout_ms) {

        if (uart->available() > 0) {
            return uart->read();
        }

        yield();
    }

    return 0x00;
}

// Probe RunCam device
bool RunCam::probeDevice()
{
    // Clear old incoming data
    while (uart->available()) {
        uart->read();
    }

    uint8_t packet[3] = {
        0xCC,
        0x00,
        0x00
    };

    packet[2] = compound_crc(packet, 2);

    sendPacket(packet, 3);

    uint8_t sync_byte = readByte(100);

    return (sync_byte == 0xCC);
}

// Start recording
void RunCam::startRecording()
{
    uint8_t packet[4] = {
        0xCC,
        0x01,
        0x03,
        0x00
    };

    packet[3] = compound_crc(packet, 3);

    sendPacket(packet, 4);

    is_recording = true;
}

// Stop recording
void RunCam::stopRecording()
{
    uint8_t packet[4] = {
        0xCC,
        0x01,
        0x04,
        0x00
    };

    packet[3] = compound_crc(packet, 3);

    sendPacket(packet, 4);

    is_recording = false;
}
