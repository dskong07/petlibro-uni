import { useCallback, useEffect, useState } from "react";
import {
  CalendarClock,
  Cat,
  CheckCircle2,
  Loader2,
  Plus,
  Settings,
  XCircle,
} from "lucide-react";
import { api } from "./api";
import { AccountsPanel, COMMON_TIMEZONES } from "./components/AccountsPanel";
import { FeederCards } from "./components/FeederCards";
import { UnifiedSchedule } from "./components/UnifiedSchedule";
import type { FeederDevice, LinkedAccount, Profile, ScheduleOverview } from "./types";

export default function App() {
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [activeProfileId, setActiveProfileId] = useState<string>("");
  const [accounts, setAccounts] = useState<LinkedAccount[]>([]);
  const [devices, setDevices] = useState<FeederDevice[]>([]);
  const [scheduleOverview, setScheduleOverview] = useState<ScheduleOverview>({
    entries: [],
    upcoming: [],
    next_feed: null,
  });

  const [activeTab, setActiveTab] = useState<"dashboard" | "accounts">("dashboard");
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState<string | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  // New Profile onboarding state
  const [creatingProfile, setCreatingProfile] = useState(false);
  const [newProfileName, setNewProfileName] = useState("My Household");
  const [newProfileTz, setNewProfileTz] = useState(
    Intl.DateTimeFormat().resolvedOptions().timeZone || "America/Los_Angeles"
  );

  const showToast = useCallback((msg?: string) => {
    if (!msg) return;
    setToast(msg);
    setErrorBanner(null);
    window.setTimeout(() => {
      setToast((curr) => (curr === msg ? null : curr));
    }, 4500);
  }, []);

  const loadProfileData = useCallback(async (profileId: string) => {
    const [accs, devs, sched] = await Promise.all([
      api.listAccounts(profileId),
      api.listDevices(profileId),
      api.listSchedules(profileId),
    ]);
    setAccounts(accs);
    setDevices(devs);
    setScheduleOverview(sched);
  }, []);

  const bootstrap = useCallback(async () => {
    setLoading(true);
    try {
      const list = await api.listProfiles();
      setProfiles(list);
      if (list.length > 0) {
        const chosen = list[0].id;
        setActiveProfileId(chosen);
        await loadProfileData(chosen);
        const accs = await api.listAccounts(chosen);
        if (accs.length === 0) {
          setActiveTab("accounts");
        }
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Unable to reach backend API");
    } finally {
      setLoading(false);
    }
  }, [loadProfileData]);

  useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  // Periodic lightweight status refresh while dashboard is open
  useEffect(() => {
    if (!activeProfileId) return;
    const timer = window.setInterval(() => {
      void loadProfileData(activeProfileId).catch(() => {});
    }, 30000);
    return () => window.clearInterval(timer);
  }, [activeProfileId, loadProfileData]);

  const handleDataChanged = useCallback(
    async (toastMsg?: string) => {
      const list = await api.listProfiles();
      setProfiles(list);
      if (activeProfileId) {
        await loadProfileData(activeProfileId);
      }
      if (toastMsg) showToast(toastMsg);
    },
    [activeProfileId, loadProfileData, showToast]
  );

  async function handleCreateProfile(e: React.FormEvent) {
    e.preventDefault();
    try {
      const created = await api.createProfile(newProfileName, newProfileTz);
      const updated = [...profiles, created];
      setProfiles(updated);
      setActiveProfileId(created.id);
      setCreatingProfile(false);
      await loadProfileData(created.id);
      setActiveTab("accounts");
      showToast(`Created parent profile "${created.name}".`);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : "Failed to create profile");
    }
  }

  async function handleSwitchProfile(nextId: string) {
    if (nextId === "__new__") {
      setCreatingProfile(true);
      return;
    }
    setActiveProfileId(nextId);
    await loadProfileData(nextId);
  }

  const activeProfile = profiles.find((p) => p.id === activeProfileId) ?? null;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      {/* Header */}
      <header className="border-b border-slate-800/80 bg-slate-950/90 backdrop-blur sticky top-0 z-30">
        <div className="mx-auto max-w-6xl px-4 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-amber-500 to-sky-500 text-slate-950 shadow">
              <Cat className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-base sm:text-lg font-bold tracking-tight text-white">
                PetLibro Uni
              </h1>
              <p className="text-xs text-slate-400">
                Unified PLAF103 (Lite LAN) &amp; PLAF109 (Polar Cloud) Scheduler
              </p>
            </div>
          </div>

          {activeProfile && (
            <div className="flex flex-wrap items-center gap-2.5">
              <select
                value={activeProfile.id}
                onChange={(e) => void handleSwitchProfile(e.target.value)}
                className="rounded-xl border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 focus:border-indigo-500 focus:outline-none"
              >
                {profiles.map((p) => (
                  <option key={p.id} value={p.id}>
                    Profile: {p.name}
                  </option>
                ))}
                <option value="__new__">+ New Parent Profile...</option>
              </select>

              <nav className="inline-flex rounded-xl border border-slate-800 bg-slate-900 p-1">
                <button
                  type="button"
                  onClick={() => setActiveTab("dashboard")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    activeTab === "dashboard"
                      ? "bg-indigo-600 text-white"
                      : "text-slate-300 hover:text-white"
                  }`}
                >
                  <CalendarClock className="h-3.5 w-3.5" />
                  Schedule &amp; Feeders
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab("accounts")}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    activeTab === "accounts"
                      ? "bg-indigo-600 text-white"
                      : "text-slate-300 hover:text-white"
                  }`}
                >
                  <Settings className="h-3.5 w-3.5" />
                  Accounts &amp; Profile ({accounts.length})
                </button>
              </nav>
            </div>
          )}
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-6xl px-4 sm:px-6 py-6 space-y-6">
        {toast && (
          <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-950/50 px-4 py-3 text-xs text-emerald-200">
            <span className="inline-flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-400" />
              {toast}
            </span>
            <button
              type="button"
              onClick={() => setToast(null)}
              className="text-emerald-300 hover:text-white"
            >
              Dismiss
            </button>
          </div>
        )}

        {errorBanner && (
          <div className="flex items-center justify-between rounded-xl border border-rose-500/40 bg-rose-950/60 px-4 py-3 text-xs text-rose-200">
            <span className="inline-flex items-center gap-2">
              <XCircle className="h-4 w-4 text-rose-400 shrink-0" />
              {errorBanner}
            </span>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="text-rose-300 hover:text-white ml-4"
            >
              Dismiss
            </button>
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-24 text-slate-400 gap-2 text-sm">
            <Loader2 className="h-5 w-5 animate-spin text-indigo-400" />
            Loading unified feeder workspace...
          </div>
        ) : !activeProfile || creatingProfile ? (
          /* First-time Parent Profile Creation Card */
          <form
            onSubmit={handleCreateProfile}
            className="mx-auto max-w-lg rounded-2xl border border-slate-800 bg-slate-900/70 p-6 space-y-4 mt-8"
          >
            <div className="flex items-center gap-2.5">
              <Plus className="h-5 w-5 text-indigo-400" />
              <h2 className="text-lg font-semibold text-white">
                Create Parent Household Profile
              </h2>
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Start by creating a parent profile. You will then link your{" "}
              <strong>PetLibro Lite</strong> account (for your PLAF103 Granary feeder) and your{" "}
              <strong>PetLibro</strong> account (for your PLAF109 Polar wet food feeder) under one
              unified schedule.
            </p>
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">
                Profile Name
              </label>
              <input
                type="text"
                required
                value={newProfileName}
                onChange={(e) => setNewProfileName(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">
                Household Timezone
              </label>
              <select
                value={newProfileTz}
                onChange={(e) => setNewProfileTz(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
              >
                {!COMMON_TIMEZONES.includes(newProfileTz) && (
                  <option value={newProfileTz}>{newProfileTz}</option>
                )}
                {COMMON_TIMEZONES.map((tz) => (
                  <option key={tz} value={tz}>
                    {tz}
                  </option>
                ))}
              </select>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              {profiles.length > 0 && (
                <button
                  type="button"
                  onClick={() => setCreatingProfile(false)}
                  className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
              )}
              <button
                type="submit"
                className="rounded-lg bg-indigo-600 px-5 py-2 text-xs font-semibold text-white hover:bg-indigo-500"
              >
                Create Profile
              </button>
            </div>
          </form>
        ) : activeTab === "accounts" ? (
          <AccountsPanel
            profile={activeProfile}
            accounts={accounts}
            onDataChanged={handleDataChanged}
            onError={setErrorBanner}
          />
        ) : (
          <div className="space-y-8">
            <section className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
                  Feeders &amp; Live Controls
                </h2>
              </div>
              <FeederCards
                devices={devices}
                onDataChanged={handleDataChanged}
                onError={setErrorBanner}
              />
            </section>

            <section className="space-y-3">
              <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-400">
                Central Feeding Schedule
              </h2>
              <UnifiedSchedule
                profile={activeProfile}
                devices={devices}
                overview={scheduleOverview}
                onDataChanged={handleDataChanged}
                onError={setErrorBanner}
              />
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
