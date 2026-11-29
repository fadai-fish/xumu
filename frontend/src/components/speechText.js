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
    .replace(/[ \t]+/g, " ").replace(/\n\s*\n/g, "\n").trim();
}

export function taskSpeech(task, full = false) {
  if (!task) return { text: "", note: "" };
  const prefix = task.limited_conclusion ? "本次分析仅取得有限结论。\n" : "";
  if (task.status === "waiting_input")
    return { text: prefix + plainSpeech(task.pending_question?.question || ""), note: "播报实际补充问题" };
  if (task.status === "failed")
    return { text: prefix + "本次分析未能完成，请查看页面提示。", note: "播报任务状态提示" };
  if (task.status !== "completed") return { text: "", note: "任务尚未完成，暂无可播报结论" };
  const text = plainSpeech(task.report || "");
  if (!text) return { text: "", note: "暂无报告可播报" };
  // Only recognize the report's existing four named sections. Unknown structures stay intact.
  // Always retain necessary limitations; never truncate sentences to meet a character target.
  const blocks = text.split(/\n(?=(?:关键结论|处理建议|异常与可能原因|必要限制))/);
  if (!full && !task.limited_conclusion && text.length > 250 && blocks.length === 4 &&
      ["关键结论", "处理建议", "异常与可能原因", "必要限制"].every((name, i) => blocks[i].startsWith(name))) {
    const chosen = blocks.filter((block, i) => i !== 2 || /不足|缺失|无法|不能|仅|假设|尚未|风险|不确定/.test(block));
    const summary = chosen.join("\n");
    if (summary.length < text.length && summary.length <= 350)
      return { text: summary, note: "播报关键结论、建议及必要限制；完整报告仍保留" };
  }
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
