#include <stdint.h>
#include "config.h"
int64_t rivet_ffi_project_fill(uint8_t *data, int64_t length, uint8_t value) {
    for (int64_t i=0;i<length;i++) data[i]=(uint8_t)(value+OFFSET);
    return length;
}
