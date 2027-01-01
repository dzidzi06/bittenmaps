# BittenMaps — reconstruction and deployment

## Canonical live addresses

- Public Pages hostname: https://bittenmaps.pages.dev
- Cloudflare Pages project: `bittenmaps`
- Pages production entrypoint: `cloudflare/pages/_worker.js`
- Pages origin (application + API): `bittenmaps-redesign-test` Worker
- Worker TEST URL: https://bittenmaps-redesign-test.belgasmiramzi.workers.dev
- Legacy Worker name: `bittenmaps` (keep until Pages and its data paths are fully validated)

## Source of truth

- Application source and validated interface: branch `bittenmaps-redesign`
- Release snapshot: branch `backup/pages-release-2027-01-01`
- Release base commit: `0532319942adba9beb9c9b793c19d70066e8d8b4`
- Keep `main` separate; do not merge the historical divergent branch blindly.
- Do not delete the archive or baseline branches as part of routine cleanup.

## Rebuild Pages

1. Create/retain Cloudflare Pages project `bittenmaps`.
2. Direct-upload a deployment containing this file as `_worker.js`.
3. Check that the deployment reports success.
4. Verify `/`, representative static assets, and the app API routes on https://bittenmaps.pages.dev.
5. Keep the TEST Worker available as the origin; do not remove it while Pages uses it.

The Pages entrypoint forwards request method, path, query, headers and request body to the validated Worker. No application data is copied into Pages.

## Rebuild the application Worker

Use the repository's existing Wrangler configuration and deployment workflow from the validated branch. Check `wrangler.jsonc` and `.github/workflows/deploy-redesign.yml` before deploying. The workflow is expected to target only `bittenmaps-redesign-test`. Never change the target to production as part of a routine test.

## Data and collectors

The active collectors and data manifests are in the repository. Preserve the TaoSwap-based Alpha/Root, transfers and Conviction collection paths and their generated public data. Do not delete empty JSON files or older baseline data merely because a file is currently empty; some are expected by the app and collector manifests.

## Cleanup policy

- Keep the TEST Worker because Pages currently proxies to it.
- Keep the Pages project because it owns the public hostname.
- Keep the legacy `bittenmaps` Worker until the public Pages site and all API paths are confirmed stable and no required production route or data binding depends on it.
- Do not delete Git branches without checking whether active workflows, open PRs, or recovery points reference them.
- No D1, KV namespace or Queue resources were returned by the account inventory on 2027-01-01. Recheck before adding storage dependencies.
