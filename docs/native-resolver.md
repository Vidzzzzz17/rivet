# Explicit native hostname resolution (Alpha 45)

Native Rivet can resolve a hostname separately from its existing
numeric-address TCP socket operations. The native executable calls the
platform system resolver directly, without Python or Ollama.

```rivet
let name = bytes_from("localhost")
let address = buffer(0)
if resolve_host(&name, 4, &mut address) == ResolveStatus.Ok
    say_utf8(&address)
end
```

`resolve_host(&hostname, family, &mut address)` accepts family 4 (IPv4),
6 (IPv6), or 0 (either). It validates the complete hostname before a resolver
call: ASCII letters, digits and interior hyphens, labels of 1–63 bytes,
up to 253 bytes plus an optional trailing dot, with at least one letter.
It rejects empty labels, whitespace, embedded NUL, non-ASCII bytes,
bracketed or scoped IPv6, URL/port syntax and dotted numeric literals.
For internationalized names, supply ASCII IDNA/punycode yourself.

It uses `getaddrinfo` with TCP stream hints and no service name. The OS
may use local host files, DNS or other configured name services; this
operation is not the implementation of a DNS protocol. It inspects at most
64 returned candidates and chooses the first usable result of the requested
family in OS order. IPv4-mapped and scoped IPv6 addresses are skipped.
Success replaces the output with one numeric literal (at most
45 bytes; no terminating NUL); the result can be passed to
`socket_connect`. The input remains intact. On recoverable failure the
output remains unchanged. Repeated lookups do not cache addresses in Rivet.

| ResolveStatus | Meaning |
| --- | --- |
| Ok | Address selected and output replaced |
| InvalidName | Hostname rejected before lookup |
| InvalidFamily | Family was not 0, 4 or 6 |
| NotFound | OS reports no such name/address |
| TemporaryFailure | OS reports a temporary resolution error |
| NoUsableAddress | No compatible address among inspected results |
| ResolverError | Other system resolver/startup/cleanup error |

The input and output must be explicit disjoint shared/exclusive byte-buffer
borrows. Native contracts, parallel workers, scalar C libraries and scoped
TCP callbacks reject the resolver call. Windows Winsock startup and cleanup
are balanced, and the OS result list is released before updating output.
A fatal allocation failure still traps as for other native buffers.

## Boundaries

The result scan and output size are bounded, **not resolver latency or OS
resolver allocation**. This is a synchronous API and may block according to
OS configuration. It has no timeout, DNSSEC verification, TLS, DNS-over-HTTPS,
caching, complete address-list API, asynchronous cancellation or automatic
fallback. The existing numeric TCP connect deadline starts only after
resolution. The user must decide whether to trust and connect to the
returned address; it is not proof of identity. The result can change between
lookups. Tests resolve only localhost, simulate explicit OS error codes
and candidate lists, and connect to a real ephemeral local TCP server.
