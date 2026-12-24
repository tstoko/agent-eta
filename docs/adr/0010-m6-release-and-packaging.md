# ADR 0010: M6 packaging, release documents and deployment

Status: accepted · 2026-12-24. Data control and security are decided separately; this covers the rest of M6.

## Context

M0 to M5 are built. Before a beta can be handed to anyone, it needs an extension package that can be inspected, a
server setup that is safe by default, and documents that a reader can trust. Nothing is published in this milestone, and
the development machine has no Docker.

## Decisions

### Extension package

1. `make extension-package` builds twice from clean folders and requires the same bytes. The zip is written by a small
   writer of our own, with fixed dates and order, instead of a new dependency.
2. The package check is an **allow list**: exactly these files, permissions, optional hosts and content security policy.
   A change to any of them fails until the check is changed deliberately.
3. The build forces `NODE_ENV=production`. A build made in a development environment had bundled React's development
   code, with paths from the build machine in it.
4. Third-party notices are written from the modules the bundler actually included, and from the dependency tree for the
   dashboard.
5. Nothing is submitted to the store. Publishing waits for the live-site smoke test, the owner's developer account, a
   published privacy policy, and a decision about **encryption at rest**: the store's policy asks for it, and the
   extension stores its history unencrypted in the browser profile. Changing that is a change of behaviour and is not
   part of packaging ([store listing](../store-listing.md)).

### Server deployment

6. Base images are pinned by digest. The build tool is raised to the version that wrote the lock file.
7. The image runs as UID 10001 and contains neither uv nor Node. Compose makes its file system read-only and drops all
   capabilities.
8. No default database password: Compose refuses to start without one, and `make up` writes a random one once.
   PostgreSQL publishes no port, the API only on loopback.
9. TLS is an optional Compose profile with Caddy, because it obtains certificates by itself and does not buffer the
   live stream. Forwarded addresses are trusted only from configured proxies.
10. Docker parts are exercised by CI, with the same smoke test and backup commands the guide gives. Until that has run,
    every document says they have not.

### Documents that cannot drift

11. The capability matrix and licence inventory are generated from the code and lock files; versions and links are
    compared with them. All four are tests, so `make check` and CI fail when a document is stale.
12. One release number for everything a user installs, separate numbers for schemas and algorithms
    ([versioning](../versioning.md)).

### Audit and licence

13. `make audit` checks every package in both lock files, for all platforms, extras and development tools, and any
    finding fails CI. `pip-audit` is pinned.
14. The project is licensed under Apache-2.0 (below).

## Licence

**Apache-2.0**, chosen on 2026-12-24, copyright "The Agent ETA authors". `LICENSE` is the unmodified official text;
`NOTICE` says what it does not cover. The owner was asked to choose between Apache-2.0 and AGPL-3.0 and left the choice
to the project, which took the default that [the specification](../../PRODUCT_SPEC.md) proposes in section 11.

- **Main trade-off:** others may host or ship modified versions without publishing their changes. AGPL-3.0 would have
  required that of a hosted version, but some companies forbid it, and on the client libraries it could have reached the
  programs of the people who instrument them.
- **It can still be changed** before the first public release. A version once published stays available under
  Apache-2.0.
- Contributions are under the same licence unless their author says otherwise (section 5 of the licence), so a later
  proprietary hosted service, which the specification plans, can use them.
- The samples of public data in `tests/fixtures/sources` keep their own licences, CC BY 4.0 and Apache-2.0. The name is
  not protected by any code licence.
- No declared licence of a shipped dependency conflicts; see [the inventory](../licences.md), which also says what has
  not been inspected. This is not legal advice.

## Consequences

- Pinned images receive no security fixes until someone updates the digests, and nothing reminds them to.
- The audit needs the network and can fail a build without any change of ours.
- The base image's system packages are neither audited nor inventoried.
