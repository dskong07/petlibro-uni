import { useEffect, useState } from "react";
import { Snowflake, Utensils, X } from "lucide-react";
import type { FeederDevice, ScheduleEntry, SchedulePayload } from "../types";

const ALL_DAYS = [
  { id: "mon", label: "Mon" },
  { id: "tue", label: "Tue" },
  { id: "wed", label: "Wed" },
  { id: "thu", label: "Thu" },
  { id: "fri", label: "Fri" },
  { id: "sat", label: "Sat" },
  { id: "sun", label: "Sun" },
];

interface ScheduleModalProps {
  open: boolean;
  devices: FeederDevice[];
  existingEntries: ScheduleEntry[];
  editingEntry: ScheduleEntry | null;
  defaultDeviceId?: string;
  onClose: () => void;
  onSave: (payload: SchedulePayload, editingId?: string) => Promise<void>;
}

export function ScheduleModal({
  open,
  devices,
  existingEntries,
  editingEntry,
  defaultDeviceId,
  onClose,
  onSave,
}: ScheduleModalProps) {
  const [deviceId, setDeviceId] = useState<string>("");
  const [label, setLabel] = useState<string>("");
  const [enabled, setEnabled] = useState<boolean>(true);
  const [startTime, setStartTime] = useState<string>("08:00");
  const [endTime, setEndTime] = useState<string>("08:45");
  const [days, setDays] = useState<string[]>(ALL_DAYS.map((d) => d.id));
  const [portions, setPortions] = useState<number>(2);
  const [plate, setPlate] = useState<number>(1);
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setLocalError(null);
    if (editingEntry) {
      setDeviceId(editingEntry.device_id);
      setLabel(editingEntry.label);
      setEnabled(editingEntry.enabled);
      setStartTime(editingEntry.start_time);
      setEndTime(editingEntry.end_time || "08:45");
      setDays(
        editingEntry.days.length > 0 ? editingEntry.days : ALL_DAYS.map((d) => d.id)
      );
      setPortions(editingEntry.portions ?? 2);
      setPlate(editingEntry.plate ?? 1);
    } else {
      const initialDev =
        devices.find((d) => d.id === defaultDeviceId) ?? devices[0];
      setDeviceId(initialDev?.id ?? "");
      setLabel("");
      setEnabled(true);
      setStartTime("08:00");
      setEndTime("08:45");
      setDays(ALL_DAYS.map((d) => d.id));
      setPortions(2);

      // Pick first unused plate on wet feeder if available
      if (initialDev?.feeder_type === "wet") {
        const usedPlates = new Set(
          existingEntries
            .filter((e) => e.device_id === initialDev.id && e.enabled)
            .map((e) => e.plate)
        );
        const freePlate = [1, 2, 3].find((p) => !usedPlates.has(p)) ?? 1;
        setPlate(freePlate);
      } else {
        setPlate(1);
      }
    }
  }, [open, editingEntry, devices, defaultDeviceId, existingEntries]);

  if (!open) return null;

  const selectedDevice = devices.find((d) => d.id === deviceId) ?? devices[0];
  const isWet = selectedDevice?.feeder_type === "wet";

  const usedPlatesOnDevice = new Set(
    existingEntries
      .filter(
        (e) =>
          e.device_id === selectedDevice?.id &&
          e.enabled &&
          e.id !== editingEntry?.id
      )
      .map((e) => e.plate)
  );

  function toggleDay(dayId: string) {
    setDays((prev) =>
      prev.includes(dayId) ? prev.filter((d) => d !== dayId) : [...prev, dayId]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!selectedDevice) return;
    setLocalError(null);

    if (days.length === 0) {
      setLocalError("Select at least one weekday for this meal schedule.");
      return;
    }
    if (isWet && startTime >= endTime) {
      setLocalError("Lid close end time must be later than lid open start time.");
      return;
    }

    setSubmitting(true);
    try {
      const payload: SchedulePayload = isWet
        ? {
            device_id: selectedDevice.id,
            label: label.trim() || `Plate ${plate}`,
            enabled,
            start_time: startTime,
            end_time: endTime,
            days,
            portions: null,
            plate,
          }
        : {
            device_id: selectedDevice.id,
            label: label.trim() || "Dry Meal",
            enabled,
            start_time: startTime,
            end_time: null,
            days,
            portions,
            plate: null,
          };

      await onSave(payload, editingEntry?.id);
      onClose();
    } catch (err) {
      setLocalError(err instanceof Error ? err.message : "Failed to save schedule");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="w-full max-w-lg rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-5">
        <div className="flex items-center justify-between">
          <h3 className="text-lg font-semibold text-slate-100">
            {editingEntry ? "Edit Scheduled Meal" : "Add Scheduled Meal"}
          </h3>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {localError && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-950/50 px-3.5 py-2.5 text-xs text-rose-200">
            {localError}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          {/* Feeder Selection */}
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">
              Target Feeder
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              {devices.map((dev) => {
                const active = dev.id === selectedDevice?.id;
                const dry = dev.feeder_type === "dry";
                return (
                  <button
                    key={dev.id}
                    type="button"
                    onClick={() => setDeviceId(dev.id)}
                    className={`flex items-center gap-2.5 rounded-xl border p-3 text-left transition ${
                      active
                        ? dry
                          ? "border-amber-500 bg-amber-500/15 text-amber-100"
                          : "border-sky-500 bg-sky-500/15 text-sky-100"
                        : "border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    {dry ? (
                      <Utensils className="h-4 w-4 shrink-0 text-amber-400" />
                    ) : (
                      <Snowflake className="h-4 w-4 shrink-0 text-sky-400" />
                    )}
                    <div className="min-w-0">
                      <div className="truncate text-xs font-semibold">{dev.name}</div>
                      <div className="text-[11px] text-slate-400">
                        {dev.model} • {dry ? "Dry Portions" : "Refrigerated Plates"}
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Label */}
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1">
              Meal Label
            </label>
            <input
              type="text"
              placeholder={isWet ? "e.g. Morning Pate" : "e.g. Morning Crunch"}
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          {/* Dynamic Time & Feeder-Specific Controls */}
          {isWet ? (
            <>
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1.5">
                  Polar Bowl Plate (1–3)
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {[1, 2, 3].map((p) => {
                    const inUse = usedPlatesOnDevice.has(p);
                    const chosen = plate === p;
                    return (
                      <button
                        key={p}
                        type="button"
                        onClick={() => setPlate(p)}
                        className={`rounded-xl border py-2.5 px-3 text-xs font-semibold transition ${
                          chosen
                            ? "border-sky-500 bg-sky-500/20 text-sky-200"
                            : "border-slate-800 bg-slate-950 text-slate-300 hover:border-slate-700"
                        }`}
                      >
                        Plate {p}
                        {inUse && (
                          <span className="block text-[10px] font-normal text-rose-400">
                            Already scheduled
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Lid Opens At
                  </label>
                  <input
                    type="time"
                    required
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Lid Closes At
                  </label>
                  <input
                    type="time"
                    required
                    value={endTime}
                    onChange={(e) => setEndTime(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
              </div>
            </>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Dispense Time
                  </label>
                  <input
                    type="time"
                    required
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-300 mb-1">
                    Portions (1–50)
                  </label>
                  <input
                    type="number"
                    min={1}
                    max={50}
                    required
                    value={portions}
                    onChange={(e) =>
                      setPortions(Math.max(1, Math.min(50, Number(e.target.value) || 1)))
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
              </div>
            </>
          )}

          {/* Scheduled Day(s) */}
          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-medium text-slate-300">
                {isWet ? "Scheduled Day(s)" : "Repeat Days"}
              </label>
              <div className="flex gap-2 text-[11px]">
                <button
                  type="button"
                  onClick={() => setDays(ALL_DAYS.map((d) => d.id))}
                  className={isWet ? "text-sky-400 hover:underline" : "text-amber-400 hover:underline"}
                >
                  Every day
                </button>
                <button
                  type="button"
                  onClick={() => setDays(["mon", "tue", "wed", "thu", "fri"])}
                  className="text-slate-400 hover:text-slate-200"
                >
                  Weekdays
                </button>
                <button
                  type="button"
                  onClick={() => setDays(["sat", "sun"])}
                  className="text-slate-400 hover:text-slate-200"
                >
                  Weekends
                </button>
              </div>
            </div>
            <div className="grid grid-cols-7 gap-1.5">
              {ALL_DAYS.map((d) => {
                const active = days.includes(d.id);
                return (
                  <button
                    key={d.id}
                    type="button"
                    onClick={() => toggleDay(d.id)}
                    className={`rounded-lg border py-2 text-xs font-medium transition ${
                      active
                        ? isWet
                          ? "border-sky-500 bg-sky-500/20 text-sky-200"
                          : "border-amber-500 bg-amber-500/20 text-amber-200"
                        : "border-slate-800 bg-slate-950 text-slate-400 hover:border-slate-700"
                    }`}
                  >
                    {d.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Enabled Checkbox */}
          <label className="flex items-center gap-2.5 pt-1 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-indigo-600"
            />
            <span className="text-xs text-slate-200">
              Enable this meal slot and sync immediately to {selectedDevice?.name}
            </span>
          </label>

          <div className="flex justify-end gap-2 pt-3 border-t border-slate-800">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-lg bg-indigo-600 px-5 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
            >
              {submitting ? "Syncing to Feeder..." : "Save & Sync Schedule"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
