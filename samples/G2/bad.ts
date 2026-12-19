// 给订单在外部财务系统里开发票。

export async function createInvoice(order: Order, billing: Billing, store: Store): Promise<string> {
  let lastError: unknown;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const resp = await billing.post("/invoices", { order: order.id, amount: order.amount }, { timeoutMs: 10_000 });
      order.invoiceNo = resp.invoiceNo;
      await store.save(order);
      return resp.invoiceNo;
    } catch (err) {
      if (!(err instanceof TimeoutError)) {
        throw err;
      }
      lastError = err;
    }
  }
  throw new Error(`订单 ${order.id} 开票失败：${lastError}`);
}

class TimeoutError extends Error {}
interface Order { id: string; amount: number; invoiceNo?: string }
interface Billing { post(path: string, body: object, opts: { timeoutMs: number }): Promise<{ invoiceNo: string }> }
interface Store { save(order: Order): Promise<void> }
