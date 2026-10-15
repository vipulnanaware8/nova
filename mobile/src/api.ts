// REST calls to the NOVA Sync server.

export type Session = {
  server: string; // e.g. http://192.168.1.20:8765
  token: string;
  deviceId: string;
  name: string;
};

export type Device = {
  id: string;
  name: string;
  platform: string;
  online: boolean;
  last_seen: number | null;
};

export class ApiError extends Error {}

export function normalizeServer(url: string): string {
  let u = url.trim().replace(/\/+$/, '');
  if (u && !/^https?:\/\//.test(u)) u = `http://${u}`;
  return u;
}

async function request<T>(server: string, method: string, path: string, token?: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(server + path, {
      method,
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(`Can't reach ${server}. Is the PC on the same Wi-Fi and Nova running?`);
  }
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const detail = data?.detail;
    throw new ApiError(typeof detail === 'string' ? detail : `Server error ${res.status}`);
  }
  return data as T;
}

type TokenOut = { token: string; user_id: number; name: string };

export async function signIn(server: string, email: string, password: string, name: string, create: boolean): Promise<Session> {
  const auth = create
    ? await request<TokenOut>(server, 'POST', '/auth/register', undefined, { email, name: name || 'Nova user', password })
    : await request<TokenOut>(server, 'POST', '/auth/login', undefined, { email, password });
  return registerPhone(server, auth);
}

/** Is "Continue with Google" set up on the PC, and with which Web client ID? */
export function googleConfig(server: string): Promise<{ enabled: boolean; web_client_id: string }> {
  return request(server, 'GET', '/auth/google/config');
}

/** Sign in (or create the account) with a Google ID token from the account picker. */
export async function signInWithGoogle(server: string, idToken: string): Promise<Session> {
  return registerPhone(server, await request<TokenOut>(server, 'POST', '/auth/google', undefined, { id_token: idToken }));
}

async function registerPhone(server: string, auth: TokenOut): Promise<Session> {
  const device = await request<{ id: string }>(server, 'POST', '/devices', auth.token, {
    name: 'Phone',
    platform: 'android',
  });
  return { server, token: auth.token, deviceId: device.id, name: auth.name };
}

export function listDevices(s: Session): Promise<Device[]> {
  return request<Device[]>(s.server, 'GET', '/devices', s.token);
}

export async function signOut(s: Session): Promise<void> {
  try {
    await request(s.server, 'DELETE', `/devices/${s.deviceId}`, s.token);
  } catch {
    // Server unreachable: forget the session locally anyway
  }
}
