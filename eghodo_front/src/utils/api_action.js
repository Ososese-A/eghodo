const TOKEN = "eghodo_token";
const listeners = new Set();

export const getToken = () => localStorage.getItem(TOKEN);
export const saveToken = (token) => localStorage.setItem(TOKEN, token);

export function logOut() {
  localStorage.removeItem(TOKEN);
  listeners.forEach((listener) => listener());
}

export function onLogOut(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function failure(status, answer, message) {
  const error = new Error(answer?.error?.message || message || "Something went wrong. Try again.");
  error.fields = answer?.error?.fields || {};
  error.code = answer?.error?.code;
  error.status = status;
  return error;
}

/** The login ran out. The app's own form errors carry an `error` field instead. */
function loginEnded(status, answer) {
  if ((status !== 401 && status !== 422) || !getToken() || answer?.error) return false;
  logOut();
  return true;
}

async function send(path, { method = "GET", body, signal } = {}) {
  const headers = {};
  if (getToken() && !path.startsWith("/public/")) headers.Authorization = `Bearer ${getToken()}`;
  if (body) headers["Content-Type"] = "application/json";
  try {
    return await fetch(`/api${path}`, { method, headers, signal, body: body && JSON.stringify(body) });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Eghodo cannot be reached. Check the internet, then try again.", { cause: error });
  }
}

export async function api(path, options) {
  const response = await send(path, options);
  const answer = await response.json().catch(() => null);
  if (response.ok) return answer;
  if (loginEnded(response.status, answer)) throw new Error("Log in again.");
  throw failure(response.status, answer);
}

/** Send files, and say how far it is. `fetch` cannot do that, so this is the older way. */
export function upload(path, parts, onProgress = () => {}) {
  const form = new FormData();
  for (const [name, value, fileName] of parts) {
    if (fileName) form.append(name, value, fileName);
    else form.append(name, value);
  }
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `/api${path}`);
    if (getToken() && !path.startsWith("/public/")) {
      request.setRequestHeader("Authorization", `Bearer ${getToken()}`);
    }
    request.upload.onprogress = (event) => event.lengthComputable && onProgress(event.loaded / event.total);
    request.onload = () => {
      let answer = null;
      try {
        answer = JSON.parse(request.responseText);
      } catch {
        // An answer that is no JSON is handled as a failure below.
      }
      if (request.status < 300 && answer) resolve(answer);
      else if (loginEnded(request.status, answer)) reject(new Error("Log in again."));
      else reject(failure(request.status, answer));
    };
    request.onerror = () => reject(new Error("The upload stopped. Check the internet, then try again."));
    request.send(form);
  });
}

export function saveFile(blob, name) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

export async function download(path, name) {
  const response = await send(path);
  if (!response.ok) throw new Error("The file could not be made. Try again.");
  saveFile(await response.blob(), name);
}
