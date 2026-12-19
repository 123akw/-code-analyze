// 把一批订单推给仓库系统。

const MAX_FAILURES_IN_A_ROW = 5;

export async function pushOrders(orders: Order[], warehouse: Warehouse, log: Log, notifier: Notifier): Promise<string[]> {
  const failed: string[] = [];
  let inARow = 0;
  for (const [index, order] of orders.entries()) {
    try {
      await warehouse.push(order, { timeoutMs: 10_000 });
      inARow = 0;
    } catch (err) {
      log.warn(`订单 ${order.id} 推送失败：${err}`);
      failed.push(order.id);
      inARow += 1;
      if (inARow >= MAX_FAILURES_IN_A_ROW) {
        const left = orders.length - index - 1;
        await notifier.send(`推送仓库：连续 ${inARow} 单失败，已停止，还有 ${left} 单没推。最后的错误：${err}`);
        return failed;
      }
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
