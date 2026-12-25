PREFIX      ?= $(HOME)/.local
BINDIR      ?= $(PREFIX)/bin
SHAREDIR    ?= $(PREFIX)/share/pause-on-dictate
ICONDIR     ?= $(HOME)/.local/share/icons/hicolor
UNITDIR     ?= $(HOME)/.config/systemd/user
CFLAGS      ?= -O2 -Wall -Wextra
INPUT_CODES ?= /usr/include/linux/input-event-codes.h

HOST_NAME = com.github.soham901.pause_on_dictate
EXT_ID    = ciembbddflapbnfhhmelkbgdboilihkp
# Chromium-based browsers that get the native messaging host, if installed.
BROWSERS  = google-chrome chromium BraveSoftware/Brave-Browser microsoft-edge vivaldi net.imput.helium

all: hotkey-watch

# Every KEY_* name, so any key can be used in a key binding.
keynames.h: $(INPUT_CODES)
	sed -n 's/^#define KEY_\([A-Z0-9_]*\)[[:space:]].*/\1/p' $< \
	  | grep -vxE 'MAX|CNT|RESERVED' \
	  | awk '{ printf "{\"%s\", KEY_%s},\n", tolower($$1), $$1 }' > $@

hotkey-watch: hotkey-watch.c keynames.h
	$(CC) $(CFLAGS) -o $@ hotkey-watch.c

install: hotkey-watch
	install -Dm755 hotkey-watch $(BINDIR)/hotkey-watch
	install -Dm755 pod $(BINDIR)/pod
	rm -f $(BINDIR)/pause-on-dictate  # the command's old name
	sed -i 's|$$HOME/.local/share/pause-on-dictate}"|$(SHAREDIR)}"|' $(BINDIR)/pod
	install -Dm644 pause-on-dictate.service $(UNITDIR)/pause-on-dictate.service
	install -Dm644 pause-on-dictate-icon.service $(UNITDIR)/pause-on-dictate-icon.service
	install -Dm755 icon/pod-icon.py $(SHAREDIR)/pod-icon.py
	install -Dm644 -t $(ICONDIR)/symbolic/apps icon/pod-*-symbolic.svg
	touch $(ICONDIR)  # makes desktops notice the new icons
	install -Dm755 chrome-extension/native-host.py $(SHAREDIR)/native-host.py
	install -Dm644 -t $(SHAREDIR)/chrome-extension \
	  chrome-extension/manifest.json chrome-extension/meet.js chrome-extension/voices.js chrome-extension/background.js \
	  chrome-extension/popup.html chrome-extension/popup.js chrome-extension/icon-*.png
	@for b in $(BROWSERS); do \
	  [ -d "$(HOME)/.config/$$b" ] || continue; \
	  d="$(HOME)/.config/$$b/NativeMessagingHosts"; mkdir -p "$$d"; \
	  printf '{"name":"%s","description":"pause-on-dictate","path":"%s","type":"stdio","allowed_origins":["chrome-extension://%s/"]}\n' \
	    "$(HOST_NAME)" "$(SHAREDIR)/native-host.py" "$(EXT_ID)" > "$$d/$(HOST_NAME).json"; \
	  echo "native host registered for $$b"; \
	done
	systemctl --user daemon-reload
	systemctl --user enable pause-on-dictate
	systemctl --user restart pause-on-dictate
	systemctl --user try-restart pause-on-dictate-icon
	@echo "Installed and running. Optional: pod icon on (top-bar icon), pod setup (browser extension)"

uninstall:
	$(BINDIR)/pod uninstall

# Icons are committed; rerun after editing chrome-extension/*.svg (needs ImageMagick).
icons:
	for i in icon icon-stop; do for n in 16 32 48 128; do \
	  convert -background none -density 1536 chrome-extension/$$i.svg \
	    -filter Lanczos -resize $${n}x$${n} chrome-extension/$$i-$$n.png; \
	done; done

clean:
	rm -f hotkey-watch keynames.h

.PHONY: all install uninstall clean icons
