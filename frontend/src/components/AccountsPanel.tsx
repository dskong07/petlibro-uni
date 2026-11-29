import { useState } from "react";
import {
  CheckCircle2,
  Cloud,
  Info,
  Link2,
  Loader2,
  Radar,
  ShieldAlert,
  Trash2,
  Wifi,
} from "lucide-react";
import { api } from "../api";
import type { LinkedAccount, Profile, ProviderType } from "../types";

export const COMMON_TIMEZONES = [
  "America/Los_Angeles",
  "America/Denver",
  "America/Chicago",
  "America/New_York",
  "America/Phoenix",
  "America/Toronto",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Tokyo",
  "Australia/Sydney",
  "UTC",
];

interface AccountsPanelProps {
  profile: Profile;
  accounts: LinkedAccount[];
  onDataChanged: (toast?: string) => Promise<void>;
  onError: (msg: string) => void;
}

export function AccountsPanel({
  profile,
  accounts,
  onDataChanged,
  onError,
}: AccountsPanelProps) {
  const [profileName, setProfileName] = useState(profile.name);
  const [profileTz, setProfileTz] = useState(profile.timezone);
  const [savingProfile, setSavingProfile] = useState(false);

  // Lite form state
  const [liteEmail, setLiteEmail] = useState("");
  const [litePassword, setLitePassword] = useState("");
  const [liteCountry, setLiteCountry] = useState("1");
  const [liteManualIp, setLiteManualIp] = useState("");
  const [linkingLite, setLinkingLite] = useState(false);

  // New form state
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRegion, setNewRegion] = useState("US");
  const [linkingNew, setLinkingNew] = useState(false);

  // Per-account action busy map
  const [busyAccountId, setBusyAccountId] = useState<string | null>(null);
  const [scanIpByAccount, setScanIpByAccount] = useState<Record<string, string>>({});

  const liteAccounts = accounts.filter((a) => a.provider === "petlibro_lite");
  const newAccounts = accounts.filter((a) => a.provider === "petlibro_new");

  async function handleSaveProfile(e: React.FormEvent) {
    e.preventDefault();
    setSavingProfile(true);
    try {
      await api.updateProfile(profile.id, { name: profileName, timezone: profileTz });
      await onDataChanged("Household profile updated.");
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to update profile");
    } finally {
      setSavingProfile(false);
    }
  }

  async function handleLink(provider: ProviderType, e: React.FormEvent) {
    e.preventDefault();
    const isLite = provider === "petlibro_lite";
    if (isLite) setLinkingLite(true);
    else setLinkingNew(true);

    try {
      const acc = await api.linkAccount(profile.id, {
        provider,
        email: isLite ? liteEmail : newEmail,
        password: isLite ? litePassword : newPassword,
        region_or_country: isLite ? liteCountry : newRegion,
        manual_ip: isLite && liteManualIp.trim() ? liteManualIp.trim() : undefined,
      });
      if (isLite) {
        setLitePassword("");
      } else {
        setNewPassword("");
      }
      await onDataChanged(
        `Linked ${acc.email} (${acc.device_count} feeder${acc.device_count === 1 ? "" : "s"} discovered).`
      );
    } catch (err) {
      onError(err instanceof Error ? err.message : "Account linking failed");
    } finally {
      if (isLite) setLinkingLite(false);
      else setLinkingNew(false);
    }
  }

  async function handleTest(acc: LinkedAccount) {
    setBusyAccountId(acc.id);
    try {
      const res = await api.testAccount(acc.id);
      if (res.ok) {
        await onDataChanged(res.message);
      } else {
        onError(res.message);
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : "Connection test failed");
    } finally {
      setBusyAccountId(null);
    }
  }

  async function handleDiscover(acc: LinkedAccount) {
    setBusyAccountId(acc.id);
    try {
      const manualIp = scanIpByAccount[acc.id]?.trim() || undefined;
      const devs = await api.discoverDevices(acc.id, manualIp);
      await onDataChanged(
        `Discovered ${devs.length} feeder(s) on ${acc.email} and pulled native schedules.`
      );
    } catch (err) {
      onError(err instanceof Error ? err.message : "Device discovery failed");
    } finally {
      setBusyAccountId(null);
    }
  }

  async function handleDelete(acc: LinkedAccount) {
    if (!window.confirm(`Unlink ${acc.email} and remove its discovered devices from this profile?`)) {
      return;
    }
    setBusyAccountId(acc.id);
    try {
      await api.deleteAccount(acc.id);
      await onDataChanged(`Unlinked ${acc.email}.`);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to unlink account");
    } finally {
      setBusyAccountId(null);
    }
  }

  function renderAccountCard(acc: LinkedAccount) {
    const busy = busyAccountId === acc.id;
    const isLite = acc.provider === "petlibro_lite";
    return (
      <div
        key={acc.id}
        className="rounded-xl border border-slate-800 bg-slate-950/70 p-4 space-y-3"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <span className="font-medium text-slate-100">{acc.email}</span>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
                  acc.status === "connected"
                    ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                    : "bg-rose-500/15 text-rose-300 border border-rose-500/30"
                }`}
              >
                {acc.status === "connected" ? (
                  <CheckCircle2 className="h-3 w-3" />
                ) : (
                  <ShieldAlert className="h-3 w-3" />
                )}
                {acc.status}
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Region/Country: {acc.region_or_country} • {acc.device_count} feeder(s) linked
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => handleTest(acc)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              {busy ? "Working..." : "Test Auth"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleDelete(acc)}
              className="rounded-lg border border-rose-900/60 bg-rose-950/40 p-1.5 text-rose-300 hover:bg-rose-900/50 disabled:opacity-50"
              title="Unlink account"
            >
              <Trash2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {acc.last_error && (
          <p className="rounded-lg bg-rose-950/50 border border-rose-900/60 px-3 py-2 text-xs text-rose-300">
            {acc.last_error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-1">
          {isLite && (
            <input
              type="text"
              placeholder="Optional LAN IP (e.g. 192.168.1.50)"
              value={scanIpByAccount[acc.id] ?? ""}
              onChange={(e) =>
                setScanIpByAccount((prev) => ({ ...prev, [acc.id]: e.target.value }))
              }
              className="w-56 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
            />
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => handleDiscover(acc)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 border border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
          >
            <Radar className="h-3.5 w-3.5 text-amber-400" />
            {isLite ? "Scan LAN & Pull Schedules" : "Discover Devices & Pull Schedules"}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Parent Profile Settings */}
      <form
        onSubmit={handleSaveProfile}
        className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5 space-y-4"
      >
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-100">Parent Household Profile</h2>
            <p className="text-xs text-slate-400">
              Central profile unifying your PetLibro Lite and PetLibro (New) accounts & schedules.
            </p>
          </div>
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Household Profile Name
            </label>
            <input
              type="text"
              required
              value={profileName}
              onChange={(e) => setProfileName(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Schedule Timezone (IANA)
            </label>
            <select
              value={profileTz}
              onChange={(e) => setProfileTz(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
            >
              {!COMMON_TIMEZONES.includes(profileTz) && (
                <option value={profileTz}>{profileTz}</option>
              )}
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>
          <div>
            <button
              type="submit"
              disabled={savingProfile}
              className="w-full sm:w-auto rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {savingProfile ? "Saving..." : "Save Profile"}
            </button>
          </div>
        </div>
      </form>

      {/* Dual Provider Account Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* PetLibro Lite (PLAF103) */}
        <div className="rounded-2xl border border-amber-500/20 bg-slate-900/60 p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <Wifi className="h-4 w-4 text-amber-400" />
                <h3 className="text-base font-semibold text-slate-100">
                  PetLibro Lite Account (PLAF103 Granary)
                </h3>
              </div>
              <p className="text-xs text-slate-400 mt-1">
                Signs into Tuya whitelabel cloud once to fetch your feeder&apos;s{" "}
                <code className="text-amber-300">localKey</code>, then controls schedules & feeds
                directly over your home LAN.
              </p>
            </div>
          </div>

          {liteAccounts.length > 0 && (
            <div className="space-y-3">{liteAccounts.map(renderAccountCard)}</div>
          )}

          <form onSubmit={(e) => handleLink("petlibro_lite", e)} className="space-y-3 pt-1">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
              {liteAccounts.length > 0 ? "Update or Link Another Lite Account" : "Link Lite Account"}
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <input
                type="email"
                required
                placeholder="PetLibro Lite Email"
                value={liteEmail}
                onChange={(e) => setLiteEmail(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
              />
              <input
                type="password"
                required
                placeholder="Password"
                value={litePassword}
                onChange={(e) => setLitePassword(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <input
                type="text"
                placeholder="Phone Country Code (1 = US/CA)"
                value={liteCountry}
                onChange={(e) => setLiteCountry(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
              />
              <input
                type="text"
                placeholder="Optional Feeder LAN IP (skips UDP scan)"
                value={liteManualIp}
                onChange={(e) => setLiteManualIp(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-amber-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={linkingLite}
              className="inline-flex items-center gap-2 rounded-lg bg-amber-600 px-4 py-2 text-sm font-medium text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {linkingLite ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Link2 className="h-4 w-4" />
              )}
              {linkingLite ? "Signing in & Scanning LAN..." : "Link PetLibro Lite"}
            </button>
          </form>
        </div>

        {/* PetLibro New (PLAF109 Polar Wet Food) */}
        <div className="rounded-2xl border border-sky-500/20 bg-slate-900/60 p-5 space-y-4">
          <div>
            <div className="flex items-center gap-2">
              <Cloud className="h-4 w-4 text-sky-400" />
              <h3 className="text-base font-semibold text-slate-100">
                PetLibro Account (PLAF109 Polar Wet Food)
              </h3>
            </div>
            <p className="text-xs text-slate-400 mt-1">
              Connects to PetLibro&apos;s cloud REST API (<code className="text-sky-300">api.us.petlibro.com</code>)
              for refrigerated plate schedules, chamber telemetry, and lid controls.
            </p>
          </div>

          <div className="flex items-start gap-2 rounded-xl border border-sky-500/25 bg-sky-950/30 p-3 text-xs text-sky-200">
            <Info className="h-4 w-4 shrink-0 text-sky-400 mt-0.5" />
            <span>
              <strong>Single-session tip:</strong> The newer PetLibro app only allows one active
              device login per account. Create a secondary PetLibro account and use{" "}
              <em>Device Sharing</em> in the mobile app so both your phone and this scheduler stay
              logged in simultaneously.
            </span>
          </div>

          {newAccounts.length > 0 && (
            <div className="space-y-3">{newAccounts.map(renderAccountCard)}</div>
          )}

          <form onSubmit={(e) => handleLink("petlibro_new", e)} className="space-y-3 pt-1">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-400">
              {newAccounts.length > 0 ? "Update or Link Another PetLibro Account" : "Link PetLibro Account"}
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <input
                type="email"
                required
                placeholder="PetLibro Email"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
              />
              <input
                type="password"
                required
                placeholder="Password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <select
                value={newRegion}
                onChange={(e) => setNewRegion(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-sky-500 focus:outline-none"
              >
                <option value="US">US / North America</option>
                <option value="EU">Europe (EU / UK)</option>
              </select>
            </div>
            <button
              type="submit"
              disabled={linkingNew}
              className="inline-flex items-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-sm font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              {linkingNew ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Link2 className="h-4 w-4" />
              )}
              {linkingNew ? "Connecting..." : "Link PetLibro (New)"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
