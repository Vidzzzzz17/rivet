#include <stdint.h>
#include <stdlib.h>

int64_t rivet_ffi_sum(const int64_t *data, int64_t length) {
    int64_t total=0;
    for (int64_t i=0; i<length; ++i) {
        int64_t x=data[i];
        if ((x>0 && total>INT64_MAX-x) || (x<0 && total<INT64_MIN-x)) abort();
        total+=x;
    }
    return total;
}

uint8_t rivet_ffi_scale(double *data, int64_t length, double factor) {
    for (int64_t i=0; i<length; ++i) data[i]*=factor;
    /* Rivet checks every mutable f64 output element after this call. */
    return 1;
}
