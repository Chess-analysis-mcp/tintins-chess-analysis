// Requests to the app's own server. Every reply is JSON, including errors: a 4xx or 5xx carries
// {error: "..."}, so callers look for `error` instead of the status. Rejects when there is no JSON
// reply at all (the server is gone, or crashed).
const request = async (path, options) => (await fetch(path, options)).json();

export const getJson = (path) => request(path);

export const postJson = (path, body) => request(path, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});
