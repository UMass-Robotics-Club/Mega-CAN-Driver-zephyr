"""
RS02 MIT helper.

gen_mit_data_packet() now delegates to protocol.mit_pack(), the reference MIT
codec that the firmware (app/src/robstride.c) also matches byte for byte, so the
bytes it returns are identical to what the board puts on the CAN bus. Keep
protocol.py in the same folder (or on PYTHONPATH).

Note: the UDP protocol itself does not carry these bytes. A UDP command packet
holds floats (protocol.pack_command) and the board does this packing; use this
helper only where raw CAN-level frames are needed.
"""

import protocol as p


class Mit_Helper:

    @staticmethod
    def gen_mit_data_packet(angle, speed, kp, kd, torque) -> bytearray:

        """
        Ranges (values outside are clamped, exactly like the board does)
        ------
        angle:  16 bit (-12.57 rad ~ 12.57 rad)
        speed:  12 bit (-44 rad/s ~ 44 rad/s)
        kp:     12 bit (0 ~ 500)
        kd:     12 bit (0 ~ 5)
        torque: 12 bit (-17 N*m ~ 17 N*m)

        MIT dynamic parameters protocol
        -------------------------------
        angle: Bytes 0 and 1 (BIG ENDIAN)
        target speed: Byte 2 and Byte 3 [7:4]
        kp: Byte 3[3:0] and Byte 4[8:0]
        kd: Byte 5[8:0] and Byte 6[7:4]
        torque: Byte 6[3:0] and Byte 7[8:0]
        """

        return bytearray(p.mit_pack(angle, speed, kp, kd, torque))

    # Constant control frames (8 data bytes), same as the board sends.
    ENABLE = bytearray(p.MIT_ENABLE)
    STOP = bytearray(p.MIT_STOP)
    SET_ZERO = bytearray(p.MIT_ZERO)
    CLEAR_FAULT = bytearray(p.MIT_CLEAR_FAULT)

    @staticmethod
    def gen_can_tx_packet(ext:int, channel:int, arbitration:int, data:bytearray)->bytearray:

        ''' 
        Standard Format: [ext: 1 byte | channel: 1 byte | 2 don't care bytes | id: 2 bytes | data: 8 bytes] = 14 bytes
        Extended Format: [ext: 1 byte | channel: 1 byte | id: 4 bytes | data: 8 bytes] = 14 bytes 

        arbitration in standard is separated into two parts: the mode of operation of the motor (byte 2 [2:0]). 
        Other bits are don't care and can be masked out) followed by the CAN ID of the device to control (byte 3)
        
        Data is just 8 bytes of straight data. (bytes 3 to 10)

        The length of a standard CAN message is 11 bits + 8 bytes = 11 bytes total
        Ext is 13 bytes total

        The additional channel byte should be used by the Mega CAN board to choose a CAN channel to communicate on.
        '''

        out = bytearray(14)

        out[1] = channel

        if ext==False:
            out[0] = 0
            out[4] = (arbitration >> 8) & 0xFF # first byte
            out[5] = arbitration & 0xFF # second byte

        else:
            out[0] = 1 #extended
            out[2] = (arbitration >> 24) & 0xFF; #first byte 
            out[3] = (arbitration >> 16) & 0xFF; #secong byte
            out[4] = (arbitration >> 8) & 0xFF; #third
            out[5] = arbitration & 0xFF; #last

        for i in range(8):
            out[i+6]=data[i]

        return out
            
   
    

def main():

    out = Mit_Helper.gen_can_tx_packet(False, 1, 1, Mit_Helper.gen_mit_data_packet(1, 1, 1, 1, 1))

    print(out)



if __name__ == "__main__":
    main()