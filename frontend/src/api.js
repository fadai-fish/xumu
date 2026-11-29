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

export async function api(path, { method = "GET", body, params } = {}) {
  let response;
  try {
    response = await fetch(`/api${path}${queryString(params)}`, {
      method,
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
  } catch {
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
