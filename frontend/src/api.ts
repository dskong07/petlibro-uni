import type {
  FeederDevice,
  LinkedAccount,
  Profile,
  ProviderType,
  RawDpsResponse,
  ScheduleEntry,
  ScheduleOverview,
  SchedulePayload,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const errJson = await resp.json();
      if (typeof errJson?.detail === "string") {
        detail = errJson.detail;
      } else if (Array.isArray(errJson?.detail)) {
        detail = errJson.detail.map((d: { msg?: string }) => d.msg ?? JSON.stringify(d)).join("; ");
      }
    } catch {
      // fallback to status
    }
    throw new Error(detail);
  }

  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  // Profiles
  listProfiles: () => request<Profile[]>("/api/profiles"),
  createProfile: (name: string, timezone: string) =>
    request<Profile>("/api/profiles", {
      method: "POST",
      body: JSON.stringify({ name, timezone }),
    }),
  updateProfile: (profileId: string, patch: { name?: string; timezone?: string }) =>
    request<Profile>(`/api/profiles/${profileId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),

  // Linked Accounts
  listAccounts: (profileId: string) =>
    request<LinkedAccount[]>(`/api/profiles/${profileId}/accounts`),
  linkAccount: (
    profileId: string,
    payload: {
      provider: ProviderType;
      email: string;
      password: string;
      region_or_country?: string;
      manual_ip?: string;
    }
  ) =>
    request<LinkedAccount>(`/api/profiles/${profileId}/accounts`, {
      method: "POST",
      body: JSON.stringify({ ...payload, auto_discover: true }),
    }),
  testAccount: (accountId: string) =>
    request<{ account: LinkedAccount; ok: boolean; message: string }>(
      `/api/accounts/${accountId}/test`,
      { method: "POST" }
    ),
  deleteAccount: (accountId: string) =>
    request<void>(`/api/accounts/${accountId}`, { method: "DELETE" }),

  // Devices & Actions
  listDevices: (profileId: string) =>
    request<FeederDevice[]>(`/api/profiles/${profileId}/devices`),
  discoverDevices: (accountId: string, manualIp?: string) =>
    request<FeederDevice[]>(`/api/accounts/${accountId}/discover`, {
      method: "POST",
      body: JSON.stringify({ manual_ip: manualIp || null, pull_schedules: true }),
    }),
  updateDevice: (
    deviceId: string,
    patch: {
      name?: string;
      host?: string;
      protocol?: string;
      dp_map?: Record<string, number>;
      template_name?: string;
    }
  ) =>
    request<FeederDevice>(`/api/devices/${deviceId}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  getRawDps: (deviceId: string) =>
    request<RawDpsResponse>(`/api/devices/${deviceId}/raw-dps`),
  refreshDevice: (deviceId: string) =>
    request<FeederDevice>(`/api/devices/${deviceId}/refresh`, { method: "POST" }),
  manualFeed: (deviceId: string, payload: { portions?: number; plate?: number }) =>
    request<{ ok: boolean; message: string; device: FeederDevice }>(
      `/api/devices/${deviceId}/feed`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  stopFeed: (deviceId: string) =>
    request<{ ok: boolean; message: string; device: FeederDevice }>(
      `/api/devices/${deviceId}/stop-feed`,
      { method: "POST" }
    ),
  rotatePlate: (deviceId: string, targetPlate?: number) =>
    request<{ ok: boolean; message: string; device: FeederDevice }>(
      `/api/devices/${deviceId}/rotate-plate`,
      {
        method: "POST",
        body: JSON.stringify({ target_plate: targetPlate ?? null }),
      }
    ),
  setMasterSwitch: (deviceId: string, enabled: boolean) =>
    request<{ ok: boolean; message: string; device: FeederDevice }>(
      `/api/devices/${deviceId}/master-switch`,
      {
        method: "POST",
        body: JSON.stringify({ enabled }),
      }
    ),

  // Unified Schedules
  listSchedules: (profileId: string, deviceId?: string) => {
    const q = deviceId ? `?device_id=${encodeURIComponent(deviceId)}` : "";
    return request<ScheduleOverview>(`/api/profiles/${profileId}/schedules${q}`);
  },
  createSchedule: (profileId: string, payload: SchedulePayload) =>
    request<ScheduleEntry>(`/api/profiles/${profileId}/schedules`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateSchedule: (entryId: string, payload: Partial<SchedulePayload>) =>
    request<ScheduleEntry>(`/api/schedules/${entryId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteSchedule: (entryId: string) =>
    request<void>(`/api/schedules/${entryId}`, { method: "DELETE" }),
  pullSchedules: (profileId: string) =>
    request<{ ok: boolean; message: string; entries: ScheduleEntry[]; errors: string[] }>(
      `/api/profiles/${profileId}/schedules/pull`,
      { method: "POST" }
    ),
  pushDeviceSchedules: (deviceId: string) =>
    request<{ ok: boolean; message: string; entries: ScheduleEntry[]; errors: string[] }>(
      `/api/devices/${deviceId}/schedules/push`,
      { method: "POST" }
    ),
};
