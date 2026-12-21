# hook

Foomuuri can run an external command before and after starting, reloading,
and stopping. `pre_start` and `post_start` also run on `reload`,
`try-reload`, and `try-reload` rollback. This section configures those
commands. Example:

```
hook {
  pre_start  command-to-run with arguments before loading ruleset
  post_start echo firewall started
  pre_stop   /etc/foomuuri/pre_stop.sh
  post_stop  /etc/foomuuri/post_stop.sh with arguments
}
```
