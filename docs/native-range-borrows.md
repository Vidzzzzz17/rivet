# Checked independently positioned mutable ranges (Alpha 48)

Rivet can create two nonoverlapping mutable lexical views over
independently chosen ranges of one backing container.

```rivet
let values=[0,1,2,3,4,5,6,7]
if true
    let later,earlier=borrow_ranges(&mut values,5,7,1,3)
    later[0]=20
    earlier[0]=22
    say later[0]+earlier[0] # 42
end
say values[1] # 22
say values[5] # 20
```

The endpoints are two half-open intervals [a,b) and [c,d).
`borrow_ranges(&mut root,a,b,c,d)` must be immediately bound with a
two-name lexical let; there is no first-class pair of references. Use an
explicit mutable borrow of a fixed array, bytes, a vector of copyable
elements or a mutable slice, including a checked projected container.

The backing place is exclusively loaned before evaluating the four
endpoints. Each endpoint is evaluated once, in source order, while that
loan remains active; compute any needed length from the root beforehand.
Both ranges must satisfy 0 ≤ start ≤ end ≤ initialized length. Two nonempty
ranges must not overlap; a zero-length range contains no elements, may be
at any valid position and becomes a NULL/0 view. Range order is arbitrary:
gaps, adjacent ranges and reversed range ordering are all allowed.
Invalid endpoints trap with a range error; overlapping nonempty intervals
trap before either view is created. No allocation, copying or raw pointer
is exposed.

The two siblings are independent lexical loan roots. Reborrow or split
one without freezing the other. The original backing place stays
exclusively loaned for the entire lexical block, even when one or both
ranges are empty. Neither sibling nor a descendant can escape the block,
be stored or returned, even if backing storage was borrowed from a
caller. The root becomes available normally when the block ends, including
loop back edges or exits. In a checked native library, range traps are
contained by the ABI status boundary as for other traps.

This feature generalizes `split_at(&mut root,midpoint)`, which remains
unchanged. It does not introduce arbitrary overlapping mutable borrows,
general dynamic multi-range partitions, generalized lifetime inference or
automatic lifetime shortening. Tests use an independent set-based oracle
for every disjoint pair over small arrays, plus malformed bounds, overlap,
empty and reversed intervals, evaluation order, nested siblings,
module/generic/projected storage and native library trap recovery.
