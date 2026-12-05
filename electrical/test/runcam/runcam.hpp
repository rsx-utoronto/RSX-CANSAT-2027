
#ifndef INC_RUNCAM_HPP
#define INC_RUNCAM_HPP

#include <Arduino.h>

class RunCam
{
private:
    HardwareSerial* uart;

    uint8_t tx_pin;
    uint8_t rx_pin;

    bool is_recording;

    // CRC helpers
    uint8_t crc8_dvb_s2(uint8_t crc, unsigned char a);
    uint8_t compound_crc(uint8_t* data, int len);

    // Communication helpers
    void sendPacket(uint8_t* packet, int length);
    uint8_t readByte(uint32_t timeout_ms);

public:
    RunCam(HardwareSerial& serial, uint8_t tx, uint8_t rx);

    void Init();

    bool probeDevice();

    void startRecording();
    void stopRecording();

    bool getRecordingState() const {
        return is_recording;
    }
};

#endif
