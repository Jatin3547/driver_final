import { API_BASE_URL } from '../config';

export interface AuthUser {
  id: string;
  email: string;
  full_name: string;
  role: string;
  driver_code?: string | null;
}

export type LoginPortal = 'manager' | 'driver';

export interface LoginResult {
  access_token: string;
  token_type: string;
  user: AuthUser;
}

const TOKEN_KEY = 'fleetguard_token';
const AUTH_REQUEST_TIMEOUT_MS = 10_000;

async function fetchWithTimeout(input: RequestInfo | URL, init: RequestInit, timeoutMessage: string): Promise<Response> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), AUTH_REQUEST_TIMEOUT_MS);
  try {
    return await fetch(input, { ...init, signal: controller.signal });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === 'AbortError') throw new Error(timeoutMessage);
    throw new Error('Cannot reach the FleetGuard backend. Check that the backend and /api proxy are running.');
  } finally {
    window.clearTimeout(timer);
  }
}

function responseMessage(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== 'object') return fallback;
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => {
      if (typeof item === 'string') return item;
      if (item && typeof item === 'object') {
        const message = (item as { msg?: unknown }).msg;
        return typeof message === 'string' ? message : null;
      }
      return null;
    }).filter((message): message is string => Boolean(message));
    if (messages.length) return messages.join('; ');
  }
  if (detail && typeof detail === 'object') {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return fallback;
}

export function getStoredToken(): string | null {
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

/** Real backend call. The FastAPI login route uses OAuth2PasswordRequestForm,
 * which expects application/x-www-form-urlencoded — not JSON — so this
 * bypasses the shared JSON apiClient and builds the request directly. */
export async function login(
  email: string,
  password: string,
  portal?: LoginPortal,
): Promise<LoginResult> {
  const body = new URLSearchParams();
  body.set('username', email);
  body.set('password', password);
  if (portal) body.set('scope', portal);

  const res = await fetchWithTimeout(`${API_BASE_URL}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body,
  }, 'Login timed out while waiting for the FleetGuard backend.');

  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(responseMessage(detail, `Login failed (${res.status})`));
  }
  return res.json() as Promise<LoginResult>;
}

export async function register(email: string, password: string, fullName: string): Promise<AuthUser> {
  const res = await fetch(`${API_BASE_URL}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, full_name: fullName }),
  });

  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(responseMessage(detail, `Registration failed (${res.status})`));
  }
  return res.json() as Promise<AuthUser>;
}

export async function registerDriver(payload: Record<string, unknown>): Promise<AuthUser> {
  const endpoint = `${API_BASE_URL.replace(/\/+$/, '')}/auth/register-driver`;
  const res = await fetchWithTimeout(endpoint, {
    method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(payload),
  }, 'Registration timed out while waiting for the FleetGuard backend.');
  if (!res.ok) {
    const raw = await res.text();
    let detail: unknown = {};
    try { detail = raw ? JSON.parse(raw) : {}; } catch { detail = { detail: raw }; }
    throw new Error(responseMessage(detail, `Registration failed (${res.status}) at ${endpoint}`));
  }
  return res.json() as Promise<AuthUser>;
}

export async function fetchCurrentUser(token: string): Promise<AuthUser> {
  const res = await fetchWithTimeout(`${API_BASE_URL}/auth/me`, {
    headers: { Authorization: `Bearer ${token}` },
  }, 'Session restoration timed out while waiting for the FleetGuard backend.');
  if (!res.ok) throw new Error('Session expired');
  return res.json() as Promise<AuthUser>;
}
