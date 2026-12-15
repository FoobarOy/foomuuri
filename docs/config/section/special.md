# prerouting, postrouting, forward, input, output

These sections are used to specify packet-mangling rules. Mangle rules
are processed before the normal zone-zone filtering rules.

* `prerouting` applies to all incoming packets
* `postrouting` applies to all outgoing packets
* `forward` applies to all forwarded packets (for example, `internal-public`)
* `input` applies to all packets destined for `localhost` (`public-localhost`)
* `output` applies to all locally generated packets (`localhost-public`)

These sections are primarily used to modify packets (such as
[setting a packet mark](../rule/matcher.md#mark_set) or
[MSS clamping](../rule/misc.md#mss)), or to immediately `drop` or `reject`
packets.

Example:

```
prerouting {
  # Do nothing if the mark is already set
  mark_match -0x0000/0xff00 accept

  # Use mark 0x300 for SSH traffic from eth2 and accept it
  iifname eth2 ssh mark_set 0x300/0xff00

  # Use mark 0x200 for other traffic coming from eth2 and accept it
  iifname eth2 mark_set 0x200/0xff00

  # Set the default mark 0x100 on all other packets
  mark_set 0x100/0xff00
}
```

The chain type and hook priority can also be specified. Example:

```
prerouting filter raw {
  ...
}

postrouting nat srcnat + 20 {
  ...
}
```

These sections are special and cannot be used on their own to allow traffic:

* A `drop` or `reject` rule drops or rejects the packet immediately.
* An `accept` rule (which is also the default rule in these sections) only
  accepts the packet within this hook and lets processing continue to other
  special sections and the [`zone-zone`](zonezone.md) section. An `accept`
  here is **not** enough to allow traffic through the firewall - the
  corresponding `zone-zone` section (and all other matching special
  sections) must also accept the packet for it to pass.

See the
[Netfilter packet flow diagram](https://upload.wikimedia.org/wikipedia/commons/3/37/Netfilter-packet-flow.svg)
for the detailed section processing order.
