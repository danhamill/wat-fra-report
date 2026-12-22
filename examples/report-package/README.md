# Browsable example report package

This compact synthetic package contains all three report types for the same `ExampleRain` model state. Open [`index.html`](./index.html) and use the model-state catalog to move between reports.

The package can also be published with GitHub Pages. A repository administrator must enable Pages in **Settings > Pages** and select **GitHub Actions** as the source. After this change is merged, the `Publish example report` workflow publishes the package when its files change; it can also be run manually from the Actions tab. The default site URL is `https://danhamill.github.io/wat-fra-report/`, unless a custom domain is configured.

Pages availability for private repositories depends on the GitHub plan, and a Pages site may be publicly accessible even if its repository is private. Check the site's visibility before publishing; do not put real study results or other sensitive data in this example package.

Included reports:

- Hydrologic Sampler Statistics Report: 10 realizations, 40 complete lifecycles, and 120 events;
- Sampling Season Report: the same 10 realizations, 40 complete lifecycles, and 120 structured HSX events; and
- Output Variable Report: three frequency outputs, 10 realization curves, three outflow convergence quantiles, and 400 Output Variable cells.

Two Output Variable cells intentionally contain no-data so the missing-data workflow is visible. The other two reports are valid with no warnings.

The data are illustrative and are not study results. Result sources (`.hsr`, `.hsx`, and `.dss`) are fingerprinted in each manifest but are not copied into the report bundles, matching production archive behavior. Local source paths were replaced with the generic `C:\example\wat-fra-report\ExampleStudy` path.

For shorter Windows and Git paths, each content-addressed run directory was renamed to `run-example`. This static showcase uses the current project name in its labels and placeholder paths; fingerprints still identify the original synthetic captures.
