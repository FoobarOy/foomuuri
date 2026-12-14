# Foomuuri - Multizone bidirectional nftables firewall.

.PHONY: all lint test devel clean distclean install sysupdate release tar

CURRENT_VERSION		?= $(shell grep ^VERSION src/foomuuri | awk -F\' '{ print $$2 }')

# Default target is to run lint and test

all: lint test

# Run testsuite and check source
#
# Enable test coverage report:  make clean test COVERAGE=y && coverage html

lint test:
	$(MAKE) -C test $@

# Generate firewall ruleset to file, used in development

devel:
	unshare --map-root-user --net src/foomuuri --set=etc_dir=../devel --set=share_dir=etc --set=state_dir=../devel --set=run_dir=../devel check

# Delete created files

clean distclean:
	rm -rf src/__pycache__ prometheus/__pycache__ src/tests/__pycache__ htmlcov .ruff_cache
	rm -f .coverage foomuuri-*.tar.gz
	$(MAKE) -C test $@

# Install current source to DESTDIR

BINDIR			?= /usr/sbin
SYSTEMD_SYSTEM_LOCATION	?= /usr/lib/systemd/system

install:
	mkdir -p $(DESTDIR)/etc/foomuuri/
	mkdir -p $(DESTDIR)$(BINDIR)/
	install -m 0755 src/foomuuri $(DESTDIR)$(BINDIR)/
	mkdir -p $(DESTDIR)/usr/lib/sysctl.d/
	install -m 0644 etc/50-foomuuri.conf $(DESTDIR)/usr/lib/sysctl.d/50-foomuuri.conf
	mkdir -p $(DESTDIR)/usr/share/foomuuri/
	install -m 0644 etc/default.services.conf $(DESTDIR)/usr/share/foomuuri/
	install -m 0644 etc/static.nft $(DESTDIR)/usr/share/foomuuri/
	install -m 0644 etc/block.fw $(DESTDIR)/usr/share/foomuuri/
	mkdir -p $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri.service $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri-boot.service $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri-dbus.service $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri-iplist.service $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri-iplist.timer $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	install -m 0644 systemd/foomuuri-monitor.service $(DESTDIR)$(SYSTEMD_SYSTEM_LOCATION)/
	mkdir -p $(DESTDIR)/usr/lib/tmpfiles.d/
	install -m 0644 systemd/foomuuri.tmpfilesd $(DESTDIR)/usr/lib/tmpfiles.d/foomuuri.conf
	mkdir -p $(DESTDIR)/run/foomuuri/
	mkdir -p $(DESTDIR)/var/lib/foomuuri/
	mkdir -p $(DESTDIR)/usr/share/dbus-1/system.d/
	mkdir -p $(DESTDIR)/usr/share/polkit-1/actions/
	install -m 0644 systemd/fi.foobar.Foomuuri1.conf $(DESTDIR)/usr/share/dbus-1/system.d/
	install -m 0644 systemd/fi.foobar.Foomuuri1.policy $(DESTDIR)/usr/share/polkit-1/actions/
	install -m 0644 firewalld/fi.foobar.Foomuuri-FirewallD.conf $(DESTDIR)/usr/share/dbus-1/system.d/
	install -m 0644 firewalld/dbus-firewalld.conf $(DESTDIR)/usr/share/foomuuri/
	mkdir -p $(DESTDIR)/usr/share/man/man8
	install -m 0644 man/foomuuri.8 $(DESTDIR)/usr/share/man/man8/
	mkdir -p $(DESTDIR)/usr/share/man/man1
	install -m 0644 man/prometheus-foomuuri-exporter.1 $(DESTDIR)/usr/share/man/man1/

# Install current source to local system's root

sysupdate:
	make install DESTDIR=/
	systemctl daemon-reload

# Make new release

release: lint test clean
	@if [ -z "$(VERSION)" ]; then \
		echo "Usage: make release VERSION=x.xx"; \
		echo; \
		echo "Current: $(CURRENT_VERSION)"; \
		exit 1; \
	fi
	git diff --exit-code
	git diff --cached --exit-code
	grep --quiet VERSION=$(VERSION) misc/webdoc/Makefile || false "Update misc/webdoc/versions.json and Makefile"
	sed -i -e "s@^\(## ${VERSION} .\)20..-xx-xx.@\1$(shell date +'%Y-%m-%d')\)@" CHANGELOG.md
	sed -i -e "s@^\(VERSION = '\).*@\1$(VERSION)'@" src/foomuuri
	sed -i -e "s@^\(footer: .* \).*@\1$(VERSION)@" man/foomuuri.md man/prometheus-foomuuri-exporter.md
	sed -i -e "s@^\(date: \).*@\1$(shell date +'%b %d, %Y')@" man/foomuuri.md man/prometheus-foomuuri-exporter.md
	make --directory=man
	git diff
	git add CHANGELOG.md src/foomuuri man/foomuuri.md man/foomuuri.8 man/prometheus-foomuuri-exporter.md man/prometheus-foomuuri-exporter.1
	git commit --message="v$(VERSION)"
	git tag "v$(VERSION)"
	@echo
	@echo "== TODO =="
	@echo "git push && git push --tags"
	@echo "GitHub release: https://github.com/FoobarOy/foomuuri/releases/new"

# Build tarball locally

tar: clean
	tar cavf foomuuri-$(CURRENT_VERSION).tar.gz --transform=s,,foomuuri-$(CURRENT_VERSION)/, --show-transformed .gitignore *
