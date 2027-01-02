# Changelog

## 0.1.11

- Highlight ProcessHandle and ProcessState for owned asynchronous child lifetimes.

## 0.1.10

- Highlight ChannelI64 and ChannelStatus for scoped native FIFO messaging.

## 0.1.9

- Highlight ProcessStatus for bounded direct child process execution.

## 0.1.8

- Highlight IntParseStatus for checked integer text conversion.

## 0.1.7

- Highlight Utf8Status for checked Unicode scalar decoding.

## 0.1.6

- Highlight RandomStatus for native operating-system entropy.

## 0.1.5

- Highlight native FilePositionStatus for checked file seeking and logical offsets.

## 0.1.4

- Highlight the native DirStatus type introduced in Rivet Alpha 58.

## 0.1.3

- Highlight the native PathStatus type introduced in Rivet Alpha 57.

## 0.1.2

- Highlight the native EnvStatus type introduced in Rivet Alpha 56.

## 0.1.1

- Highlight native handles and status types, Unicode definition names, and
  nested maps within interpolated expressions.
- Recover syntax highlighting after incomplete strings; mark invalid escapes.
- Test the canonical grammar with the actual TextMate/Oniguruma tokenizer
  against representative snippets and every shipped example.

## 0.1.0

- Local .rvt language definition, existing TextMate syntax and editor indentation.
- Native or legacy diagnostic modes backed by the real Rivet stdio server.
- Top-level document symbols, bounded document synchronization, error output,
  restart command, and trusted machine-scoped Python/compiler settings.
- Manual unsigned VSIX preview packaging.
