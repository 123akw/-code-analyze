// 报价失败时决定要不要发告警。

const MUTED_KINDS = new Set(["quote_failed"]);

export class NoQuoteAvailable extends Error {}
export class LoginExpired extends Error {}
export class ConnectionFailed extends Error {}

export function classify(error: Error): string {
  if (error instanceof NoQuoteAvailable || error instanceof ConnectionFailed || error instanceof LoginExpired) {
    return "quote_failed";
  }
  return "other";
}

export async function dispatchAlert(orderId: string, error: Error, notifier: Notifier): Promise<void> {
  const kind = classify(error);
  if (MUTED_KINDS.has(kind)) {
    return;
  }
  await notifier.send(`[${kind}] 订单 ${orderId}：${error.message}`);
}

interface Notifier { send(message: string): Promise<void> }
