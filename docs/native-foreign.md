# Trusted native C imports (Alpha 30 / 39)

Rivet's native compiler can call explicitly selected C adapter functions using
the platform C ABI. This is the complementary direction to
[checked scalar C exports](native-abi.md). Programs continue to run as native
executables without Python or a Rivet runtime.

## Declaration and example

```rivet
extern fn add(a:i64,b:i64):i64 as rivet_ffi_checked_sum
say add(19,23)
```

The adapter has the exact declared platform ABI, with a distinct symbol name:

```c
#include <stdint.h>
int64_t rivet_ffi_checked_sum(int64_t a, int64_t b) {
    if ((b > 0 && a > INT64_MAX - b) ||
        (b < 0 && a < INT64_MIN - b)) return 0;
    return a + b;
}
```

Save the two files locally and select the trusted adapter explicitly:

```sh
rivet native-check examples/systems/foreign_scalar.rvt
rivet build examples/systems/foreign_scalar.rvt --link-c examples/systems/foreign_scalar.c -o foreign-demo
./foreign-demo
```

On Windows choose `foreign-demo.exe` and run `.\foreign-demo.exe`.
The checked repository example prints 42, 5, true and 7 on separate lines.

## ABI and effect rules

- Declarations are concrete, native-only, top-level functions with no body,
  contracts, generic parameters, variadics, defaults or borrowed returns.
  Each requires an explicit parameter type, scalar result and C adapter
  symbol of the form `rivet_ffi_` followed by an ASCII identifier starting
  with an ASCII letter. This deliberately avoids unqualified standard C
  symbols and generated runtime collisions. Other C libraries can be wrapped
  by a user-supplied adapter. Up to 64 symbols and 16 Rivet arguments per
  function; duplicate C symbols are rejected.
- Types by value: `i64/int64_t`, `i16/int16_t`, `i32/int32_t`,
  `u8/uint8_t`, `u16/uint16_t`, `u32/uint32_t`, `f64/double` and
  `bool/uint8_t`. Boolean arguments are 0 or 1. Boolean results other than
  0/1 and non-finite f64 results trap with a Rivet source line before use.
  Other integer boundary values use the declared fixed-width ABI; no
  implicit conversions. Alpha 39 adds tightly scoped byte-span arguments below; no raw pointer values exist in Rivet.
- Normal native functions, modules and concrete generic specializations
  may call imports. Contracts, structured parallel workers, scoped TCP
  handlers and checked scalar C export libraries reject foreign effects,
  directly or transitively. Managed execution does not support this syntax.
- `native-check`, `emit-c`, LSP diagnostics and formatter do not invoke
  or load the adapter. A build requires explicit `--link-c FILE` for any
  declared foreign imports. Without declarations, link inputs are rejected.
  The option is repeatable (at most 16 regular nonempty local `.c`, `.o`
  or `.obj` inputs, up to 16 MiB each; duplicate paths and direct symlinks
  rejected). The compiler receives canonical absolute argument paths.
  Missing symbols or C compiler errors fail the build and do not publish
  a partial executable; existing outputs remain untouched.
- Alpha 40 supports [locked project-local foreign inputs](native-projects.md#trusted-c-projects-alpha-40)
  with explicit `--allow-c`. Standalone `rivet build ... --link-c` remains
  available. No implicit library downloads, arbitrary linker flags,
  dynamic loader or foreign callbacks.

**Trust boundary.** A C ABI declaration is a user-provided contract about the
actual C implementation. Rivet cannot verify that implementation's signature,
memory safety, side effects, thread behavior or arithmetic. Linking or running
untrusted C is not safe merely because it uses scalar values. Only link code
and object files you explicitly trust. The C code must obey the platform ABI
and preserve Rivet's expected floating-point environment. Checked return
values cannot make arbitrary C code safe. The executable inherits OS
permissions, not a sandbox. No formal proof about foreign implementation
behavior is claimed.

## Borrowed byte spans (Alpha 39)

[Byte-span imports](native-foreign-bytes.md) accept explicit read-only or exclusive byte-buffer and u8-slice borrows without copying. The adapter receives a pointer and exact length; it must honor the trusted memory contract.

The native tests compile actual C source and object adapters, call them at
all optimization levels, check multiple inputs, module calls and scalar
boundary values, and reject invalid boolean/NaN/Infinity results. Linux
sanitizer fixtures exercise the adapter and invalid-return guard.

## Typed numeric spans (Alpha 46)

[Typed numeric spans](native-foreign-spans.md) also accept borrowed numeric vectors and slices. Mutable f64 outputs undergo finite-value checks before returning control. The same trusted-C contract applies.

Alpha 47 adds the reverse direction: [checked numerical slice exports](native-abi-spans.md) in native libraries. Foreign imports remain excluded from export libraries.
