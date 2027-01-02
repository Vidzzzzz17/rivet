# Native strings and safe buffer slices (alpha 9)

Rivet's native subset now has immutable, copyable `str` values backed solely
by static UTF-8 literal storage. Return strings from functions, store them in
records, pass them as generic type arguments, compare for byte equality, and
slice or print them without copying or allocating their backing storage.

```rivet
fn take_prefix(value:str):str
    requires len(value)>=5
    ensures len(result)==5
    return value[0..5]
end

let message:str="Hello, café"
say take_prefix(message)
say message[7..12]
say len(message)
```

Output is Hello, café, and 12 on separate lines. String length and offsets
are **UTF-8 bytes**, not Unicode character or grapheme counts. A string index
returns a u8 byte. Slice endpoints must be within bounds and at UTF-8
code-point boundaries. `str_slice(message,7,12)` is equivalent to
`message[7..12]`. Endpoints are exclusive; reversed ranges, negative
indices, invalid boundaries, and out-of-range offsets trap. Empty slices
at valid boundaries are allowed.

String literals can contain embedded NUL and escape characters. The compiler
emits ASCII hex escapes, preserving the exact UTF-8 bytes across C compiler
source encodings. Literals are limited to 16 KiB of UTF-8. `say` writes UTF-8
bytes and a newline, with Windows stdout switched to binary mode when used.
Terminal rendering depends on the terminal environment.

## Owned binary data

```rivet
let source=bytes_from("Hello")
let segment=slice_bytes(&source,1,4)
let target=buffer(5)
say copy_into(&mut target,1,&segment,0,len(segment))
```

| Operation | Result |
| --- | --- |
| `bytes_from(str)` | New owned byte buffer containing exact UTF-8 bytes |
| `slice_bytes(&source,start,end)` | New owned copy of a checked binary range |
| `copy_into(&mut dest,offset,&source,start,end)` | Copies the checked range into existing destination, returning bytes written |

The owned copies do not alias the input, can be moved and mutated normally,
and are automatically cleaned at lexical exits. All indices are i64. The
copy checks both ranges before writing, including empty ranges, and checks
destination capacity without signed addition overflow. Shared source and
exclusive destination loans cannot overlap: passing the same owner as both
arguments or moving a loaned input is rejected by the compiler. No implicit
resizing or truncation occurs. Allocation failures and invalid runtime
ranges trap. Historical source data is preserved except for explicit writes
to the chosen destination.

String literals can also be converted to byte paths passed to the existing
file API, which accepts bounded native byte paths (strict UTF-8 on Windows).

This is a native-only, statically backed string type; no dynamic string
concatenation, interpolation, grapheme iteration, arbitrary bytes-to-string
conversion or persistent borrowed buffer slices are supported yet. Alpha 10 provides resizable owned bytes with UTF-8 validation and printing, as described in [native-runtime.md](native-runtime.md). The
legacy VM/interpreter retain their earlier dynamic string semantics. Runtime
and static checks remain in place; the compiler and binary are not formally
verified.
