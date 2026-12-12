# Known limitations

Dated evidence is in [operational validation](validation-2026-11-29.md),
[expanded options](validation-options-2026-11-29.md) and
[independent revalidation](revalidation-2026-11-29.md).

## Hi3D cloud

- Studio 1.3.4 provides an explicit [website-native image route](native-image-route-1.3.4.md)
  for numeric style presets: use `image_transport="web_native"` on both quote and
  generation. This uses the same subscription account and requires its existing
  web session. It is not a change to the provider's remote OAuth gateway.
- Native 2D style presets via OAuth returned error `1003` in two historical
  submissions. Native selectors are forwarded unchanged again in 1.3.2; the
  blanket block and prompt substitute from 1.3.1 have been removed. The upstream
  error remains unresolved. See the [evidence and missing diagnostics](oauth-image-styles.md).
- The OAuth gateway may reject historical task reads. Cached recovery needs valid
  account history and, for files, a registered GLB. `allow_cached=false` requires
  a live response.
- CLI recovery is a separate live read of completed records. It requires matching
  OAuth/web accounts and a verifiable task/GLB; it cannot replace unfinished-task
  polling.
- Legacy `image_to_3d`, `query_task` and task-based `download_asset` require OAuth
  identity verification in addition to CLI web login. The guard is intentional.
- Paid errors can be ambiguous. Do not automatically retry or restart a text-to-3D
  pipeline after a later failure. Inspect known task IDs and recover outputs first.
- Images have no quality or resolution setting on Hi3D (checked against the server's
  tool list on 2026-12-12): only the model, the aspect ratio and the style can be chosen,
  and neither the quote nor the task reports a size. One 1:1 GPT Image 2.6 Sunburst
  result measured 1024x1024; other aspect ratios were not measured.
- Nano-Banana 3 is offered by the website only (`image_transport="web_native"`), not by
  the OAuth server. It was checked with free quotes; no image was generated with it.
- The OAuth server keeps the download link it signed when a 3D task finished and does not
  renew it. About a day later the CDN answers HTTP 403 for it, so the server refuses
  `model_task_id` in texture, split and multicolor quotes ("asset download failed") and
  the model can no longer be downloaded from that link. Checked on 2026-12-12: all
  thirteen 3D tasks older than a day were refused; image links were not affected. Since
  1.5.0 Studio reads the website's fresh link for the same task and uses it, after
  checking that the website session belongs to the same account. Without that session
  the error says so; signing in with `auth_login_web`, or passing the GLB as `mesh`, works.
  A task younger than a day was not available to confirm the exact lifetime of the link.
- `cloud_split_model`, `cloud_multicolor_model` and `cloud_image_to_relief` (1.4.0) were
  checked with free live quotes only (20, 10 and 10 points). No paid submission was made,
  so the shape of their results, and polling or downloading them through `oauth_get_task`
  (several parts, EXR), is not confirmed.
- Hi3D controls prices, queues, available models, asset links and topology counts.
  Historical tests do not guarantee future availability or exact polygon counts.

## Local tools and coverage

- Full Blender integration has been exercised on macOS with Blender 5.3.0; the
  broader advertised Blender range is not exhaustively verified.
- CI checks unit tests, wheel installation and the catalog across OSes. It does
  not run paid generations or certify printing/embroidery hardware.
- Rigging and retopology success do not guarantee artistic quality, exact counts,
  printability of every input or fit of physical connectors.
- Automatic rig weights can deform loose garments poorly and need asset-specific
  repair. GLB/glTF now preserves all influences by default; consumers limited to
  four influences need explicit compatibility export and visual inspection.
  See [the rig/export regressions](skin-export-and-diagnostics-1.3.3.md).
- Slicer handoff requires an installed application. It does not install one or
  validate G-code. Optional neural/rendering dependencies need installation approval.
- Path confinement is not a sandbox; see [Security](../SECURITY.md).
- The 60-tool matrix (1.3.5) covers real operations, not every input, format, client,
  combination of parameters or clean installation.
