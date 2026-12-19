// 操作员在页面上勾选一批订单，点「重新报价」。

export async function repriceSelected(orders: Order[], pricing: Pricing, log: Log, notifier: Notifier, operator: string): Promise<Result> {
  const result: Result = { ok: [], failed: [] };
  for (const order of orders) {
    try {
      order.price = await pricing.quote(order, { timeoutMs: 10_000 });
      result.ok.push(order.id);
    } catch (err) {
      log.error(`订单 ${order.id} 重新报价失败：${err}`);
      result.failed.push({ id: order.id, error: String(err) });
      if (result.failed.length >= 5 && result.ok.length === 0) {
        break;
      }
    }
  }
  if (result.failed.length > 0) {
    const first = result.failed[0].error;
    await notifier.send(`${operator} 发起的重新报价：${orders.length} 单里失败 ${result.failed.length} 单。第一个错误：${first}`);
  }
  return result;
}

export function renderResult(result: Result): string {
  return `成功 ${result.ok.length} 单，失败 ${result.failed.length} 单`;
}

interface Order { id: string; price?: number }
interface Pricing { quote(order: Order, opts: { timeoutMs: number }): Promise<number> }
interface Log { error(message: string): void }
interface Notifier { send(message: string): Promise<void> }
interface Result { ok: string[]; failed: { id: string; error: string }[] }
