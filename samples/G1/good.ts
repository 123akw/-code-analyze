// 取汇率，并等待对方的报表生成好。

export async function fetchRate(currency: string): Promise<number> {
  const resp = await fetch(`https://rates.example.com/v1/${currency}`, { signal: AbortSignal.timeout(10_000) });
  if (!resp.ok) {
    throw new Error(`取汇率失败：${resp.status}`);
  }
  const body = await resp.json();
  return body.rate;
}

export async function waitForReport(reportId: string, client: ReportClient, maxWaitMs = 600_000): Promise<Buffer> {
  const deadline = Date.now() + maxWaitMs;
  while ((await client.status(reportId, { timeoutMs: 10_000 })) !== "ready") {
    if (Date.now() > deadline) {
      throw new Error(`报表 ${reportId} 等了 ${maxWaitMs / 1000} 秒还没好`);
    }
    await new Promise((resolve) => setTimeout(resolve, 5000));
  }
  return client.download(reportId, { timeoutMs: 60_000 });
}

interface ReportClient {
  status(id: string, opts: { timeoutMs: number }): Promise<string>;
  download(id: string, opts: { timeoutMs: number }): Promise<Buffer>;
}
