/* Explicitly linked, trusted C adapter. Shared C ABI scalar types only. */
#include <stdint.h>

int64_t rivet_ffi_checked_sum(int64_t a, int64_t b) {
    /* Defined behavior for every i64 input, including overflow. */
    if ((b > 0 && a > INT64_MAX - b) || (b < 0 && a < INT64_MIN - b))
        return 0;
    return a + b;
}
double rivet_ffi_scale(double x) { return x * 2.0; }
uint8_t rivet_ffi_is_even(int64_t x) { return (uint8_t)(x % 2 == 0); }
uint8_t rivet_ffi_greet_number(void) { return 7; }
