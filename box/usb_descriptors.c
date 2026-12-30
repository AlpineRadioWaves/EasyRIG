// How the box introduces itself to the computer.
#include <string.h>

#include "pico/unique_id.h"
#include "tusb.h"

static const tusb_desc_device_t device = {
    .bLength = sizeof(tusb_desc_device_t), .bDescriptorType = TUSB_DESC_DEVICE, .bcdUSB = 0x0200, .bMaxPacketSize0 = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor = 0xCAFE, .idProduct = 0x4552,  // the numbers for tests of TinyUSB: nobody has bought any for this box
    .bcdDevice = 0x0100, .iManufacturer = 1, .iProduct = 2, .iSerialNumber = 3, .bNumConfigurations = 1};

enum { INTERFACES = 2, LENGTH = TUD_CONFIG_DESC_LEN + TUD_MIDI_DESC_LEN };
static const uint8_t configuration[] = {TUD_CONFIG_DESCRIPTOR(1, INTERFACES, 0, LENGTH, 0, 100), TUD_MIDI_DESCRIPTOR(0, 0, 0x01, 0x81, 64)};
static const char *const texts[] = {"", "AlpineRadioWaves", "EasyRIG Key"};

const uint8_t *tud_descriptor_device_cb(void) { return (const uint8_t *)&device; }

const uint8_t *tud_descriptor_configuration_cb(uint8_t index) {
    (void)index;
    return configuration;
}

const uint16_t *tud_descriptor_string_cb(uint8_t index, uint16_t language) {
    (void)language;
    static uint16_t answer[32];
    char serial[2 * PICO_UNIQUE_BOARD_ID_SIZE_BYTES + 1];
    size_t count = 1;
    if (!index) answer[1] = 0x0409;
    else if (index > 3) return NULL;
    else {
        pico_get_unique_board_id_string(serial, sizeof serial);
        const char *text = index == 3 ? serial : texts[index];
        for (count = 0; text[count] && count < 31; count++) answer[1 + count] = text[count];
    }
    answer[0] = TUSB_DESC_STRING << 8 | (2 * count + 2);
    return answer;
}
