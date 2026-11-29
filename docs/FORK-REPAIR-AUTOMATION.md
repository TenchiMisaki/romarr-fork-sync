# ROMarr fork repair observer

The observer on Tenchi-dev VM999 runs 15 minutes after each check completes. It
fetches public refs into a separate bare Git cache, checks whether the two tips
merge cleanly, and reports the result to the user journal. It uses no GitHub App
credential and cannot prepare or publish a repair. The normal upstream validator
and direct publisher use independent services.

## Historical NAS repair

The original upstream #312 conflict is already incorporated into fork main. Keep
its exact blob identities and expected trees as regression fixtures. The rule
runs only through explicit offline replay with both immutable source commits.
Regular observation reports conflicts for review, even when they match the
historical fixture.

The former repair publisher code is retained with its regression tests. Its
systemd service and timer are retired. Preserve the former units, state and
journal when decommissioning the legacy timer on an existing installation.
