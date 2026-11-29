// Same-origin requests go through Vite's /api proxy. No model credentials in the browser.
export function queryString(params = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value != null) {
      for (const item of Array.isArray(value) ? value : [value])
        query.append(key, item);
    }
  });
  return query.size ? `?${query}` : "";
}

function errorText(data) {
  if (data.errors)
    return [
      data.message,
      ...data.errors.map(
        (e) => `第 ${e.row} 行${e.field ? ` · ${e.field}` : ""}：${e.message}`,
      ),
    ].join("\n");
  if (Array.isArray(data.detail))
    return data.detail.map((e) => `${e.loc.join(" / ")}：${e.msg}`).join("\n");
  return data.detail || data.message || "请求失败，请稍后重试";
}

export async function api(path, { method = "GET", body, params, signal } = {}) {
  let response;
  try {
    response = await fetch(`/api${path}${queryString(params)}`, {
      method,
      signal,
      headers:
        body && !(body instanceof FormData)
          ? { "Content-Type": "application/json" }
          : {},
      body:
        body instanceof FormData
          ? body
          : body === undefined
            ? undefined
            : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("无法连接后端，请确认 FastAPI 服务已启动。");
  }
  if (response.status === 204) return null;
  const data = await response
    .json()
    .catch(() => ({ message: `服务器响应异常（${response.status}）` }));
  if (!response.ok) throw new Error(errorText(data));
  return data;
}

export async function downloadTemplate(table) {
  const response = await fetch(`/api/${table}/template`);
  if (!response.ok) throw new Error(`模板下载失败（${response.status}）`);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = `${table}.csv`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function safeUrl(value) {
  try {
    const url = new URL(value);
    return ["https:", "http:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

// SSE frames may span arbitrary HTTP chunks. No reconnect or automatic resubmission.
export async function streamDecision(path, body, onEvent, signal) {
  const response = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!response.ok)
    throw new Error(
      errorText(
        await response
          .json()
          .catch(() => ({ message: `请求失败（${response.status}）` })),
      ),
    );
  if (
    !response.body ||
    !response.headers.get("content-type")?.includes("text/event-stream")
  )
    throw new Error("服务未返回有效的决策事件流。");
  const reader = response.body.getReader(),
    decoder = new TextDecoder();
  let buffer = "",
    terminal = false;
  function consume() {
    let match;
    while ((match = /\r?\n\r?\n/.exec(buffer))) {
      const frame = buffer.slice(0, match.index);
      buffer = buffer.slice(match.index + match[0].length);
      let event = "message";
      const data = [];
      for (const line of frame.split(/\r?\n/)) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        if (line.startsWith("data:"))
          data.push(line.slice(5).replace(/^ /, ""));
      }
      if (!data.length) continue;
      const value = JSON.parse(data.join("\n"));
      onEvent(event, value);
      if (["completed", "waiting_input", "failed"].includes(event))
        terminal = true;
    }
  }
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      consume();
    }
    buffer += decoder.decode();
    consume();
    if (!terminal)
      throw new Error(
        "连接中断，尚未收到最终状态。请刷新历史任务查看已保存结果；不会自动重发问题。",
      );
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

// ASR only returns text; creating or resuming an Agent task remains an explicit user action.
export function transcribeAudio(blob, extension, signal) {
  const body = new FormData();
  body.append("file", blob, `recording.${extension}`);
  return api("/speech/transcribe", { method: "POST", body, signal });
}


// TTS returns MP3, while failure responses remain ordinary JSON errors.
export async function synthesizeSpeech(text, signal) {
  let response;
  try {
    response = await fetch("/api/speech/synthesize", {
      method: "POST", signal,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("无法连接语音播报服务，文字结果仍可查看。");
  }
  if (!response.ok) throw new Error(errorText(await response.json().catch(() => ({ message: "语音合成失败，请稍后重试。" }))));
  if (!response.headers.get("content-type")?.includes("audio/mpeg"))
    throw new Error("语音服务未返回有效MP3音频。");
  const blob = await response.blob();
  if (!blob.size || blob.size > 10 * 1024 * 1024) throw new Error("语音音频为空或超过大小限制。");
  return blob;
}
