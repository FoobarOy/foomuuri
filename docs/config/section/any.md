# zone-any, any-zone, any-any

These sections are similar to a [`zone-zone`](zonezone.md) section, but
their [rules](../rule/index.md) apply to all `zone-zone` sections that share
the same source zone (`zone-any`), the same destination zone (`any-zone`),
or any combination of zones (`any-any`).

At ruleset generation time, Foomuuri prepends these rules to every matching
`zone-zone` section, except
[`localhost-localhost`](zonezone.md#localhost-localhost). Because these
sections are not independent filtering chains, their rules take effect only
as part of those `zone-zone` sections:

* They are processed before the section's own `zone-zone` rules.
* Foomuuri does not add a final `drop log` or `reject log` rule to them;
  the final rule is added to each specific `zone-zone` section instead.
* They do not apply to traffic on interfaces that cannot be mapped to a
  zone. To drop, reject, or mangle unmapped traffic, use
  [special sections](special.md); to allow it, assign the interface to a
  zone (or use a catch-all `*` interface in [`zone`](zone.md)).

Example:

```
localhost-any {
  # Allow ping and SSH from localhost, regardless of destination.
  ping
  ssh

  # The final drop/reject rule is usually added to a specific
  # localhost-zone section, not to localhost-any.
}

localhost-public {
  # Accept all localhost-any rules (ping, SSH), plus HTTPS.
  https
  reject log
}

localhost-internal {
  # Accept all localhost-any rules (ping, SSH), plus DNS queries.
  domain
  reject log
}
```

The `szone` and `dzone` matchers can be used to restrict a rule to specific
zones, or negated (such as `szone -public` or `dzone -public`) to exclude
specific zones. Example:

```
any-localhost {
  ssh                  # Allow SSH from anywhere
  https szone -public  # Allow HTTPS from anywhere except from public
}

localhost-any {
  ssh                  # Allow SSH to anywhere
  vnc dzone -public    # Allow VNC to anywhere except to public
}
```


## Processing Order

When traffic goes from `localhost` to `public`, the applicable sections are
evaluated in the following order:

1. `any-any` rules
2. `any-public` rules
3. `localhost-any` rules
4. `localhost-public` rules (the final rule is added here even if
   `localhost-public` is missing from the configuration)

Within the resulting `zone-zone` section, rules are still ordered according
to the standard [`zone-zone` processing order](zonezone.md#processing-order).
