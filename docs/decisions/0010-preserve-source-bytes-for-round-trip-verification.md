# ADR-0010: Preserve source bytes for round-trip verification

- Status: Accepted
- Date: 2026-12-15

## Context

The normalized `.simulation`, `.hs`, and `.hsr` models intentionally retain only values needed for analysis. Reconstructing a source file from those models would lose or normalize lexical details such as encoding, byte-order marks, line endings, whitespace, XML attribute order, comments, unknown content, and final-newline state.

A semantic parser test proves that expected values were interpreted, but it does not prove that the complete source representation can survive a parse-and-serialize cycle. Conversely, returning stored bytes proves representation identity but does not by itself prove correct interpretation. Both checks are required.

HEC-WAT studies remain read-only under ADR-0008, and all input discovery remains scoped to the explicitly selected simulation.

## Decision

Every supported parser has a lossless document API that pairs the normalized semantic value with an immutable source document containing the exact original bytes, detected encoding, decoded analysis text, path, and SHA-256 hash.

For an unchanged parsed document, serialization returns the original bytes. The Phase 1 invariant is:

```text
serialize(parse(source_bytes)) == source_bytes
```

This identity includes encoding, BOM, line endings, whitespace, comments, attribute order, unknown content, and final-newline state.

The existing model-returning parser APIs remain available and delegate to the lossless document APIs. Semantic parsing continues to produce normalized domain models and findings.

The `verify-roundtrip` command verifies:

- The explicitly selected `.simulation`
- Its referenced Hydrologic Sampling `.hs`
- `.hsr` files found only beneath its metadata-derived run root

The command serializes in memory, compares bytes and hashes, reports semantic-parse success, and writes no files. It never searches another simulation or result root. The default output summarizes failures; `--verbose` lists every checked source.

Byte identity and semantic correctness are tested independently. A successful identity round trip is not presented as proof that every semantic field was interpreted correctly.

Phase 1 does not support editing or normalized source generation. Formatting-preserving edits require a future concrete-syntax or token-span design and a separate architecture decision.

## Consequences

- Unchanged supported sources have a byte-exact round-trip contract.
- Existing parser callers remain compatible.
- Source encodings are decoded strictly rather than with replacement characters.
- UTF-8, BOM-signaled Unicode, XML-declared encodings, and legacy Windows-1252 text can be identified without changing source bytes.
- Verification is read-only and simulation-scoped.
- Retaining original bytes increases memory use while a parsed document is alive.
- The serializer cannot yet apply field changes.
- Semantic fixtures and assertions remain necessary alongside identity tests.

## Configuration

Lossless identity is an invariant and cannot be weakened by a study override:

```toml
[parsing.round_trip]
fidelity = "byte_exact"
editing = "identity_only"
study_writes = false
cross_simulation_discovery = false
```
