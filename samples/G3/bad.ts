// 把一批订单推给仓库系统。

export async function pushOrders(orders: Order[], warehouse: Warehouse, log: Log, notifier: Notifier): Promise<string[]> {
  const failed: string[] = [];
  for (const order of orders) {
    try {
      await warehouse.push(order, { timeoutMs: 10_000 });
    } catch (err) {
      log.warn(`订单 ${order.id} 推送失败：${err}`);
      failed.push(order.id);
    }
  }
  if (failed.length > 0) {
    await notifier.send(`推送仓库：${orders.length} 单里有 ${failed.length} 单失败`);
  }
  return failed;
}

interface Order { id: string }
interface Warehouse { push(order: Order, opts: { timeoutMs: number }): Promise<void> }
interface Log { warn(message: string): void }
interface Notifier { send(message: string): Promise<void> }
