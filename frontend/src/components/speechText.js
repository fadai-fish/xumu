import MarkdownIt from "markdown-it";

const md = new MarkdownIt({ html: false, linkify: false });
function inlineText(tokens = []) {
  return tokens.map(token => {
    if (["text", "code_inline"].includes(token.type)) return token.content;
    if (["softbreak", "hardbreak"].includes(token.type)) return "\n";
    return "";
  }).join("");
}
// Parse formatting instead of stripping punctuation that belongs to PG-001, dates or units.
export function plainSpeech(markdown = "") {
  return md.parse(markdown, {}).map(token => {
    if (token.type === "inline") return inlineText(token.children);
    if (["paragraph_close", "heading_close", "tr_close", "blockquote_close"].includes(token.type)) return "\n";
    if (["th_close", "td_close"].includes(token.type)) return "，";
    return ""; // Do not read code blocks, images, HTML or formatting tokens.
  }).join("")
    .replace(/\[\d+(?:\s*[,，、]\s*\d+)*\]/g, "")
    .replace(/https?:\/\/[^\s<>\u3000-\u9fff，。；！？）]+/gi, "")
    .replace(/(?<![A-Za-z0-9_-])NH[3₃](?![A-Za-z0-9_-])/g, "氨气")
    .replace(/(?<![A-Za-z0-9_-])CO[2₂](?![A-Za-z0-9_-])/g, "二氧化碳")
    .replace(/(\d)\s*(kg|g|℃)(?=$|[\s/，。；、：;,%）)头天日\u4e00-\u9fff])/g,
      (_, number, unit) => number + ({ kg: "千克", g: "克", "℃": "摄氏度" }[unit]))
    .replace(/[ \t]+/g, " ").replace(/\n\s*\n/g, "\n").trim();
}

export function taskSpeech(task) {
  if (!task) return { text: "", note: "" };
  const prefix = task.limited_conclusion ? "本次分析仅取得有限结论。\n" : "";
  if (task.status === "waiting_input")
    return { text: prefix + plainSpeech(task.pending_question?.question || ""), note: "播报实际补充问题" };
  if (task.status === "failed")
    return { text: prefix + "本次分析未能完成，请查看页面提示。", note: "播报任务状态提示" };
  if (task.status !== "completed") return { text: "", note: "任务尚未完成，暂无可播报结论" };
  const text = plainSpeech(task.report || "");
  if (!text) return { text: "", note: "暂无报告可播报" };
  // Read all sections: keyword checks cannot reliably identify every risk or limitation.
  return { text: prefix + text, note: "播报清理格式后的完整报告，保留全部限制" };
}

// Long reports/questions are read completely via bounded requests, at sentence boundaries.
export function speechSegments(text, max = 1000) {
  const sentences = text.match(/[^。！？\n]+[。！？\n]*|[。！？\n]+/g) || [];
  const chunks = [];
  let current = "";
  for (const sentence of sentences) {
    if (sentence.length > max) throw new Error("报告中单段文字超过语音长度限制，请查看文字报告；未截断内容。");
    if (current.length + sentence.length > max) { chunks.push(current.trim()); current = ""; }
    current += sentence;
  }
  if (current.trim()) chunks.push(current.trim());
  return chunks;
}
