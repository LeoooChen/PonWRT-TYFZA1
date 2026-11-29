/* SPDX-License-Identifier: GPL-2.0-only */
#include <linux/irqdomain.h>
#include <linux/of_address.h>

static void __iomem *pe_event_soft;
static unsigned int pe_event_irq;
static unsigned int pe_fault_irq;
static struct rtl_ax_tx *pe_event_radios[2];

static irqreturn_t pe_fault_interrupt(int irq, void *context)
{
 unsigned int slot;
 writel(0, pe_event_soft + 4);
 readl(pe_event_soft + 4);
 pe_probe_report_faults();
 for (slot = 0; slot < 2; slot++) {
  struct rtl_ax_tx *tx = READ_ONCE(pe_event_radios[slot]);
  if (tx) wake_up_all(&tx->key_flush_wait);
 }
 return IRQ_HANDLED;
}

static irqreturn_t pe_event_interrupt(int irq, void *context)
{
 unsigned int slot;
 /* Clear the source before reading generations; PER_STATUS ACK alone
  * does not deassert SOFT0/1 on this board. */
 writel(0, pe_event_soft);
 readl(pe_event_soft);
 pe_event_interrupts++;
 for (slot = 0; slot < 2; slot++) {
  struct rtl_ax_tx *tx = READ_ONCE(pe_event_radios[slot]);
  u32 generation, acknowledged;
  bool rx_event, tx_event;
  if (!tx) continue;
  generation = get_unaligned_le32(tx->pe.memory + PE_PROBE_MAILBOX + 276);
  acknowledged = get_unaligned_le32(tx->pe.memory + PE_PROBE_MAILBOX + 264);
  tx_event = generation != acknowledged;
  if (tx_event)
   put_unaligned_le32(generation, tx->pe.memory + PE_PROBE_MAILBOX + 264);
  rx_event = rtl_ax_rx_pe_event_ack(tx->rx);
  /* PE1 carries both cores and both radios. Generation ACKs retain
   * events arriving during dispatch, including RPQ and firmware C2H. */
  if (rx_event || tx_event) {
   wake_up_all(&tx->key_flush_wait);
   rtl_ax_rx_pe_wake(tx->rx);
  }
  if (tx_event) schedule_work(&tx->ni.ps_work);
 }
 return IRQ_HANDLED;
}

static void pe_event_release(struct rtl_ax_tx *tx)
{
 unsigned int slot;
 if (!pe_event_soft || pe_event_radios[tx->pe.slot] != tx) return;
 put_unaligned_le32(0, tx->pe.memory + PE_PROBE_MAILBOX + 256);
 dma_wmb();
 WRITE_ONCE(pe_event_radios[tx->pe.slot], NULL);
 synchronize_irq(pe_event_irq);
 synchronize_irq(pe_fault_irq);
 for (slot = 0; slot < 2; slot++) if (pe_event_radios[slot]) return;
 pe_probe_fault_notify(0);
 disable_irq(pe_fault_irq);
 writel(0, pe_event_soft + 4);
 free_irq(pe_fault_irq, pe_event_radios);
 writel(0, pe_event_soft);
 free_irq(pe_event_irq, pe_event_radios);
 iounmap(pe_event_soft); pe_event_soft = NULL;
}

static int pe_event_prepare(struct rtl_ax_tx *tx)
{
 struct device_node *node;
 struct irq_domain *domain;
 int ret;
 if (!pe_event_soft) {
  node = of_find_node_by_path("/soc/interrupt-controller@f4329004");
  if (!node) return -ENODEV;
  domain = irq_find_host(node); of_node_put(node);
  if (!domain) return -ENODEV;
  pe_event_irq = irq_create_mapping(domain, 1);
  if (!pe_event_irq) return -ENODEV;
  pe_fault_irq = irq_create_mapping(domain, 0);
  if (!pe_fault_irq) return -ENODEV;
  pe_event_soft = ioremap(0xf4329014, 8);
  if (!pe_event_soft) return -ENOMEM;
  if (readl(pe_event_soft) || readl(pe_event_soft + 4)) { ret = -EBUSY; goto unmap; }
  ret = request_irq(pe_event_irq, pe_event_interrupt, IRQF_NO_AUTOEN,
   "tyfza1-pe-event", pe_event_radios);
  if (ret) goto unmap;
  ret = request_irq(pe_fault_irq, pe_fault_interrupt, IRQF_NO_AUTOEN,
   "tyfza1-pe-fault", pe_event_radios);
  if (ret) { free_irq(pe_event_irq, pe_event_radios); goto unmap; }
  enable_irq(pe_fault_irq);
  enable_irq(pe_event_irq);
  pe_probe_fault_notify(0xb0029018);
 }
 WRITE_ONCE(pe_event_radios[tx->pe.slot], tx);
 put_unaligned_le32(0, tx->pe.memory + PE_PROBE_MAILBOX + 260);
 put_unaligned_le32(get_unaligned_le32(tx->pe.memory + PE_PROBE_MAILBOX + 268),
  tx->pe.memory + PE_PROBE_MAILBOX + 264);
 put_unaligned_le32(get_unaligned_le32(tx->pe.memory + PE_PROBE_MAILBOX + 268),
  tx->pe.memory + PE_PROBE_MAILBOX + 276);
 /* Both cores are notified through PE1, preserving event scheduling. */
 put_unaligned_le32(0xb0029014, tx->pe.memory + PE_PROBE_MAILBOX + 256);
 dma_wmb();
 return 0;
unmap:
 iounmap(pe_event_soft); pe_event_soft = NULL;
 return ret;
}
