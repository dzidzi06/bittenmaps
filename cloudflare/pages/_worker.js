/**
 * BittenMaps Cloudflare Pages entrypoint.
 * Keep this file in sync with the deployed Pages Direct Upload version.
 * The application and API remain hosted by the validated TEST Worker.
 */
const ORIGIN = "https://bittenmaps-redesign-test.belgasmiramzi.workers.dev";

export default {
  async fetch(request) {
    const incoming = new URL(request.url);
    const target = new URL(ORIGIN);
    target.pathname = incoming.pathname;
    target.search = incoming.search;

    const headers = new Headers(request.headers);
    headers.set("X-Forwarded-Host", incoming.host);

    return fetch(new Request(target.toString(), {
      method: request.method,
      headers,
      body: request.method === "GET" || request.method === "HEAD" ? undefined : request.body,
      redirect: "manual"
    }));
  }
};
