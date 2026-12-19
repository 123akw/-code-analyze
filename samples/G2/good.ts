// 给订单在外部财务系统里开发票。

export async function createInvoice(order: Order, billing: Billing, store: Store): Promise<string> {
  const headers = { "Idempotency-Key": `invoice-${order.id}` };
  let lastError: unknown;
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const existing = await billing.find("/invoices", { order: order.id }, { timeoutMs: 10_000 });
      const resp = existing ?? (await billing.post("/invoices", { order: order.id, amount: order.amount }, { timeoutMs: 10_000, headers }));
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
interface Invoice { invoiceNo: string }
interface Billing {
  find(path: string, query: object, opts: { timeoutMs: number }): Promise<Invoice | undefined>;
  post(path: string, body: object, opts: { timeoutMs: number; headers: Record<string, string> }): Promise<Invoice>;
}
interface Store { save(order: Order): Promise<void> }
