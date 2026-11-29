import { useState } from "react";
import {
  AlertCircle,
  ArrowDownToLine,
  CalendarClock,
  CheckCircle2,
  Clock,
  Edit3,
  Loader2,
  Plus,
  Send,
  Snowflake,
  Trash2,
  Utensils,
} from "lucide-react";
import { api } from "../api";
import type {
  FeederDevice,
  Profile,
  ScheduleEntry,
  ScheduleOverview,
  SchedulePayload,
} from "../types";
import { ScheduleModal } from "./ScheduleModal";

interface UnifiedScheduleProps {
  profile: Profile;
  devices: FeederDevice[];
  overview: ScheduleOverview;
  onDataChanged: (toast?: string) => Promise<void>;
  onError: (msg: string) => void;
}

export function UnifiedSchedule({
  profile,
  devices,
  overview,
  onDataChanged,
  onError,
}: UnifiedScheduleProps) {
  const [filterDeviceId, setFilterDeviceId] = useState<string>("all");
  const [viewMode, setViewMode] = useState<"slots" | "timeline">("slots");
  const [modalOpen, setModalOpen] = useState(false);
  const [editingEntry, setEditingEntry] = useState<ScheduleEntry | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  const filteredEntries =
    filterDeviceId === "all"
      ? overview.entries
      : overview.entries.filter((e) => e.device_id === filterDeviceId);

  const filteredUpcoming =
    filterDeviceId === "all"
      ? overview.upcoming
      : overview.upcoming.filter((o) => o.device_id === filterDeviceId);

  async function handleSaveMeal(payload: SchedulePayload, editingId?: string) {
    if (editingId) {
      await api.updateSchedule(editingId, payload);
      await onDataChanged("Updated meal and synced native feeder schedule.");
    } else {
      await api.createSchedule(profile.id, payload);
      await onDataChanged("Added meal and synced native feeder schedule.");
    }
  }

  async function handleToggle(entry: ScheduleEntry) {
    setBusyAction(entry.id);
    try {
      await api.updateSchedule(entry.id, { enabled: !entry.enabled });
      await onDataChanged(
        `${!entry.enabled ? "Enabled" : "Paused"} "${entry.label}" on ${entry.device_name}.`
      );
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to toggle schedule");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleDelete(entry: ScheduleEntry) {
    if (!window.confirm(`Delete "${entry.label}" (${entry.start_time}) from ${entry.device_name}?`)) {
      return;
    }
    setBusyAction(entry.id);
    try {
      await api.deleteSchedule(entry.id);
      await onDataChanged(`Deleted "${entry.label}" from ${entry.device_name}.`);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to delete schedule");
    } finally {
      setBusyAction(null);
    }
  }

  async function handlePullAll() {
    setBusyAction("pull");
    try {
      const res = await api.pullSchedules(profile.id);
      if (res.errors.length > 0) {
        onError(res.errors.join(" | "));
      }
      await onDataChanged(res.message);
    } catch (err) {
      onError(err instanceof Error ? err.message : "Failed to pull native schedules");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRetryPush(deviceId: string) {
    setBusyAction(`push-${deviceId}`);
    try {
      const res = await api.pushDeviceSchedules(deviceId);
      if (!res.ok) {
        onError(res.message);
      } else {
        await onDataChanged(res.message);
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : "Push failed");
    } finally {
      setBusyAction(null);
    }
  }

  function formatDays(days: string[]) {
    if (days.length === 7) return "Every day";
    if (
      days.length === 5 &&
      ["mon", "tue", "wed", "thu", "fri"].every((d) => days.includes(d))
    ) {
      return "Weekdays";
    }
    if (days.length === 2 && days.includes("sat") && days.includes("sun")) {
      return "Weekends";
    }
    return days.map((d) => d.slice(0, 3).toUpperCase()).join(", ");
  }

  function formatOccurrenceDate(iso: string) {
    try {
      return new Intl.DateTimeFormat("en-US", {
        timeZone: profile.timezone,
        weekday: "short",
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      }).format(new Date(iso));
    } catch {
      return new Date(iso).toLocaleString();
    }
  }

  const nextFeed = overview.next_feed;

  return (
    <div className="space-y-5">
      {/* Next Feed Banner */}
      <div className="rounded-2xl border border-indigo-500/30 bg-gradient-to-r from-indigo-950/50 via-slate-900 to-slate-900 p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-500/20 text-indigo-300">
            <CalendarClock className="h-6 w-6" />
          </div>
          <div>
            <div className="text-xs font-medium uppercase tracking-wider text-indigo-300">
              Next Scheduled Feeding ({profile.timezone})
            </div>
            {nextFeed ? (
              <div className="text-base sm:text-lg font-semibold text-slate-100 mt-0.5">
                {formatOccurrenceDate(nextFeed.scheduled_at)} —{" "}
                <span
                  className={
                    nextFeed.feeder_type === "dry" ? "text-amber-300" : "text-sky-300"
                  }
                >
                  {nextFeed.device_name}
                </span>{" "}
                <span className="text-sm font-normal text-slate-300">
                  (
                  {nextFeed.feeder_type === "dry"
                    ? `${nextFeed.portions} portion${nextFeed.portions === 1 ? "" : "s"}`
                    : `Plate ${nextFeed.plate}, open until ${nextFeed.end_time}`}
                  )
                </span>
              </div>
            ) : (
              <div className="text-sm text-slate-400 mt-0.5">
                No active upcoming meals scheduled yet.
              </div>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={devices.length === 0 || busyAction === "pull"}
            onClick={handlePullAll}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            {busyAction === "pull" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ArrowDownToLine className="h-3.5 w-3.5" />
            )}
            Pull from Feeders
          </button>

          <button
            type="button"
            disabled={devices.length === 0}
            onClick={() => {
              setEditingEntry(null);
              setModalOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            Add Scheduled Meal
          </button>
        </div>
      </div>

      {/* Filter Pills & View Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setFilterDeviceId("all")}
            className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
              filterDeviceId === "all"
                ? "bg-slate-100 text-slate-900"
                : "bg-slate-900 text-slate-300 border border-slate-800 hover:border-slate-700"
            }`}
          >
            All Feeders ({overview.entries.length})
          </button>
          {devices.map((dev) => {
            const count = overview.entries.filter((e) => e.device_id === dev.id).length;
            const active = filterDeviceId === dev.id;
            const isDry = dev.feeder_type === "dry";
            return (
              <button
                key={dev.id}
                type="button"
                onClick={() => setFilterDeviceId(dev.id)}
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? isDry
                      ? "bg-amber-500 text-slate-950 font-semibold"
                      : "bg-sky-500 text-slate-950 font-semibold"
                    : "bg-slate-900 text-slate-300 border border-slate-800 hover:border-slate-700"
                }`}
              >
                {isDry ? <Utensils className="h-3 w-3" /> : <Snowflake className="h-3 w-3" />}
                {dev.name} ({count})
              </button>
            );
          })}
        </div>

        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900 p-1">
          <button
            type="button"
            onClick={() => setViewMode("slots")}
            className={`rounded-lg px-3 py-1 text-xs font-medium ${
              viewMode === "slots" ? "bg-slate-800 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Schedule Slots
          </button>
          <button
            type="button"
            onClick={() => setViewMode("timeline")}
            className={`rounded-lg px-3 py-1 text-xs font-medium ${
              viewMode === "timeline"
                ? "bg-slate-800 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            7-Day Timeline ({filteredUpcoming.length})
          </button>
        </div>
      </div>

      {/* Schedule List or 7-Day Timeline */}
      {viewMode === "slots" ? (
        filteredEntries.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center">
            <Clock className="mx-auto h-8 w-8 text-slate-500 mb-2" />
            <p className="text-sm font-medium text-slate-200">No meal slots in this view</p>
            <p className="text-xs text-slate-400 mt-1">
              Click <strong>Add Scheduled Meal</strong> to create a dry kibble or refrigerated wet
              meal, or <strong>Pull from Feeders</strong> to import device schedules.
            </p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {filteredEntries.map((entry) => {
              const isDry = entry.feeder_type === "dry";
              const busy = busyAction === entry.id;
              return (
                <div
                  key={entry.id}
                  className={`rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-4 transition ${
                    entry.enabled
                      ? "border-slate-800 bg-slate-900/80"
                      : "border-slate-800/60 bg-slate-950/50 opacity-65"
                  }`}
                >
                  <div className="flex items-center gap-4 min-w-0">
                    {/* Time Block */}
                    <div className="w-28 shrink-0">
                      <div className="text-xl font-bold tracking-tight text-slate-100 font-mono">
                        {entry.start_time}
                      </div>
                      {entry.end_time && (
                        <div className="text-xs text-sky-300 font-mono">
                          to {entry.end_time}
                        </div>
                      )}
                    </div>

                    {/* Feeder & Details */}
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-sm text-slate-100">
                          {entry.label}
                        </span>
                        <span
                          className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium ${
                            isDry
                              ? "bg-amber-500/15 text-amber-300 border border-amber-500/30"
                              : "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                          }`}
                        >
                          {isDry ? (
                            <Utensils className="h-3 w-3" />
                          ) : (
                            <Snowflake className="h-3 w-3" />
                          )}
                          {entry.device_name} ({entry.device_model})
                        </span>

                        {isDry ? (
                          <span className="rounded-md bg-slate-800 px-2 py-0.5 text-xs font-medium text-slate-200">
                            {entry.portions} portion{entry.portions === 1 ? "" : "s"}
                          </span>
                        ) : (
                          <span className="rounded-md bg-sky-950 border border-sky-800 px-2 py-0.5 text-xs font-medium text-sky-200">
                            Plate {entry.plate}
                          </span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
                        <span>
                          {isDry
                            ? formatDays(entry.days)
                            : `Polar Window • ${formatDays(entry.days)}`}
                        </span>
                        {entry.sync_state === "synced" ? (
                          <span className="inline-flex items-center gap-1 text-emerald-400">
                            <CheckCircle2 className="h-3 w-3" /> Synced to feeder
                          </span>
                        ) : entry.sync_state === "error" ? (
                          <span className="inline-flex items-center gap-1.5 text-rose-300">
                            <AlertCircle className="h-3.5 w-3.5" />
                            Sync failed: {entry.last_error || "Device unreachable"}
                            <button
                              type="button"
                              onClick={() => handleRetryPush(entry.device_id)}
                              className="underline font-medium hover:text-rose-200 inline-flex items-center gap-1"
                            >
                              <Send className="h-3 w-3" /> Retry Push
                            </button>
                          </span>
                        ) : (
                          <span className="text-amber-300">Pending sync</span>
                        )}
                      </div>
                    </div>
                  </div>

                  {/* Row Controls */}
                  <div className="flex items-center gap-2 ml-auto">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleToggle(entry)}
                      className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                        entry.enabled
                          ? "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/30"
                          : "bg-slate-800 text-slate-400 border border-slate-700 hover:text-slate-200"
                      }`}
                    >
                      {entry.enabled ? "Enabled" : "Paused"}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setEditingEntry(entry);
                        setModalOpen(true);
                      }}
                      className="rounded-lg border border-slate-700 bg-slate-800 p-2 text-slate-200 hover:bg-slate-700"
                      title="Edit or move to another feeder"
                    >
                      <Edit3 className="h-4 w-4" />
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleDelete(entry)}
                      className="rounded-lg border border-rose-900/50 bg-rose-950/30 p-2 text-rose-300 hover:bg-rose-900/50"
                      title="Delete meal"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )
      ) : (
        /* 7-Day Merged Chronological Timeline */
        <div className="space-y-2">
          {filteredUpcoming.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-8 text-center text-xs text-slate-400">
              No upcoming enabled feedings over the next 7 days.
            </div>
          ) : (
            filteredUpcoming.map((occ, idx) => {
              const isDry = occ.feeder_type === "dry";
              return (
                <div
                  key={`${occ.entry_id}-${occ.scheduled_at}-${idx}`}
                  className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3 flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-3">
                    <span
                      className={`h-2.5 w-2.5 rounded-full ${
                        isDry ? "bg-amber-400" : "bg-sky-400"
                      }`}
                    />
                    <span className="text-sm font-medium text-slate-100 w-44">
                      {formatOccurrenceDate(occ.scheduled_at)}
                    </span>
                    <span className="text-sm font-semibold text-slate-200">{occ.label}</span>
                    <span
                      className={`rounded px-2 py-0.5 text-xs ${
                        isDry
                          ? "bg-amber-500/15 text-amber-300"
                          : "bg-sky-500/15 text-sky-300"
                      }`}
                    >
                      {occ.device_name} •{" "}
                      {isDry
                        ? `${occ.portions}p`
                        : `Plate ${occ.plate} (${occ.start_time}–${occ.end_time})`}
                    </span>
                  </div>

                  {occ.conflict_with.length > 0 && (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 border border-amber-500/30 px-2.5 py-0.5 text-[11px] text-amber-300">
                      <AlertCircle className="h-3 w-3" />
                      Overlaps with {occ.conflict_with.join(", ")}
                    </span>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      <ScheduleModal
        open={modalOpen}
        devices={devices}
        existingEntries={overview.entries}
        editingEntry={editingEntry}
        defaultDeviceId={filterDeviceId !== "all" ? filterDeviceId : undefined}
        onClose={() => setModalOpen(false)}
        onSave={handleSaveMeal}
      />
    </div>
  );
}
