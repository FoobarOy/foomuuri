# zone-any, any-zone, any-any

These sections define common rules, for zone-zone policies
sharing the same source zone (zone-any), the same destination zone
(any-zone), or any combination of zones (any-any).

At ruleset generation time, these [rules](../rule/index.md) are prepended to the rule
lists of the corresponding zone-zone policies, thus effectively
preceding them. Consequently, Foomuuri does not add a final
`drop log` rule to these sections; it is instead added to the
specific zone-zone sections.

**Beware**:
  - [`localhost-localhost`](zonezone.md#localhost-localhost) is an
    exception — these rules are *never* added to that zone policy.
  - *These do not constitute independent filtering policies*. Their
    rules are only effective within the corresponding zone-zone
    policies and therefore do not apply to traffic that cannot be
    mapped to a zone.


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

The `szone -public` matcher can be used in a rule to exclude it from
`public-localhost`. Example:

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
