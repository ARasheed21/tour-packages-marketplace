/**
 * The access token lives only in memory. Scripts on the page could read localStorage, and a page
 * reload simply asks the API for a new token with the HttpOnly refresh cookie.
 */
let accessToken: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function setAccessToken(token: string | null): void {
  accessToken = token;
}
