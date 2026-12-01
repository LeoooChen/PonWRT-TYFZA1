// SPDX-License-Identifier: GPL-2.0-or-later
/*
 * Native Taurus PON platform binding and MAC state observation.
 * Register definitions: GPL Cortina-Access 2015 aal_pon.c/aal_mpcp.c,
 * Realtek Taurus register header, and the TYFZA1 stock DTB NI resources.
 */
#include <linux/bitfield.h>
#include <linux/delay.h>
#include <linux/io.h>
#include <linux/i2c.h>
#include <linux/etherdevice.h>
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/rtnetlink.h>
#include <linux/unaligned.h>
#include "rtl9617c-pon.h"
#include "rtl9617c-bosa.h"
#include "rtl9617c-pon-fec.h"

#define PON_EPON_MODE BIT(0)
#define EPON_STATUS 0x0010
#define MPCP_REGISTERED 0x2014

int rtl_pon_stop_locked(struct rtl9617c_pon *pon)
{
	int ret;

	lockdep_assert_held(&pon->control_lock);
	if (rtl_pon_mode_is_epon(pon->mode)) {
		int stopped;

		ret = rtl_pon_epon_traffic_locked(pon, false);
		stopped = rtl_pon_mpcp_stop_locked(pon);
		if (!ret)
			ret = stopped;
	} else {
		gpiod_set_value_cansleep(pon->tx_disable, 1);
		ret = pon->fe_enabled ? rtl_pon_fe_configure_locked(pon, false) : 0;
		if (pon->mode == RTL_PON_GPON)
			rtl_pon_gpon_stop_locked(pon);
		else
			rtl_pon_xgpon_stop_locked(pon);
	}
	return ret;
}

int rtl_pon_serdes_configure(struct rtl9617c_pon *pon, enum rtl_pon_mode mode)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = rtl_pon_serdes_configure_locked(pon, mode);
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_epon_prepare(struct rtl9617c_pon *pon)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = rtl_pon_epon_prepare_locked(pon);
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_epon_traffic(struct rtl9617c_pon *pon, bool enable)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = rtl_pon_mode_is_epon(pon->mode) ?
		rtl_pon_epon_traffic_locked(pon, enable) : -EOPNOTSUPP;
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_mpcp_stop(struct rtl9617c_pon *pon)
{
	int ret = 0;

	mutex_lock(&pon->control_lock);
	if (rtl_pon_mode_is_epon(pon->mode)) {
		int stopped;

		ret = pon->fe_enabled ? rtl_pon_fe_configure_locked(pon, false) : 0;
		stopped = rtl_pon_mpcp_stop_locked(pon);
		if (!ret)
			ret = stopped;
	} else
		ret = -EOPNOTSUPP;
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_mpcp_configure(struct rtl9617c_pon *pon)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = rtl_pon_mpcp_configure_locked(pon);
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_pdc_configure(struct rtl9617c_pon *pon)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = pon->gpon_drain.phase || pon->xgpon_recovery_phase ? -EBUSY :
		rtl_pon_pdc_configure_locked(pon);
	mutex_unlock(&pon->control_lock);
	return ret;
}

int rtl_pon_puc_configure(struct rtl9617c_pon *pon)
{
	int ret;

	mutex_lock(&pon->control_lock);
	ret = pon->gpon_drain.phase || pon->xgpon_recovery_phase ? -EBUSY :
		rtl_pon_puc_configure_locked(pon);
	mutex_unlock(&pon->control_lock);
	return ret;
}

static ssize_t state_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	u32 control = readl(pon->control);
	u32 status = 0, registered = 0;

	if (!(control & PON_EPON_MODE))
		return sysfs_emit(buf, "family=gpon control=%08x serdes_reset_n=%u register_reset_n=%u\n",
			control, !!(control & BIT(1)), !!(control & BIT(2)));
	status = readl(pon->mac + EPON_STATUS);
	registered = readl(pon->mac + MPCP_REGISTERED);
	return sysfs_emit(buf,
		"family=%s control=%08x serdes_reset_n=%u register_reset_n=%u epon_status=%08x signal_loss=%u pcs10g_sync=%u pcs1g_sync=%u registered_llids=%08x\n",
		control & PON_EPON_MODE ? "epon" : "gpon",
		control, !!(control & BIT(1)), !!(control & BIT(2)), status,
		!!(status & BIT(0)), !!(status & BIT(1)), !!(status & BIT(2)), registered);
}
static DEVICE_ATTR_RO(state);

static ssize_t led_state_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	unsigned int enabled, state = 0;
	ssize_t size;

	mutex_lock(&pon->lock);
	if (rtl_pon_mode_is_epon(pon->mode)) {
		enabled = pon->mpcp_enabled;
	} else if (pon->mode == RTL_PON_GPON) {
		enabled = pon->gpon_enabled;
		state = (readl(pon->mac + 0x60bc) >> 16) & 7;
	} else {
		enabled = pon->xgpon_enabled;
		state = readl(pon->mac + 0x4d30) & 7;
	}
	/* One snapshot prevents a mode switch from mixing EPON and ITU registers. */
	size = sysfs_emit(buf, "mode=%s enabled=%u los=%u state=%u registered=%u registered_mask=%08x session=%llu\n",
		rtl_pon_mode_name(pon->mode), enabled, !!(readl(pon->optical_status) & BIT(3)),
		state, !!pon->registered, pon->registered, pon->itu_line_epoch);
	mutex_unlock(&pon->lock);
	return size;
}
static DEVICE_ATTR_RO(led_state);

static ssize_t bosa_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);

	return rtl9617c_bosa_state(pon->bosa_dev, buf);
}

static ssize_t bosa_store(struct device *dev, struct device_attribute *attr,
			 const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool prepare;
	int ret = kstrtobool(buf, &prepare);

	if (ret)
		return ret;
	if (!prepare)
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	ret = rtl_pon_stop_locked(pon);
	if (!ret)
		ret = rtl9617c_bosa_prepare(pon->bosa_dev);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(bosa);

static ssize_t serdes_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;

	mutex_lock(&pon->lock);
	size = rtl_pon_serdes_state(pon, buf);
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t serdes_store(struct device *dev, struct device_attribute *attr,
			   const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	unsigned int mode;
	int ret;

	for (mode = 0; mode < RTL_PON_MODE_COUNT; mode++)
		if (sysfs_streq(buf, rtl_pon_mode_name(mode)))
			break;
	if (mode == RTL_PON_MODE_COUNT)
		return -EINVAL;
	ret = rtl_pon_serdes_configure(pon, mode);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(serdes);

static ssize_t serdes_registers_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_serdes_registers(pon, buf);
	mutex_unlock(&pon->lock);
	return size;
}
static DEVICE_ATTR_RO(serdes_registers);

static ssize_t optical_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	u32 status = readl(pon->optical_status);
	return sysfs_emit(buf, "control=%08x status=%08x rx_los=%u module_absent=%u tx_signal_detect=%u tx_fault=%u tx_disabled=%u irq_count=%u last_irq=%08x xgpon_rogue_at0=%u xgpon_rogue_at1=%u xgpon_rogue_pending=%u\n",
		readl(pon->optical_control), status, !!(status & BIT(3)), !!(status & BIT(2)),
		!!(status & BIT(1)), !!(status & BIT(0)), gpiod_get_value_cansleep(pon->tx_disable),
		pon->optical_irq_count, pon->last_optical_irq,
		READ_ONCE(pon->xgpon_rogue_count[0]), READ_ONCE(pon->xgpon_rogue_count[1]),
		READ_ONCE(pon->xgpon_rogue_pending));
}
static DEVICE_ATTR_RO(optical);

static ssize_t transceiver_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);

	return rtl9617c_bosa_diagnostics(pon->bosa_dev, buf);
}
static DEVICE_ATTR_RO(transceiver);

static ssize_t mac_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_mode_is_epon(pon->mode) ? rtl_pon_epon_state(pon, buf) : rtl_pon_itu_state(pon, buf);
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t mac_store(struct device *dev, struct device_attribute *attr,
			const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool prepare;
	int ret = kstrtobool(buf, &prepare);
	if (ret)
		return ret;
	if (!prepare)
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	if (rtl_pon_mode_is_epon(pon->mode))
		ret = rtl_pon_epon_prepare_locked(pon);
	else if (pon->mode == RTL_PON_GPON)
		ret = rtl_pon_gpon_prepare_locked(pon);
	else
		ret = rtl_pon_xgpon_prepare_locked(pon);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(mac);

static ssize_t activation_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;

	mutex_lock(&pon->lock);
	if (rtl_pon_mode_is_epon(pon->mode)) {
		mutex_unlock(&pon->lock);
		return -EOPNOTSUPP;
	}
	if (pon->mode == RTL_PON_XGPON || pon->mode == RTL_PON_XGSPON) {
		size = sysfs_emit(buf, "enabled=%u omcc=%u omcc_onu_id=%u omcc_gem=%u error=%d irq_count=%llu last_irq=%08x key_ready=%u key_state=%u active_key=%u key_reports=%llu tk4=%llu tk5=%llu recovering=%u last_events=%08x deactivations=%llu mac_resets=%llu reset_reason=%u health_matches=%u restore_pending=%u dying_gasp_ready=%u dying_gasp_tx=%llu dying_gasp_error=%d\n",
			pon->xgpon_enabled, pon->xgpon_omcc_ready, pon->xgpon_omcc_id,
			pon->xgpon_omcc_id, pon->xgpon_activation_error ?: pon->xgpon_aes.error, pon->xgpon_irq_count,
			pon->xgpon_last_irq, pon->xgpon_key_ready, pon->xgpon_key_state,
			pon->xgpon_active_key + 1, pon->xgpon_key_reports, pon->xgpon_key_tk4,
			pon->xgpon_key_tk5, pon->xgpon_recover, pon->xgpon_last_transitions,
			pon->xgpon_deactivations, pon->xgpon_mac_resets, pon->xgpon_reset_reason,
			pon->xgpon_health_matches, pon->xgpon_restore_pending,
			!!READ_ONCE(pon->dying_gasp_packet), READ_ONCE(pon->dying_gasp_tx),
			READ_ONCE(pon->dying_gasp_error));
		mutex_unlock(&pon->lock);
		return size;
	}
	size = sysfs_emit(buf,
		"enabled=%u omcc=%u omcc_onu_id=%u omcc_gem=%u ds_fec=%u error=%d irq_count=%llu last_irq=%08x key_switches=%llu recovering=%u\n",
		pon->gpon_enabled, pon->gpon_omcc_ready, pon->gpon_omcc_onu_id,
		pon->gpon_omcc_gem, pon->gpon_ds_fec, pon->gpon_activation_error,
		pon->gpon_irq_count, pon->gpon_last_irq, pon->gpon_key_switches, pon->gpon_recover);
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t activation_store(struct device *dev, struct device_attribute *attr,
				const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool enable;
	int ret = kstrtobool(buf, &enable);

	if (ret)
		return ret;
	mutex_lock(&pon->control_lock);
	if (rtl_pon_mode_is_epon(pon->mode))
		ret = -EOPNOTSUPP;
	else
		ret = pon->mode == RTL_PON_GPON ? rtl_pon_gpon_activation_locked(pon, enable) :
			rtl_pon_xgpon_activation_locked(pon, enable);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(activation);

static unsigned int rtl_fec_read(void *context, unsigned int reg)
{
	struct rtl9617c_pon *pon = context;

	return readl(pon->mac + reg);
}

static void rtl_fec_write(void *context, unsigned int reg, unsigned int value)
{
	struct rtl9617c_pon *pon = context;

	writel(value, pon->mac + reg);
}

static ssize_t fec_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;

	mutex_lock(&pon->lock);
	if (!rtl_pon_mode_is_epon(pon->mode))
		size = -EOPNOTSUPP;
	else
		size = sysfs_emit(buf, "supported=1 upstream=%u encoder=%08x btc=%08x report=%08x\n",
			pon->mode == RTL_PON_EPON_BI10G ? !(readl(pon->mac + 0x24) & BIT(0)) :
			!!(readl(pon->mac + 0x810) & BIT(1)), readl(pon->mac + 0x810),
			readl(pon->mac + 0x8050), readl(pon->mac + 0x8054));
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t fec_store(struct device *dev, struct device_attribute *attr, const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	const struct rtl_dq_io io = {pon, rtl_fec_read, rtl_fec_write, NULL};
	bool enable;
	int ret = kstrtobool(buf, &enable);

	if (ret)
		return ret;
	mutex_lock(&pon->control_lock);
	mutex_lock(&pon->lock);
	if (!rtl_pon_mode_is_epon(pon->mode) || !pon->mac_prepared)
		ret = -EOPNOTSUPP;
	else {
		rtl_pon_fec_set(&io, pon->mode, enable);
		if (!enable && pon->mode != RTL_PON_EPON_BI10G)
			msleep(5);
	}
	mutex_unlock(&pon->lock);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(fec);

static ssize_t onu_mac_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	return sysfs_emit(buf, "%pM\n", pon->onu_mac);
}

static ssize_t onu_mac_store(struct device *dev, struct device_attribute *attr,
			    const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	u8 mac[ETH_ALEN];
	if (!mac_pton(buf, mac) || !is_valid_ether_addr(mac))
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	rtnl_lock();
	mutex_lock(&pon->lock);
	if (pon->mpcp_enabled) {
		mutex_unlock(&pon->lock);
		rtnl_unlock();
		mutex_unlock(&pon->control_lock);
		return -EBUSY;
	}
	ether_addr_copy(pon->onu_mac, mac);
	mutex_unlock(&pon->lock);
	rtl_pon_oam_address(pon);
	rtnl_unlock();
	mutex_unlock(&pon->control_lock);
	return count;
}
static DEVICE_ATTR_RW(onu_mac);

static ssize_t data_mac_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%pM\n", pon->data_mac);
}

static ssize_t data_mac_store(struct device *dev, struct device_attribute *attr,
			     const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	u8 mac[ETH_ALEN];

	if (!mac_pton(buf, mac) || !is_valid_ether_addr(mac))
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	rtnl_lock();
	ether_addr_copy(pon->data_mac, mac);
	rtl_pon_data_address(pon);
	rtnl_unlock();
	mutex_unlock(&pon->control_lock);
	return count;
}
static DEVICE_ATTR_RW(data_mac);

static ssize_t llid_count_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	if (!rtl_pon_mode_is_epon(READ_ONCE(pon->mode)))
		return -EOPNOTSUPP;
	return sysfs_emit(buf, "%u\n", pon->llid_count);
}

static ssize_t llid_count_store(struct device *dev, struct device_attribute *attr,
			       const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	unsigned int value;
	int ret = kstrtouint(buf, 0, &value);
	if (ret)
		return ret;
	if (!value || value > 32)
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	mutex_lock(&pon->lock);
	if (!rtl_pon_mode_is_epon(pon->mode)) {
		mutex_unlock(&pon->lock);
		mutex_unlock(&pon->control_lock);
		return -EOPNOTSUPP;
	}
	if (pon->mpcp_enabled) {
		mutex_unlock(&pon->lock);
		mutex_unlock(&pon->control_lock);
		return -EBUSY;
	}
	mutex_unlock(&pon->lock);
	ret = rtl_pon_oam_resize(pon, value);
	mutex_lock(&pon->lock);
	if (!ret)
		pon->llid_count = value;
	mutex_unlock(&pon->lock);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(llid_count);

static ssize_t mpcp_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_mode_is_epon(pon->mode) ? rtl_pon_mpcp_state(pon, buf) : -EOPNOTSUPP;
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t mpcp_store(struct device *dev, struct device_attribute *attr,
			 const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool enabled;
	int ret = kstrtobool(buf, &enabled);
	if (ret)
		return ret;
	if (enabled)
		ret = rtl_pon_mpcp_configure(pon);
	else
		ret = rtl_pon_mpcp_stop(pon);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(mpcp);

static ssize_t llid_table_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_mode_is_epon(pon->mode) ? rtl_pon_llid_table(pon, buf) : -EOPNOTSUPP;
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t llid_table_store(struct device *dev, struct device_attribute *attr,
			       const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	char operation[7];
	unsigned int index, mac, llid, multicast;
	bool add;
	int ret;
	if (sscanf(buf, "%6s %u %u %x %u", operation, &index, &mac, &llid, &multicast) != 5 ||
	    index > 63 || mac > 31 || llid > 0xffff || multicast > 1)
		return -EINVAL;
	if (!strcmp(operation, "add"))
		add = true;
	else if (!strcmp(operation, "delete"))
		add = false;
	else
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	mutex_lock(&pon->lock);
	ret = rtl_pon_mode_is_epon(pon->mode) ?
		rtl_pon_llid_update(pon, add, index, mac, llid, multicast) : -EOPNOTSUPP;
	if (!ret)
		ret = rtl_pon_pdc_refresh(pon);
	mutex_unlock(&pon->lock);
	mutex_unlock(&pon->control_lock);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(llid_table);

static ssize_t pdc_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_pdc_state(pon, buf);
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t pdc_store(struct device *dev, struct device_attribute *attr,
			const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool enabled;
	int ret = kstrtobool(buf, &enabled);
	if (ret)
		return ret;
	if (!enabled)
		return -EINVAL;
	ret = rtl_pon_pdc_configure(pon);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(pdc);

static ssize_t puc_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t size;
	mutex_lock(&pon->lock);
	size = rtl_pon_puc_state(pon, buf);
	mutex_unlock(&pon->lock);
	return size;
}

static ssize_t puc_store(struct device *dev, struct device_attribute *attr,
			const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool enabled;
	int ret = kstrtobool(buf, &enabled);
	if (ret)
		return ret;
	if (!enabled)
		return -EINVAL;
	ret = rtl_pon_puc_configure(pon);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(puc);

static ssize_t traffic_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	struct net_device *oam = pon->oam_endpoint.netdev;
	unsigned long received = 0, transmitted = 0, receive_drops = 0, transmit_drops = 0;
	unsigned int i;

	if (!rtl_pon_mode_is_epon(READ_ONCE(pon->mode)))
		return -EOPNOTSUPP;
	rcu_read_lock();
	for (i = 0; i < 32; i++) {
		struct net_device *port = rcu_dereference(pon->oam_devices[i]);

		if (port) {
			received += port->stats.rx_packets;
			transmitted += port->stats.tx_packets;
			receive_drops += port->stats.rx_dropped;
			transmit_drops += port->stats.tx_dropped;
		}
	}
	rcu_read_unlock();

	return sysfs_emit(buf, "enabled=%u oam_device=%s carrier=%u last_llid=%u last_source=%u rx=%lu tx=%lu rx_dropped=%lu tx_dropped=%lu\n",
		pon->traffic_enabled, oam->name, netif_carrier_ok(oam),
		READ_ONCE(pon->last_oam_llid), READ_ONCE(pon->last_oam_source),
		received, transmitted, receive_drops, transmit_drops);
}

static ssize_t traffic_store(struct device *dev, struct device_attribute *attr,
			    const char *buf, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	bool enable;
	int ret = kstrtobool(buf, &enable);

	if (ret)
		return ret;
	ret = rtl_pon_epon_traffic(pon, enable);
	return ret ? ret : count;
}
static DEVICE_ATTR_RW(traffic);

static ssize_t fe_show(struct device *device,struct device_attribute *attribute,char *buffer)
{
 struct rtl9617c_pon *pon=dev_get_drvdata(device);
 return rtl9617c_ni_fe_state(pon->ni_dev,buffer);
}
static ssize_t fe_store(struct device *device,struct device_attribute *attribute,
 const char *buffer,size_t count)
{
 struct rtl9617c_pon *pon=dev_get_drvdata(device);
 bool enable,lan_only=sysfs_streq(buffer,"lan-1") || sysfs_streq(buffer,"lan-0");
 int ret=kstrtobool(lan_only?buffer+4:buffer,&enable);

 if(ret)return ret;
 mutex_lock(&pon->control_lock);
 /* Ethernet WAN uses the same NI engine, without owning any optical maps. */
 if(lan_only && (enable || !pon->fe_enabled))
  ret=enable?rtl9617c_ni_fe_enable(pon->ni_dev):rtl9617c_ni_fe_disable(pon->ni_dev);
 else
  ret=rtl_pon_fe_configure_locked(pon,enable);
 mutex_unlock(&pon->control_lock);
 return ret?ret:count;
}
static DEVICE_ATTR_RW(fe);

static ssize_t ploam_read(struct file *file, struct kobject *kobj,
			 const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return 0;
	return rtl_pon_ploam_receive(dev_get_drvdata(kobj_to_dev(kobj)), buf, count);
}

static ssize_t ploam_write(struct file *file, struct kobject *kobj,
			  const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_ploam_transmit(dev_get_drvdata(kobj_to_dev(kobj)), buf, count, false);
}
static BIN_ATTR_ADMIN_RW(ploam, 0);

static ssize_t ploam_default_write(struct file *file, struct kobject *kobj,
				   const struct bin_attribute *attr, char *buf,
				   loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_ploam_transmit(dev_get_drvdata(kobj_to_dev(kobj)), buf, count, true);
}
static BIN_ATTR(ploam_default, 0200, NULL, ploam_default_write, 0);

static ssize_t gpon_identity_write(struct file *file, struct kobject *kobj,
				   const struct bin_attribute *attr, char *buf,
				   loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_gpon_identity(dev_get_drvdata(kobj_to_dev(kobj)), buf, count);
}
static BIN_ATTR(gpon_identity, 0200, NULL, gpon_identity_write, 0);

static ssize_t xgpon_identity_write(struct file *file, struct kobject *kobj,
				    const struct bin_attribute *attr, char *buf,
				    loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_xgpon_identity(dev_get_drvdata(kobj_to_dev(kobj)), buf, count);
}
static BIN_ATTR(xgpon_identity, 0200, NULL, xgpon_identity_write, 0);

static ssize_t itu_paths_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	return rtl_pon_itu_paths_upload(dev_get_drvdata(kobj_to_dev(kobj)), buf, offset, count);
}
static BIN_ATTR(itu_paths, 0200, NULL, itu_paths_write, 0);

static ssize_t omci_broadcast_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset) return -EINVAL;
	return rtl_pon_omci_broadcast_key(dev_get_drvdata(kobj_to_dev(kobj)), buf, count);
}
static BIN_ATTR(omci_broadcast, 0200, NULL, omci_broadcast_write, 0);

static ssize_t epon_key_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_epon_key(dev_get_drvdata(kobj_to_dev(kobj)), buf, count) ?: count;
}
static BIN_ATTR(epon_key, 0200, NULL, epon_key_write, 0);

static ssize_t epon_tx_control_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_epon_tx_control(dev_get_drvdata(kobj_to_dev(kobj)), buf, count) ?: count;
}
static BIN_ATTR(epon_tx_control, 0200, NULL, epon_tx_control_write, 0);

static ssize_t epon_holdover_read(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(kobj_to_dev(kobj));
	unsigned int channel = offset / 4;
	int ret = 4;

	if (offset % 4 || channel >= 32 || count < 4)
		return -EINVAL;
	mutex_lock(&pon->lock);
	if (!rtl_pon_mode_is_epon(pon->mode))
		ret = -EOPNOTSUPP;
	else if (channel >= pon->llid_count)
		ret = -EINVAL;
	else {
		put_unaligned_be16(!!(pon->epon_holdover_enabled & BIT(channel)), buf);
		put_unaligned_be16(pon->epon_holdover_ms[channel], buf + 2);
	}
	mutex_unlock(&pon->lock);
	return ret;
}

static ssize_t epon_holdover_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_epon_holdover_set(dev_get_drvdata(kobj_to_dev(kobj)), buf, count) ?: count;
}
static BIN_ATTR(epon_holdover, 0600, epon_holdover_read, epon_holdover_write, 128);

static ssize_t epon_sla_read(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(kobj_to_dev(kobj));
	unsigned int channel = offset / 89;
	int ret = 89;

	if (offset % 89 || channel >= 8 || count < 89)
		return -EINVAL;
	mutex_lock(&pon->lock);
	if (!rtl_pon_mode_is_epon(pon->mode))
		ret = -EOPNOTSUPP;
	else if (channel >= pon->llid_count)
		ret = -EINVAL;
	else if (!pon->puc_configured || !pon->epon_sla_length[channel])
		ret = -EAGAIN;
	else {
		memset(buf, 0, 89);
		buf[0] = pon->epon_sla_length[channel];
		memcpy(buf + 1, pon->epon_sla[channel], buf[0]);
	}
	mutex_unlock(&pon->lock);
	return ret;
}

static ssize_t epon_sla_write(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	if (offset)
		return -EINVAL;
	return rtl_pon_epon_sla_set(dev_get_drvdata(kobj_to_dev(kobj)), buf, count) ?: count;
}
static BIN_ATTR(epon_sla, 0600, epon_sla_read, epon_sla_write, 8 * 89);

#define RTL_PON_PM_RECORD_BYTES (8 + 37 * 8)
static ssize_t pm_counters_read(struct file *file, struct kobject *kobj,
	const struct bin_attribute *attr, char *buf, loff_t offset, size_t count)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(kobj_to_dev(kobj));
	unsigned long long counters[37];
	unsigned int port = offset / RTL_PON_PM_RECORD_BYTES;
	int ret;

	if (port >= 5 || offset % RTL_PON_PM_RECORD_BYTES || count < RTL_PON_PM_RECORD_BYTES)
		return -EINVAL;
	mutex_lock(&pon->control_lock);
	mutex_lock(&pon->lock);
	/* CTC UNI1 is the leftmost jack: NI4 on 2.5G boards, NI3 on 4GE. */
	ret = port ? rtl9617c_ni_pm_read(pon->ni_dev,
		port == 1 && of_machine_is_compatible("tianyi,tyfza1-2p5g") ? 4 : 4 - port,
		counters) : rtl_pon_epon_pm(pon, counters);
	if (!ret) {
		put_unaligned_be64(port ? 0 : pon->epon_mib_generation, buf);
		for (unsigned int i = 0; i < 37; i++)
			put_unaligned_be64(counters[i], buf + 8 + i * 8);
	}
	mutex_unlock(&pon->lock);
	mutex_unlock(&pon->control_lock);
	return ret ?: RTL_PON_PM_RECORD_BYTES;
}
static BIN_ATTR(pm_counters, 0400, pm_counters_read, NULL, 5 * RTL_PON_PM_RECORD_BYTES);

static ssize_t data_path_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	ssize_t length;

	mutex_lock(&pon->lock);
	length = rtl_pon_itu_paths_state(pon, buf);
	mutex_unlock(&pon->lock);
	return length;
}
static DEVICE_ATTR_RO(data_path);

static ssize_t active_serial_number_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rtl9617c_pon *pon = dev_get_drvdata(dev);
	const u8 *serial;
	ssize_t length;

	mutex_lock(&pon->lock);
	if (rtl_pon_mode_is_epon(pon->mode)) {
		mutex_unlock(&pon->lock);
		return -EOPNOTSUPP;
	}
	serial = pon->mode == RTL_PON_GPON ? pon->gpon_serial : pon->xgpon_serial;
	length = sysfs_emit(buf, "%*phN\n", 8, serial);
	mutex_unlock(&pon->lock);
	return length;
}
static DEVICE_ATTR_RO(active_serial_number);

static ssize_t omci_msk_store(struct device *dev, struct device_attribute *attr,
	const char *buf, size_t count)
{
	return rtl_pon_omci_master_key(dev_get_drvdata(dev), buf, count);
}
static DEVICE_ATTR_WO(omci_msk);

static const struct bin_attribute *const rtl9617c_pon_bin_attrs[] = {
	&bin_attr_ploam,
	&bin_attr_ploam_default,
	&bin_attr_gpon_identity,
	&bin_attr_xgpon_identity,
	&bin_attr_itu_paths,
	&bin_attr_omci_broadcast,
	&bin_attr_epon_key,
	&bin_attr_epon_tx_control,
	&bin_attr_epon_holdover,
	&bin_attr_epon_sla,
	&bin_attr_pm_counters,
	NULL,
};

static struct attribute *rtl9617c_pon_attrs[] = {
 &dev_attr_fe.attr,
	&dev_attr_data_path.attr,
	&dev_attr_active_serial_number.attr,
	&dev_attr_omci_msk.attr,
	&dev_attr_state.attr,
	&dev_attr_led_state.attr,
	&dev_attr_bosa.attr,
	&dev_attr_transceiver.attr,
	&dev_attr_serdes.attr,
	&dev_attr_serdes_registers.attr,
	&dev_attr_optical.attr,
	&dev_attr_mac.attr,
	&dev_attr_activation.attr,
	&dev_attr_fec.attr,
	&dev_attr_onu_mac.attr,
	&dev_attr_data_mac.attr,
	&dev_attr_llid_count.attr,
	&dev_attr_mpcp.attr,
	&dev_attr_llid_table.attr,
	&dev_attr_pdc.attr,
	&dev_attr_puc.attr,
	&dev_attr_traffic.attr,
	NULL,
};
static const struct attribute_group rtl9617c_pon_group = {
	.attrs = rtl9617c_pon_attrs,
	.bin_attrs = rtl9617c_pon_bin_attrs,
};
__ATTRIBUTE_GROUPS(rtl9617c_pon);

static int rtl9617c_pon_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct rtl9617c_pon *pon;
	int ret;

	pon = devm_kzalloc(dev, sizeof(*pon), GFP_KERNEL);
	if (!pon)
		return -ENOMEM;
	pon->dev = dev;
	pon->tx_disable = devm_gpiod_get(dev, "tx-disable", GPIOD_OUT_HIGH);
	if (IS_ERR(pon->tx_disable))
		return dev_err_probe(dev, PTR_ERR(pon->tx_disable), "PON TX-disable GPIO\n");
	{
		struct device_node *node = of_parse_phandle(dev->of_node, "realtek,optical-front-end", 0);
		struct i2c_client *client = of_find_i2c_device_by_node(node);

		of_node_put(node);
		if (!client)
			return -EPROBE_DEFER;
		if (!i2c_get_clientdata(client)) {
			put_device(&client->dev);
			return -EPROBE_DEFER;
		}
		pon->bosa_dev = &client->dev;
		if (!device_link_add(dev, pon->bosa_dev, DL_FLAG_AUTOREMOVE_CONSUMER)) {
			put_device(&client->dev);
			return -ENOMEM;
		}
		put_device(&client->dev);
	}
	{
		struct device_node *node = of_parse_phandle(dev->of_node, "realtek,network-engine", 0);
		struct platform_device *engine = of_find_device_by_node(node);
		of_node_put(node);
		if (!engine)
			return -EPROBE_DEFER;
		if (!platform_get_drvdata(engine)) {
			put_device(&engine->dev);
			return -EPROBE_DEFER;
		}
		pon->ni_dev = &engine->dev;
		if (!device_link_add(dev, pon->ni_dev, DL_FLAG_AUTOREMOVE_CONSUMER)) {
			put_device(&engine->dev);
			return -ENOMEM;
		}
		put_device(&engine->dev);
	}
	pon->mode = RTL_PON_EPON_D10G;
	mutex_init(&pon->lock);
	mutex_init(&pon->control_lock);
	rtl_pon_serdes_init_work(pon);
	pon->control = devm_platform_ioremap_resource(pdev, 1);
	if (IS_ERR(pon->control))
		return PTR_ERR(pon->control);
	pon->mac = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(pon->mac))
		return PTR_ERR(pon->mac);
	pon->epon_control = devm_platform_ioremap_resource(pdev, 2);
	if (IS_ERR(pon->epon_control))
		return PTR_ERR(pon->epon_control);
	pon->gpon_control = devm_platform_ioremap_resource(pdev, 7);
	if (IS_ERR(pon->gpon_control))
		return PTR_ERR(pon->gpon_control);
	pon->serdes_init = devm_platform_ioremap_resource(pdev, 3);
	if (IS_ERR(pon->serdes_init))
		return PTR_ERR(pon->serdes_init);
	of_property_read_u32(dev->of_node, "realtek,burst-polarity", &pon->burst_polarity);
	if (pon->burst_polarity > 1)
		return -EINVAL;
	pon->optical_control = devm_platform_ioremap_resource(pdev, 4);
	if (IS_ERR(pon->optical_control))
		return PTR_ERR(pon->optical_control);
	pon->optical_status = devm_platform_ioremap_resource(pdev, 5);
	if (IS_ERR(pon->optical_status))
		return PTR_ERR(pon->optical_status);
	{
		struct resource optical = *platform_get_resource(pdev, IORESOURCE_MEM, 4);

		optical.start += 8;
		optical.end = optical.start + 7;
		optical.name = "optical-irq";
		pon->optical_irq = devm_ioremap_resource(dev, &optical);
		if (IS_ERR(pon->optical_irq))
			return PTR_ERR(pon->optical_irq);
	}
	of_property_read_u32(dev->of_node, "realtek,los-invert", &pon->los_invert);
	if (pon->los_invert > 1)
		return -EINVAL;
	pon->top_irq = devm_platform_ioremap_resource(pdev, 6);
	if (IS_ERR(pon->top_irq))
		return PTR_ERR(pon->top_irq);
	{
		int irq = platform_get_irq(pdev, 0);
		int ret;
		if (irq < 0)
			return irq;
		ret = rtl_pon_mpcp_init(pon, irq);
		if (ret)
			return ret;
	}
	platform_set_drvdata(pdev, pon);
	dev_info(dev, "native PON MAC binding: global control=%08x\n", readl(pon->control));
	ret = rtl_pon_oam_init(pon);
	if (ret)
		return ret;
	ret = rtl_pon_omci_init(pon);
	if (ret) {
		rtl_pon_oam_remove(pon);
		return ret;
	}
	ret = rtl_pon_dying_gasp_init(pon, pdev);
	if (ret) {
		rtl_pon_omci_remove(pon);
		rtl_pon_oam_remove(pon);
	}
	return ret;
}

static void rtl9617c_pon_shutdown(struct platform_device *pdev)
{
	struct rtl9617c_pon *pon = platform_get_drvdata(pdev);
	int ret;

	mutex_lock(&pon->control_lock);
	ret = rtl_pon_stop_locked(pon);
	if (ret)
		dev_err(pon->dev, "PON forwarding cleanup failed during shutdown: %d\n", ret);
	writel(0, pon->top_irq + 4);
	writel(0, pon->optical_irq + 4);
	synchronize_irq(pon->mpcp_irq);
	mutex_unlock(&pon->control_lock);
	rtl_pon_serdes_stop_work(pon);
}

static void rtl9617c_pon_remove(struct platform_device *pdev)
{
	struct rtl9617c_pon *pon = platform_get_drvdata(pdev);

	rtl9617c_pon_shutdown(pdev);
	rtl_pon_oam_remove(pon);
	rtl_pon_omci_remove(pon);
}

static const struct of_device_id rtl9617c_pon_of_match[] = {
	{ .compatible = "realtek,rtl9617c-pon" },
	{ }
};
MODULE_DEVICE_TABLE(of, rtl9617c_pon_of_match);

static struct platform_driver rtl9617c_pon_driver = {
	.probe = rtl9617c_pon_probe,
	.remove = rtl9617c_pon_remove,
	.shutdown = rtl9617c_pon_shutdown,
	.driver = {
		.name = "rtl9617c-pon",
		.of_match_table = rtl9617c_pon_of_match,
		.dev_groups = rtl9617c_pon_groups,
	},
};
module_platform_driver(rtl9617c_pon_driver);
MODULE_DESCRIPTION("Native RTL9617C PON MAC platform binding");
MODULE_LICENSE("GPL");
