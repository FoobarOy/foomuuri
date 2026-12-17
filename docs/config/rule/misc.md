# Miscellaneous Rules


## TCP & Packet Alterations


### mss

Sets the maximum segment size (MSS clamping) for matched traffic. Some
connections, such as IPsec or PPPoE, may require this. Example:

```
localhost-vpn {
  mss 1390
  ssh
  reject log
}
```

The special value `mss pmtu` can be used to calculate the value at
runtime, based on what the routing cache has observed via Path MTU
Discovery (PMTUD). Example:

```
forward {  # internal-public
  mss pmtu
}

output {   # localhost-public
  mss pmtu
}
```

[Matchers](matcher.md) can be used with `mss`, but [statements](statement.md)
cannot.


## Zone & Connection Tracking Modifiers


### szone, dzone, new_szone, new_dzone

These can be specified in the [zonemap](../section/zonemap.md) section to
match the original source or destination zone, and to change it to a new
zone. They are used to branch specific traffic out into its own zone, for
example to split `vpn` and `public` (non-VPN) traffic.


### conntrack, -conntrack

By default, rules are processed after the conntrack check (flag
`conntrack`). The flag `-conntrack` places a rule before that check.
Because the conntrack check accepts `established` and `related` packets,
normal rules only see `new` (and `untracked`) traffic, whereas `-conntrack`
rules see every packet regardless of connection state. This is useful for
counting all traffic rather than just new connections, or for matching
packets before conntrack verdicts are applied.

!!! warning

    `-conntrack` does not prevent packets from being tracked by conntrack;
     to bypass connection tracking altogether (for example on a high-load DNS
     server), use [`notrack`](statement.md#notrack) in a `raw` chain.

Example:

```
public-localhost {
  # Count all incoming traffic
  counter incoming_traffic continue -conntrack

  # Count incoming HTTP(S) traffic on a web server
  tcp dport 80 443 counter web_traffic_in continue -conntrack
  ...
}

localhost-public {
  # Count outgoing HTTP(S) traffic on a web server
  tcp sport 80 443 counter web_traffic_out continue -conntrack
  ...
}
```


### helper

The Linux kernel provides conntrack helper functionality for services that
open secondary data connections, such as `ftp`, `sip`, or `tftp`. You can
enable this by appending `helper "kernelname"` to a rule that specifies both
protocol and destination port. Quote the helper name so that it is not
expanded as a macro.

Example:

```
public-localhost {
  # ftp macro is defined as: tcp 21 helper "ftp"
  ftp saddr 192.0.2.1 drop
  ftp saddr 192.0.2.0/24
  tcp > 1000 helper "ftp"
}
```

Linux provides the following helpers: `amanda, ftp, h323, irc, netbios-ns,
pptp, sane, sip, snmp, tftp`.


## Raw Rules


### nft

A raw nftables rule can be written with `nft "raw rule here"`. For
example, the `https` rule can be written as:

```
public-localhost {
  nft "tcp dport 443 accept"
  nft "udp dport 443 accept"
  ...
}
```

`nft` can also be combined with matchers:

```
  # Jump to my-custom-chain for UDP traffic to ports 1000-2000
  udp 1000-2000 nft "jump my-custom-chain"
```

See the [nftables website](https://wiki.nftables.org/) for more
information about nftables syntax.
