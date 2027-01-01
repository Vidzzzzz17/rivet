#include <stdint.h>
/* Call-duration borrows: no pointer retention, free, or reallocation. */
int64_t rivet_ffi_byte_total(const uint8_t *data, int64_t length) {
    int64_t total=0;
    for (int64_t i=0;i<length;i++) total+=data[i];
    return total;
}
int64_t rivet_ffi_byte_fill(uint8_t *data, int64_t length, uint8_t value) {
    for (int64_t i=0;i<length;i++) data[i]=value;
    return length;
}
