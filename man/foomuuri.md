---
title: FOOMUURI
section: 8
header: User Manual
footer: Foomuuri 0.34
date: Oct 16, 2026
---

# NAME

foomuuri - multizone bidirectional nftables firewall


# SYNOPSIS

**foomuuri** [*OPTIONS*] *COMMAND*


# DESCRIPTION

**Foomuuri** is a multizone bidirectional firewall generator for nftables. It
is suitable for systems ranging from personal laptops to corporate router
firewalls. It supports advanced features such as a rich rule language,
IPv4/IPv6 rule splitting, dynamic DNS lookups, a D-Bus API and firewalld
emulation for NetworkManager's zone support.

Traffic filtering is organized into zones (such as `localhost`, `public`,
`internal`, and `dmz`) and directional `zone-zone` rule sections covering
incoming, outgoing, and forwarded packets.


# OPTIONS

**\--help**
: Print command-line help message and exit.

**\--version**
: Print version information and exit.

**\--verbose**
: Increase output verbosity. Can be specified multiple times for more detailed
output.

**\--quiet**
: Decrease output verbosity. Specify once to suppress warnings, or twice to
also suppress error messages.

**\--force**
: Force operations and skip extra checks.

**\--soft**
: Perform additional checks and avoid redundant operations. For example,
**iplist refresh** checks configured refresh intervals before fetching new
data from URLs or DNS and updates only modified sets.

**\--fork**
: Fork as a background daemon process (used with **dbus** and **monitor**).

**\--syslog**
: Send log messages to syslog in addition to standard output.

**\--set=OPTION=VALUE**
: Override a `foomuuri{}` configuration *OPTION* with *VALUE* (for example,
`--set=try_reload_timeout=30`).


# COMMANDS

**start**
: Read configuration files, generate a new nftables ruleset, validate it, and
load it into the kernel.

**stop**
: Remove the Foomuuri nftables table and rules from the kernel.

**reload**
: Reload the firewall configuration. Equivalent to running **start** followed
by **iplist refresh**.

**try-reload**
: Same as **reload**, with a timed confirmation prompt (default: 15 seconds)
to keep the new configuration. Automatically reverts to the previous ruleset
if no confirmation is received within the timeout. Recommended when editing
firewall rules on a remote system over SSH to prevent accidental lockouts.

**status**
: Show current operational status: whether Foomuuri, `foomuuri-dbus`, and
`foomuuri-monitor` are running, and the active interface-to-zone mapping.

**check**
: Read configuration files, generate the ruleset, and verify its syntax with
`nft --check` without loading it into the kernel.

**block**
: Load the "block all traffic" ruleset (`/usr/share/foomuuri/block.fw`) into
the kernel, dropping all incoming, outgoing, and forwarded packets.

**ruleset list [ZONE-ZONE]...**
: List the active ruleset currently loaded in the kernel. Lists the entire
ruleset by default, or only the specified **ZONE-ZONE** pair(s).

**macro list [NAME | VALUE]...**
: List all predefined and user-defined macros, or filter the output to macros
matching the specified *NAME*(s) or expansion *VALUE*(s).

**counter list [COUNTER]...**
: List packet and byte counts for all or specified named *COUNTER*(s).

**counter reset [COUNTER]...**
: Reset packet and byte counts to zero for all or specified named
*COUNTER*(s).

**iplist status [IPLIST]...**
: List the number of active entries in all or specified *IPLIST*(s)
(for example, `@blacklist`).

**iplist list [IPLIST]... [IPADDRESS]...**
: List active entries and their expiration timeouts for all or specified
*IPLIST*(s). If *IPADDRESS*(es) or subnets are given, only matching or
containing entries are shown.

**iplist add IPLIST [TIMEOUT] IPADDRESS [IPADDRESS]...**
: Dynamically add or refresh *IPADDRESS*(es) in *IPLIST*. The optional
*TIMEOUT* uses the same duration format as the `iplist{}` section, for
example `4h` or `7d`.

**iplist del IPLIST IPADDRESS [IPADDRESS]...**
: Delete *IPADDRESS*(es) from *IPLIST*.

**iplist flush [IPLIST]...**
: Delete all dynamically added entries from all or specified *IPLIST*(s),
restoring any static and cached entries from the configuration.

**iplist refresh [IPLIST]...**
: Refresh DNS, URL, and file sources for all or specified *IPLIST*(s)
immediately. With the **\--soft** option, the configured refresh interval is
checked before fetching new values from the URL or DNS.

**set interface INTERFACE zone {ZONE | -}**
: Dynamically move network *INTERFACE* to *ZONE*, or use `-` to remove it
from all zones, via the Foomuuri D-Bus service.

**dbus**
: Start the Foomuuri D-Bus daemon (normally managed by
`foomuuri-dbus.service`).

**monitor**
: Start the network connectivity monitor daemon (normally managed by
`foomuuri-monitor.service`).


# CONFIGURATION

User configuration files are read from */etc/foomuuri/\*.conf* in
alphabetical order, including all subdirectories. Static default definitions
(such as predefined service macros) are read from
*/usr/share/foomuuri/\*.conf* and can be overridden in */etc/foomuuri/*. Raw
nftables rules can be placed in */etc/foomuuri/\*.nft*.


## Example

A typical host firewall configuration in */etc/foomuuri/foomuuri.conf*:

```
zone {
  localhost
  public  *  # All network interfaces belong to zone "public"
}

public-localhost {  # Allow specified incoming traffic
  dhcp-client
  dhcpv6-client
  ping
  ssh
  drop log
}

localhost-public {  # Allow all outgoing traffic
  accept
}
```


# SYSTEMD UNITS

**foomuuri.service**
: Main systemd service that loads the firewall ruleset at boot before network
interfaces are brought up.

**foomuuri-boot.service**
: Early-boot service that loads the previous known-good ruleset
(*/var/lib/foomuuri/good.fw*) as a fallback before **foomuuri.service** runs.

**foomuuri-dbus.service**
: D-Bus daemon handling runtime zone-interface changes and optional firewalld
D-Bus emulation for NetworkManager.

**foomuuri-iplist.timer**, **foomuuri-iplist.service**
: Periodic timer (every 15 minutes by default) that refreshes DNS, URL, and
file sources for configured **iplist** sets.

**foomuuri-monitor.service**
: Network connectivity monitor daemon.


# FILES

*/etc/foomuuri/\*.conf*
: User configuration files.

*/etc/foomuuri/\*.nft*
: Raw nftables rules included in the generated ruleset.

*/usr/share/foomuuri/\*.conf*
: Default configuration files and predefined service macros.

*/usr/share/foomuuri/block.fw*
: Static "block all traffic" ruleset used by **foomuuri block**.

*/var/lib/foomuuri/good.fw*
: Previous known-good ruleset.

*/var/lib/foomuuri/iplist-cache.json*
: Persistent cache for resolved and manually added **iplist** entries.

*/var/lib/foomuuri/monitor.statistics*
: Network connectivity monitor status and latency statistics.

*/run/foomuuri/\**
: Runtime PID files for `foomuuri-dbus` and `foomuuri-monitor`.


# AUTHORS

Kim B. Heino, b@bbbs.net, Foobar Oy


# BUG REPORTS

Submit bug reports <https://github.com/FoobarOy/foomuuri/issues>


# SEE ALSO

**nft**(8), **prometheus-foomuuri-exporter**(1)

Full documentation <https://foomuuri.foobar.fi/latest/>
