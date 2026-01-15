export function apiBase(): string {
  const env = process.env.NEXT_PUBLIC_API_URL;
  if (typeof window === "undefined") {
    return env || "http://api:8080";
  }
  if (env && !/https?:\/\/api(?::|$)/.test(env)) {
    return env;
  }
  if (window.location?.origin) {
    return window.location.origin.replace(/:\d+$/, ":8080");
  }
  return "http://localhost:8080";
}
