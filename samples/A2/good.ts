// 报价失败时决定要不要发告警。

// 单张订单暂时没有报价：量大、不用人管，可以静音。
const MUTED_KINDS = new Set(["no_quote"]);
const NEVER_MUTE = new Set(["quote_service_down", "other"]);

export class NoQuoteAvailable extends Error {}
export class LoginExpired extends Error {}
export class ConnectionFailed extends Error {}

export function classify(error: Error): string {
  if (error instanceof NoQuoteAvailable) {
    return "no_quote";
  }
  if (error instanceof ConnectionFailed || error instanceof LoginExpired) {
    return "quote_service_down";
  }
  return "other";
}

export async function dispatchAlert(orderId: string, error: Error, notifier: Notifier): Promise<void> {
  const kind = classify(error);
  if (MUTED_KINDS.has(kind) && !NEVER_MUTE.has(kind)) {
    return;
  }
  await notifier.send(`[${kind}] 订单 ${orderId}：${error.message}`);
}

interface Notifier { send(message: string): Promise<void> }
