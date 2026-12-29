/* Checksums of FT8, polynomial 0x2757, for the decoder of SuperFox. EasyRIG, GPL-3.0. In WSJT-X the library Boost does it. */
#include <stdbool.h>

static unsigned remainder14 (unsigned char const *data, int length)
{
  unsigned rest = 0;
  for (int i = 0; i < 8 * length; ++i)
    {
      unsigned const top = rest & 0x2000;
      rest = (rest << 1 | (data[i / 8] >> (7 - i % 8) & 1)) & 0x3fff;
      if (top) rest ^= 0x2757;
    }
  return rest;
}

short crc14 (unsigned char const *data, int length) { return (short) remainder14 (data, length); }
bool crc14_check (unsigned char const *data, int length) { return !remainder14 (data, length); }
