include $(TOPDIR)/rules.mk

PKG_NAME:=deco-monitor
PKG_VERSION:=0.1.0
PKG_RELEASE:=3
PKG_LICENSE:=GPL-3.0-only MIT
PKG_LICENSE_FILES:=LICENSE LICENSE.protocol

include $(INCLUDE_DIR)/package.mk

define Package/deco-monitor
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Read-only TP-Link Deco mesh monitor
  DEPENDS:=+python3-light +python3-urllib +python3-openssl +python3-codecs +python3-cryptodome +rpcd +uci
endef

define Package/deco-monitor/description
  Poll a local Deco mesh independently of LuCI and expose a sanitised,
  cached version 1 deco.status method. Disabled until configured.
endef

define Package/deco-monitor/conffiles
/etc/config/deco
/etc/deco-monitor/password
endef

Build/Compile=

define Build/Prepare
	mkdir -p $(PKG_BUILD_DIR)
endef

define Package/deco-monitor/install
	$(INSTALL_DIR) $(1)/etc/config $(1)/etc/init.d $(1)/usr/libexec/rpcd
	$(INSTALL_DIR) $(1)/usr/libexec/deco-monitor/deco_monitor $(1)/usr/share/rpcd/acl.d
	$(INSTALL_CONF) ./files/etc/config/deco $(1)/etc/config/deco
	$(INSTALL_BIN) ./files/etc/init.d/deco-monitor $(1)/etc/init.d/deco-monitor
	$(INSTALL_BIN) ./files/usr/libexec/rpcd/deco $(1)/usr/libexec/rpcd/deco
	$(INSTALL_BIN) ./files/usr/libexec/deco-monitor/monitor $(1)/usr/libexec/deco-monitor/monitor
	$(INSTALL_DATA) ./files/usr/libexec/deco-monitor/deco_monitor/*.py $(1)/usr/libexec/deco-monitor/deco_monitor/
	$(INSTALL_DATA) ./files/usr/share/rpcd/acl.d/deco-monitor.json $(1)/usr/share/rpcd/acl.d/
	$(INSTALL_DIR) $(1)/etc/deco-monitor $(1)/usr/share/licenses/deco-monitor
	chmod 700 $(1)/etc/deco-monitor
	$(INSTALL_DATA) ./LICENSE ./LICENSE.protocol ./THIRD_PARTY.md $(1)/usr/share/licenses/deco-monitor/
endef

define Package/deco-monitor/preinst
#!/bin/sh
if [ -z "$$IPKG_INSTROOT" ] && [ -x /etc/init.d/deco-monitor ]; then
	/etc/init.d/deco-monitor stop
fi
exit 0
endef

define Package/deco-monitor/postinst
#!/bin/sh
[ -n "$$IPKG_INSTROOT" ] || /etc/init.d/rpcd restart
exit 0
endef

define Package/deco-monitor/postrm
#!/bin/sh
if [ -z "$$IPKG_INSTROOT" ]; then
	rm -f /var/run/deco-monitor/status.json /var/run/deco-monitor/lock
	rmdir /var/run/deco-monitor 2>/dev/null
	/etc/init.d/rpcd restart
fi
exit 0
endef

$(eval $(call BuildPackage,deco-monitor))
