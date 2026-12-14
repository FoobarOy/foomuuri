# Prometheus Exporter

Foomuuri includes `prometheus-foomuuri-exporter`, a Prometheus exporter
that exposes metrics for [Foomuuri Monitor](monitor.md) connectivity checks,
nftables iplist/set element counts, and named traffic
[counters](../config/rule/logging.md#counter).


## Running the Exporter

Enable and start the systemd service:

```
systemctl enable --now prometheus-foomuuri-exporter.service
```

By default, the exporter listens on `[::]:11041` (all IPv4 and IPv6
addresses) and serves metrics at `/metrics`. Remember to allow incoming TCP
port `11041` from your Prometheus server in Foomuuri's firewall rules.

Command-line options for the service can be configured in the `OPTIONS`
variable in `/etc/default/prometheus-foomuuri-exporter`.


## Command-Line Options

* `--address ADDRESS`: listen address (default: `::`)
* `--port PORT`: listen port number (default: `11041`)
* `--tls-certificate FILENAME`: TLS certificate file for HTTPS
* `--tls-key FILENAME`: TLS private key file for HTTPS
* `--no-monitor-statistics`: disable Foomuuri Monitor metrics
* `--no-ruleset-statistics`: disable nftables ruleset set and counter metrics
* `--statistics-file FILENAME`: path to Foomuuri Monitor's statistics file
  (default: `/var/lib/foomuuri/monitor.statistics`)
* `--set-include REGEXP`: include matching set names (default: `.`)
* `--set-exclude REGEXP`: exclude matching set names (default: `^_`,
  excluding internal sets)
* `--counter-include REGEXP`: include matching named counters (default: `.`)
* `--counter-exclude REGEXP`: exclude matching named counters (default: `$^`)


## Exported Metrics

### Monitor Metrics

Read from Foomuuri Monitor's statistics file:

* `foomuuri_monitor_up{type, name}` (gauge): target or group connectivity
  status (`1` = up, `0` = down)
* `foomuuri_monitor_packet_loss_ratio{type, name}` (gauge): average ping
  packet loss ratio (`0.0` to `1.0`)
* `foomuuri_monitor_ping_seconds{type, name}` (gauge): average round-trip
  time in seconds

### Ruleset Metrics

Read from `nft --json list sets` and `list counters` in `inet foomuuri`:

* `foomuuri_set_elements{name}` (gauge): combined number of IPv4 and IPv6
  elements in each set
* `foomuuri_counter_bytes_total{name}` (counter): total bytes matched by
  each named counter
* `foomuuri_counter_packets_total{name}` (counter): total packets matched by
  each named counter
