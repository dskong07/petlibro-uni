import { useState } from "react";
import {
  AlertTriangle,
  Cpu,
  DoorClosed,
  DoorOpen,
  Loader2,
  Power,
  RefreshCw,
  RotateCw,
  Settings2,
  Snowflake,
  Utensils,
} from "lucide-react";
import { api } from "../api";
import type { FeederDevice, RawDpsResponse } from "../types";

interface FeederCardsProps {
  devices: FeederDevice[];
  onDataChanged: (toast?: string) => Promise<void>;
  onError: (msg: string) => void;
}

export function FeederCards({ devices, onDataChanged, onError }: FeederCardsProps) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [customPortions, setCustomPortions] = useState<Record<string, number>>({});
  const [selectedWetPlate, setSelectedWetPlate] = useState<Record<string, number>>({});
  const [editingHostId, setEditingHostId] = useState<string | null>(null);
  const [hostDraft, setHostDraft] = useState("");

  // Raw DP Inspector drawer state (PLAF103)
  const [inspectorData, setInspectorData] = useState<RawDpsResponse | null>(null);
  const [dpDraft, setDpDraft] = useState<Record<string, number>>({});

  async function withBusy(deviceId: string, fn: () => Promise<void>) {
    setBusyId(deviceId);
    try {
      await fn();
    } catch (err) {
      onError(err instanceof Error ? err.message : "Device command failed");
    } finally {
      setBusyId(null);
    }
  }

  async function openDpInspector(dev: FeederDevice) {
    await withBusy(dev.id, async () => {
      const data = await api.getRawDps(dev.id);
      setInspectorData(data);
      setDpDraft({ ...data.dp_map });
    });
  }

  async function saveDpOverrides() {
    if (!inspectorData) return;
    const devId = inspectorData.device_id;
    await withBusy(devId, async () => {
      await api.updateDevice(devId, { dp_map: dpDraft });
      setInspectorData(null);
      await onDataChanged("Saved Tuya DP mapping overrides.");
    });
  }

  if (devices.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-8 text-center">
        <Utensils className="mx-auto h-8 w-8 text-slate-500 mb-2" />
        <h3 className="text-sm font-semibold text-slate-200">No Feeders Linked Yet</h3>
        <p className="text-xs text-slate-400 mt-1 max-w-md mx-auto">
          Open the <strong>Accounts &amp; Profile</strong> tab to connect your PetLibro Lite
          (PLAF103) and PetLibro (PLAF109 Polar) accounts.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        {devices.map((dev) => {
          const isDry = dev.feeder_type === "dry";
          const isLite = dev.provider === "petlibro_lite";
          const busy = busyId === dev.id;
          const st = dev.last_state || {};

          return (
            <div
              key={dev.id}
              className={`rounded-2xl border p-5 space-y-4 transition ${
                isDry
                  ? "border-amber-500/25 bg-gradient-to-b from-amber-950/15 to-slate-900/70"
                  : "border-sky-500/25 bg-gradient-to-b from-sky-950/15 to-slate-900/70"
              }`}
            >
              {/* Header */}
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span
                      className={`inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-semibold ${
                        isDry
                          ? "bg-amber-500/20 text-amber-300"
                          : "bg-sky-500/20 text-sky-300"
                      }`}
                    >
                      {isDry ? <Utensils className="h-3 w-3" /> : <Snowflake className="h-3 w-3" />}
                      {dev.model} • {isDry ? "Dry Granary" : "Polar Wet"}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${
                        dev.online
                          ? "bg-emerald-500/15 text-emerald-300"
                          : "bg-slate-800 text-slate-400"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 rounded-full ${
                          dev.online ? "bg-emerald-400" : "bg-slate-500"
                        }`}
                      />
                      {dev.online ? "Online" : "Offline"}
                    </span>
                  </div>
                  <h3 className="text-lg font-semibold text-slate-100 mt-1">{dev.name}</h3>
                  <p className="text-xs text-slate-400">
                    {isLite
                      ? `PetLibro Lite (LAN ${dev.connection_meta.host || "IP not set"})`
                      : `PetLibro Cloud (SN: ${dev.external_id})`}
                  </p>
                </div>

                <div className="flex items-center gap-1.5">
                  {isLite && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setEditingHostId(editingHostId === dev.id ? null : dev.id);
                        setHostDraft(String(dev.connection_meta.host || ""));
                      }}
                      className="rounded-lg border border-slate-700 bg-slate-800/80 p-2 text-slate-300 hover:bg-slate-700"
                      title="Configure LAN IP"
                    >
                      <Settings2 className="h-4 w-4" />
                    </button>
                  )}
                  {isLite && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => openDpInspector(dev)}
                      className="rounded-lg border border-slate-700 bg-slate-800/80 p-2 text-amber-300 hover:bg-slate-700"
                      title="Inspect raw Tuya DPs & customize PLAF103 DP IDs"
                    >
                      <Cpu className="h-4 w-4" />
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      withBusy(dev.id, async () => {
                        await api.refreshDevice(dev.id);
                        await onDataChanged();
                      })
                    }
                    className="rounded-lg border border-slate-700 bg-slate-800/80 p-2 text-slate-300 hover:bg-slate-700 disabled:opacity-50"
                    title="Refresh telemetry"
                  >
                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <RefreshCw className="h-4 w-4" />
                    )}
                  </button>
                </div>
              </div>

              {/* Inline LAN IP Editor for Lite */}
              {editingHostId === dev.id && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    withBusy(dev.id, async () => {
                      await api.updateDevice(dev.id, { host: hostDraft });
                      setEditingHostId(null);
                      await onDataChanged(`Updated LAN IP for ${dev.name}.`);
                    });
                  }}
                  className="flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-950 p-2.5"
                >
                  <input
                    type="text"
                    required
                    placeholder="Feeder LAN IP (e.g. 192.168.1.50)"
                    value={hostDraft}
                    onChange={(e) => setHostDraft(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                  />
                  <button
                    type="submit"
                    className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500"
                  >
                    Save IP
                  </button>
                </form>
              )}

              {/* Telemetry Chips */}
              {isDry ? (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Food Level
                    </div>
                    <div
                      className={`text-sm font-semibold mt-0.5 capitalize ${
                        st.food_level === "low" || st.food_level === "empty"
                          ? "text-rose-300"
                          : "text-slate-100"
                      }`}
                    >
                      {st.food_level || "Unknown"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Portions Today
                    </div>
                    <div className="text-sm font-semibold text-slate-100 mt-0.5">
                      {st.portions_today ?? "—"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Status
                    </div>
                    <div className="text-sm font-semibold text-slate-100 mt-0.5 capitalize">
                      {st.warning && st.warning !== "ok" ? (
                        <span className="inline-flex items-center gap-1 text-rose-300">
                          <AlertTriangle className="h-3.5 w-3.5" />
                          {st.warning}
                        </span>
                      ) : (
                        st.device_state || "Standby"
                      )}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="grid grid-cols-3 gap-2.5">
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Chamber Temp
                    </div>
                    <div className="text-sm font-semibold text-sky-300 mt-0.5">
                      {st.temperature_f != null
                        ? `${st.temperature_f}°F (${st.temperature_c?.toFixed(1)}°C)`
                        : "—"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Active Bowl
                    </div>
                    <div className="text-sm font-semibold text-slate-100 mt-0.5">
                      Plate {st.plate_position ?? 1} of 3
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
                    <div className="text-[11px] uppercase tracking-wider text-slate-400">
                      Lid State
                    </div>
                    <div className="text-sm font-semibold mt-0.5">
                      {st.door_blocked ? (
                        <span className="text-rose-300">Door Blocked</span>
                      ) : st.manual_feed_active ? (
                        <span className="text-emerald-300">Open (Feeding)</span>
                      ) : (
                        <span className="text-slate-200">Closed / Chilled</span>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Quick Manual Actions */}
              {isDry ? (
                <div className="space-y-2.5 pt-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs text-slate-400 mr-1">Feed now:</span>
                      {[1, 2, 3].map((p) => (
                        <button
                          key={p}
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            withBusy(dev.id, async () => {
                              const res = await api.manualFeed(dev.id, { portions: p });
                              await onDataChanged(res.message);
                            })
                          }
                          className="rounded-lg bg-amber-600/90 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
                        >
                          {p}p
                        </button>
                      ))}
                      <div className="inline-flex items-center rounded-lg border border-slate-700 bg-slate-950 overflow-hidden">
                        <input
                          type="number"
                          min={1}
                          max={50}
                          value={customPortions[dev.id] ?? 4}
                          onChange={(e) =>
                            setCustomPortions((prev) => ({
                              ...prev,
                              [dev.id]: Math.max(1, Math.min(50, Number(e.target.value) || 1)),
                            }))
                          }
                          className="w-12 bg-transparent px-2 py-1.5 text-xs text-center text-slate-100 focus:outline-none"
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            withBusy(dev.id, async () => {
                              const p = customPortions[dev.id] ?? 4;
                              const res = await api.manualFeed(dev.id, { portions: p });
                              await onDataChanged(res.message);
                            })
                          }
                          className="border-l border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-slate-700 disabled:opacity-50"
                        >
                          Feed
                        </button>
                      </div>
                    </div>

                    {isLite && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          withBusy(dev.id, async () => {
                            const nextOn = st.master_on === false;
                            const res = await api.setMasterSwitch(dev.id, nextOn);
                            await onDataChanged(res.message);
                          })
                        }
                        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium ${
                          st.master_on !== false
                            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                            : "border-slate-700 bg-slate-800 text-slate-400"
                        }`}
                        title="Toggle hardware master switch (DP 101)"
                      >
                        <Power className="h-3.5 w-3.5" />
                        {st.master_on !== false ? "Master ON" : "Master OFF"}
                      </button>
                    )}
                  </div>
                </div>
              ) : (
                <div className="space-y-2.5 pt-1">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <select
                        value={selectedWetPlate[dev.id] ?? st.plate_position ?? 1}
                        onChange={(e) =>
                          setSelectedWetPlate((prev) => ({
                            ...prev,
                            [dev.id]: Number(e.target.value),
                          }))
                        }
                        className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                      >
                        <option value={1}>Plate 1</option>
                        <option value={2}>Plate 2</option>
                        <option value={3}>Plate 3</option>
                      </select>

                      <button
                        type="button"
                        disabled={busy}
                        onClick={() =>
                          withBusy(dev.id, async () => {
                            const plate = selectedWetPlate[dev.id] ?? st.plate_position ?? 1;
                            const res = await api.manualFeed(dev.id, { plate });
                            await onDataChanged(res.message);
                          })
                        }
                        className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                      >
                        <DoorOpen className="h-3.5 w-3.5" />
                        Open Lid Now
                      </button>

                      {st.manual_feed_active && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() =>
                            withBusy(dev.id, async () => {
                              const res = await api.stopFeed(dev.id);
                              await onDataChanged(res.message);
                            })
                          }
                          className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-50"
                        >
                          <DoorClosed className="h-3.5 w-3.5" />
                          Close Lid
                        </button>
                      )}
                    </div>

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        withBusy(dev.id, async () => {
                          const target = selectedWetPlate[dev.id];
                          const res = await api.rotatePlate(dev.id, target);
                          await onDataChanged(res.message);
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
                      title="Rotate refrigerated carousel to selected plate"
                    >
                      <RotateCw className="h-3.5 w-3.5 text-sky-400" />
                      Rotate Bowl
                    </button>
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Raw Tuya DP Inspector Modal for PLAF103 */}
      {inspectorData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
          <div className="w-full max-w-2xl rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl space-y-4 max-h-[90vh] overflow-y-auto">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-semibold text-slate-100">
                  PLAF103 / Tuya LAN Raw DP Inspector
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Device <code className="text-amber-300">{inspectorData.external_id}</code> at{" "}
                  <code className="text-slate-300">{inspectorData.host}</code>. Verify live DP
                  values and override any DP ID if your PLAF103 firmware differs from defaults.
                </p>
              </div>
              <button
                type="button"
                onClick={() => setInspectorData(null)}
                className="text-sm text-slate-400 hover:text-slate-200"
              >
                Close
              </button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  Live LAN Data Points (DPs)
                </h4>
                <pre className="rounded-xl border border-slate-800 bg-slate-950 p-3 text-xs text-amber-200 overflow-x-auto max-h-72">
                  {JSON.stringify(inspectorData.raw_dps, null, 2)}
                </pre>
              </div>

              <div className="space-y-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
                  DP Mapping Overrides
                </h4>
                <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950 p-3">
                  {Object.entries(dpDraft).map(([key, val]) => (
                    <div key={key} className="flex items-center justify-between gap-2">
                      <label className="text-xs text-slate-300 font-mono">{key}</label>
                      <input
                        type="number"
                        min={1}
                        value={val}
                        onChange={(e) =>
                          setDpDraft((prev) => ({
                            ...prev,
                            [key]: Number(e.target.value) || val,
                          }))
                        }
                        className="w-20 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-right text-slate-100"
                      />
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setInspectorData(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={saveDpOverrides}
                className="rounded-lg bg-amber-600 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-500"
              >
                Save DP Mapping
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
