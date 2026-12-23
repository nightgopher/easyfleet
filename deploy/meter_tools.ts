// Only the trusted parent can resolve resources. No model-provided paths or IDs.
import { readSync, writeSync } from "node:fs";

export default function (pi) {
  const fd = Number(process.env.METER_FD);
  const tools = {
    meter_code: "核对本机 Meter 看板和数据管道的主线版本、Router 用量同步和回溯天数等实现，不提供源码。",
    meter_progress: "查询开发进度、已合入主线的改动及核对日期与范围。不能查线上状态。",
    meter_rules: "查 Meter 怎么取数和计算，包括 Router 用量接口、同步方式、看板数据来源、积分、额度及对账。",
    meter_feedback: "查询近一天收件箱中明确提到 Meter 的有限反馈，只是线索。"
  };
  pi.on("session_start", (_event, ctx) => {
    const active = pi.getActiveTools();
    if (!active.length || active.some(name => !Object.hasOwn(tools, name))) ctx.shutdown();
  });
  for (const [name, description] of Object.entries(tools)) {
    pi.registerTool({
      name, label: name, description,
      parameters: { type: "object", properties: {}, additionalProperties: false },
      async execute() {
        // Exchanges are synchronous even if the model batches several tool calls.
        writeSync(fd, name + "\n");
        const data = Buffer.alloc(16384);
        let n = 0;
        while (n < data.length) {
          const count = readSync(fd, data, n, data.length - n, null);
          if (!count) break;
          n += count;
          if (data[n - 1] === 10) {
            return { content: [{ type: "text", text: data.toString("utf8", 0, n - 1) }], details: {} };
          }
        }
        throw new Error("Meter source unavailable");
      }
    });
  }
}
