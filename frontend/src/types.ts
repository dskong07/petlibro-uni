export type ProviderType = "petlibro_lite" | "petlibro_new";
export type FeederType = "dry" | "wet";
export type SyncState = "synced" | "pending" | "error";

export interface Profile {
  id: string;
  name: string;
  timezone: string;
  created_at: string;
}

export interface LinkedAccount {
  id: string;
  profile_id: string;
  provider: ProviderType;
  email: string;
  region_or_country: string;
  status: string;
  last_error: string | null;
  last_synced_at: string | null;
  created_at: string;
  device_count: number;
}

export interface FeederDevice {
  id: string;
  profile_id: string;
  linked_account_id: string;
  provider: ProviderType;
  external_id: string;
  model: string;
  name: string;
  feeder_type: FeederType;
  online: boolean;
  last_seen_at: string | null;
  created_at: string;
  connection_meta: {
    host?: string;
    protocol?: string;
    has_local_key?: boolean;
    dp_map?: Record<string, number>;
    template_name?: string;
    mac?: string;
    product_id?: string;
    [key: string]: unknown;
  };
  last_state: {
    // Dry (PLAF103)
    master_on?: boolean | null;
    device_state?: string;
    food_level?: string;
    warning?: string;
    warning_code?: number | null;
    portions_today?: number | null;
    // Wet (PLAF109 Polar)
    plate_position?: number;
    temperature_c?: number | null;
    temperature_f?: number | null;
    door_blocked?: boolean;
    battery_state?: string;
    electric_quantity?: number | null;
    wifi_rssi?: number | null;
    wifi_ssid?: string | null;
    manual_feed_id?: number | null;
    manual_feed_active?: boolean;
    template_name?: string;
    feeding_plan_active?: boolean;
    last_error?: string;
    [key: string]: unknown;
  };
}

export interface RawDpsResponse {
  device_id: string;
  external_id: string;
  host: string | null;
  dp_map: Record<string, number>;
  raw_dps: Record<string, unknown>;
}

export interface ScheduleEntry {
  id: string;
  profile_id: string;
  device_id: string;
  device_name: string;
  device_model: string;
  feeder_type: FeederType;
  provider: ProviderType;
  external_slot_id: string | null;
  label: string;
  enabled: boolean;
  start_time: string;
  end_time: string | null;
  days: string[];
  portions: number | null;
  plate: number | null;
  sync_state: SyncState;
  last_error: string | null;
  updated_at: string;
}

export interface TimelineOccurrence {
  entry_id: string;
  device_id: string;
  device_name: string;
  device_model: string;
  feeder_type: FeederType;
  provider: ProviderType;
  label: string;
  enabled: boolean;
  scheduled_at: string;
  end_at: string | null;
  start_time: string;
  end_time: string | null;
  portions: number | null;
  plate: number | null;
  sync_state: SyncState;
  conflict_with: string[];
}

export interface ScheduleOverview {
  entries: ScheduleEntry[];
  upcoming: TimelineOccurrence[];
  next_feed: TimelineOccurrence | null;
}

export interface SchedulePayload {
  device_id: string;
  label: string;
  enabled: boolean;
  start_time: string;
  end_time?: string | null;
  days?: string[];
  portions?: number | null;
  plate?: number | null;
}
