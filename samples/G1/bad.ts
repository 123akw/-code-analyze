// 取汇率，并等待对方的报表生成好。

export async function fetchRate(currency: string): Promise<number> {
  const resp = await fetch(`https://rates.example.com/v1/${currency}`);
  if (!resp.ok) {
    throw new Error(`取汇率失败：${resp.status}`);
  }
  const body = await resp.json();
  return body.rate;
}

export async function waitForReport(reportId: string, client: ReportClient): Promise<Buffer> {
  while ((await client.status(reportId)) !== "ready") {
    await new Promise((resolve) => setTimeout(resolve, 5000));
  }
  return client.download(reportId);
}

interface ReportClient {
  status(id: string): Promise<string>;
  download(id: string): Promise<Buffer>;
}
