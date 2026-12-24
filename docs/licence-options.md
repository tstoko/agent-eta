# Licence options: Apache-2.0 or AGPL-3.0

The repository has no `LICENSE` file, so nobody else may use or redistribute the code yet. The
[product specification](../PRODUCT_SPEC.md) (section 11) proposes Apache-2.0, to be confirmed by a deliberate review
before release. This page compares it with AGPL-3.0 for this product. **It is not legal advice**; ask a lawyer where it
matters.

## The difference that matters here

Both let anyone use, change, sell and host the software, commercially too.

| | Apache-2.0 | AGPL-3.0 |
|---|---|---|
| Someone hosts a modified server for others | may keep the changes private | must offer those users the modified source |
| Someone ships a modified extension or server | may do so under other terms, keeping notices | must license it under AGPL-3.0 and give the source |
| Patents | contributors grant a licence; it ends for someone who sues over patents | contributors grant a licence too |
| Adoption | widely accepted by companies | some companies forbid AGPL software outright |
| A competing hosted service built on it | allowed, without giving anything back | allowed, but its modifications are public |

## Effect on each part

- **Server and dashboard.** This is where AGPL's network clause works: it is the part someone else could host.
- **`universal-eta` and `universal-eta-otel`** are imported into the user's own program. Under AGPL-3.0 that program may
  become subject to it, which would keep many people from instrumenting anything. A common arrangement is an AGPL server
  with Apache-2.0 client libraries and schemas; then the boundary between the two has to be kept clean.
- **Extension.** It runs on the user's device; AGPL mainly means that redistributed versions stay open.
- **A later proprietary managed service**, which the specification plans. While the owner holds all copyright, the owner
  may offer the code under other terms as well, whichever licence is public. Contributions from others change that:
  under Apache-2.0 they can be used in a proprietary service anyway; under AGPL-3.0 that needs their agreement, usually
  a contributor licence agreement, set up **before** the first outside contribution.
- **Changing later.** Versions already released stay available under their licence. Moving from Apache-2.0 to something
  stricter only affects new versions.

## Do the dependencies allow each?

From the [inventory](licences.md), and only for what is shipped:

| Dependency licences | With Apache-2.0 | With AGPL-3.0 |
|---|---|---|
| MIT, BSD, ISC, 0BSD, Zlib, CC0, PSF, Apache-2.0 | yes; keep their notices | yes; keep their notices |
| LGPL-3.0 (`psycopg`, server) | yes, used unmodified as a separate library; its terms still apply to it when you pass the image on | yes; LGPL-3.0 is compatible |
| MPL-2.0 (`certifi`, only through an optional SDK extra, not redistributed by this project) | yes | yes |

Nothing shipped rules out either. The container image also contains Debian system packages under their own licences,
which are separate programs and not inventoried here.

## Do the data sources allow each?

No public data is part of any distributable, and the choice of a code licence does not relicense data.

| Source | Its licence | In the repository | Effect of either choice |
|---|---|---|---|
| FreeInference, SyFI TraceLab | CC BY 4.0 | small metadata samples | the samples stay CC BY 4.0, with [attribution](../tests/fixtures/sources/ATTRIBUTION.md) |
| AgentTrace | Apache-2.0 | a small metadata sample | stays Apache-2.0 |
| Exgentic, Trace Commons | not cleared | nothing | none |

So either licence is possible, provided the samples are marked as not covered by it. Separate from any licence, this
project has approved these sources only for local research, training derived models and small samples, not for hosted
production use.

## If it helps to decide

- Choose **Apache-2.0** if the aim is that as many people as possible use it, including inside companies, and hosted
  copies by others are acceptable.
- Choose **AGPL-3.0** (with permissive client libraries) if it matters more that whoever hosts an improved version
  publishes the improvements.

The name and brand are protected by neither; that is a matter of trademark.
