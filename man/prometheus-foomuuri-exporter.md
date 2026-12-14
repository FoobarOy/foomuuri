---
title: PROMETHEUS-FOOMUURI-EXPORTER
section: 1
header: User Manual
footer: prometheus-foomuuri-exporter 0.34
date: Oct 16, 2026
---

# NAME

prometheus-foomuuri-exporter - Prometheus exporter for Foomuuri metrics


# SYNOPSIS

**prometheus-foomuuri-exporter** [*OPTIONS*]


# DESCRIPTION

**prometheus-foomuuri-exporter** reads Foomuuri metrics and exports them
to Prometheus.


# OPTIONS

**\--help**
: Print help and exit.

**\--address ADDRESS**
: Listen address. (default: ::)

**\--port PORT**
: Listen port number. (default: 11041)

**\--tls-certificate FILENAME**
: TLS certificate file name.

**\--tls-key FILENAME**
: TLS key file name.

**\--no-monitor-statistics**
: Do not export Foomuuri Monitor statistics.

**\--no-ruleset-statistics**
: Do not export ruleset statistics.

**\--statistics-file FILENAME**
: Foomuuri Monitor statistics file name.
(default: `/var/lib/foomuuri/monitor.statistics`)

**\--set-include REGEXP**
: Set names to be included in ruleset size statistics. (default: `.`)

**\--set-exclude REGEXP**
: Set names to be excluded from ruleset size statistics. (default: `^_`)

**\--counter-include REGEXP**
: Counter names to be included in ruleset traffic statistics. (default: `.`)

**\--counter-exclude REGEXP**
: Counter names to be excluded from ruleset traffic statistics. (default: `$^`)


# METRICS

The exporter serves the following Prometheus metrics:

**foomuuri_monitor_up{type, name}** (gauge)
: Target or group connectivity status (`1` = up, `0` = down).

**foomuuri_monitor_packet_loss_ratio{type, name}** (gauge)
: Average ping packet loss ratio (`0.0` to `1.0`) for each monitor target.

**foomuuri_monitor_ping_seconds{type, name}** (gauge)
: Average network round-trip time in seconds for each monitor target.

**foomuuri_set_elements{name}** (gauge)
: Combined number of IPv4 and IPv6 elements in each iplist.

**foomuuri_counter_bytes_total{name}** (counter)
: Total bytes matched by each named counter.

**foomuuri_counter_packets_total{name}** (counter)
: Total packets matched by each named counter.


# AUTHORS

Kim B. Heino, b@bbbs.net, Foobar Oy


# BUG REPORTS

Submit bug reports <https://github.com/FoobarOy/foomuuri/issues>


# SEE ALSO

**foomuuri**(8)

Full documentation <https://foomuuri.foobar.fi/latest/>
