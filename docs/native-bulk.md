# Checked bulk operations (alpha 16)

Rivet can process initialized contiguous vector ranges without copying and
without an individual index bounds check on every element. Explicit shared
or exclusive borrows are still required. Ranges use an inclusive start and
exclusive end. No borrowed element references escape the operation.

```rivet
let values:Vec[u32]=vec()
for i in 0..1000
    push(&mut values,u32(i))
end
say sum_range(&values,0,len(values))
```

Output: 499500.

| Operation | Result |
| --- | --- |
| `sum_range(&v,start,end)` | i64 sum of integer vector or byte buffer; empty range returns 0 |
| `fill_range(&mut v,start,end,value)` | number of initialized elements filled |
| `copy_range(&mut dst,at,&src,start,end)` | copy into initialized destination elements, same concrete vector type; returns count |
| `copy_within(&mut v,at,start,end)` | overlap-safe move of element copies within one vector; returns count |

No operation changes the vector length/capacity. Copying into reserved but
uninitialized capacity is rejected. `copy_range` rejects a conflicting
shared/exclusive borrow of the same owner; use `copy_within` for overlap.
The entire source and destination range must be valid before copying. The
native implementation uses memmove with checked offsets and element widths.
Fill copies the typed value; records and enums remain copyable only.
Mutating operations are forbidden in contracts. With a mutable borrow,
compute lengths before the call rather than reading the owner in later
arguments. Shared sums may inspect metadata during argument evaluation.

## Why narrow sums can be fast and checked

For integer elements of width at most 32 bits, each term has absolute
magnitude at most 2^32-1. A vector or byte buffer is limited to 16 MiB, so
even using the most conservative bound of 2^24 elements, *every partial sum*
has absolute magnitude less than 2^56, which fits i64. The native backend
may use a direct contiguous i64 reduction, allowing the C optimizer to
vectorize it. For i64 items this bound does not hold: addition is checked
on every step in original order, including intermediate overflow even when
the final mathematical sum would fit. No option turns off memory safety.

For ordinary <=32-bit integer operations, the compiler also lowers addition
and subtraction directly into widened i64 operands, with the original
narrowing guard. Signed i32 and <=16-bit multiplication fit i64; u32*u32
still uses checked wide multiplication followed by the narrowing guard.
Modulo retains floor semantics and all narrow overflow checks remain.

## Benchmark

```sh
python -m benchmarks.bulk --elements 500000 --passes 64 --runs 7
```

The benchmark initializes u32 values, then sums 64 changing suffixes,
comparing ordinary checked Rivet indexing with range reduction, plus
equivalent C and Rust where installed. Every output is verified against
an independent Python oracle and timing includes setup and process startup.
The C/Rust narrow partial sums are proven by the bounded workload; outer sums
are checked. Local Linux GCC 14.2, seven samples: checked scalar 34.86ms,
bulk 21.77ms, C 21.16ms, same checksum 16119866176. Bulk was 1.60x faster
in this specific experiment. Rust is required in Ubuntu CI, not installed
locally. These results do not establish a general language ranking.

The implementation does not yet provide general borrowed slices, escaping
references, signed stable ABI guarantees or full source-to-binary verification.
