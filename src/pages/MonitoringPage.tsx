import { useState, useEffect, useRef } from 'react';
import { useAsyncData } from '@/hooks/useAsyncData';
import { getMonitoringStatuses, getMonitoringEvents, getAiStatus, getBrowserCameraSessions, type BrowserCameraSession } from '@/services/api/monitoringService';
import { getDrivers } from '@/services/api/driverService';
import { getVehicles } from '@/services/api/vehicleService';
import { useFleetSocketEvent } from '@/hooks/useFleetSocketEvent';
import { MonitoringStatusGrid } from '@/components/monitoring/MonitoringStatusGrid';
import { EventTimeline } from '@/components/monitoring/EventTimeline';
import { LoadingState, ErrorState } from '@/components/ui/States';
import { Card, CardHeader } from '@/components/ui/Card';
import { Camera, Radio, VolumeX } from 'lucide-react';
import { stopContinuousAlarm } from '@/utils/audioAlert';
import { formatDateTime } from '@/utils/formatDate';
import type { DriverMonitoringStatus, MonitoringEvent } from '@/types';

export default function MonitoringPage() {
  const { data: initialStatuses, status, error, refetch } = useAsyncData(() => getMonitoringStatuses(), []);
  const { data: initialEvents } = useAsyncData(() => getMonitoringEvents(), []);
  const { data: drivers } = useAsyncData(() => getDrivers(), []);
  const { data: vehicles } = useAsyncData(() => getVehicles(), []);
  const { data: aiStatus } = useAsyncData(() => getAiStatus(), []);
  const { data: browserSessions, refetch: refreshBrowserSessions } = useAsyncData(() => getBrowserCameraSessions(), []);

  const [liveStatuses, setLiveStatuses] = useState<DriverMonitoringStatus[] | null>(null);
  const [liveEvents, setLiveEvents] = useState<MonitoringEvent[] | null>(null);
  const [incidentNotice, setIncidentNotice] = useState<{ id: string; driverId?: string; vehicleId?: string; type?: string; severity?: string; timestamp?: string; cameraSource?: string; evidenceSource?: string } | null>(null);
  const seenIncidentIds = useRef(new Set<string>());
  useEffect(() => {
    return () => {
      stopContinuousAlarm();
    };
  }, []);

  useEffect(() => {
    const timer = window.setInterval(refreshBrowserSessions, 5000);
    return () => window.clearInterval(timer);
  }, [refreshBrowserSessions]);

  const statuses = liveStatuses ?? initialStatuses ?? [];
  const events = liveEvents ?? initialEvents ?? [];

  useFleetSocketEvent<DriverMonitoringStatus>('monitoring_update', (update) => {
    setLiveStatuses((prev) => {
      const base = prev ?? initialStatuses ?? [];
      const exists = base.some((s) => s.driverId === update.driverId);
      const updated = exists
        ? base.map((s) => (s.driverId === update.driverId ? update : s))
        : [...base, update];
      return updated.sort((a, b) => {
        const aLive = a.driverId === 'DRV-001' || a.source === 'live' || a.source === 'browser_live';
        const bLive = b.driverId === 'DRV-001' || b.source === 'live' || b.source === 'browser_live';
        if (aLive && !bLive) return -1;
        if (!aLive && bLive) return 1;
        return a.driverId.localeCompare(b.driverId);
      });
    });
  });

  useFleetSocketEvent<MonitoringEvent>('safety_event', (event) => {
    setLiveEvents((prev) => {
      const base = prev ?? initialEvents ?? [];
      if (base.some((e) => e.id === event.id)) return base;
      return [event, ...base].slice(0, 50);
    });

  });

  useFleetSocketEvent<{ id: string; driverId?: string; vehicleId?: string; type?: string; severity?: string; timestamp?: string; cameraSource?: string; evidenceSource?: string }>('incident_created', (incident) => {
    if (!incident.id || seenIncidentIds.current.has(incident.id)) return;
    seenIncidentIds.current.add(incident.id);
    setIncidentNotice(incident);
    window.setTimeout(() => setIncidentNotice((current) => current?.id === incident.id ? null : current), 9000);
  });

  if (status === 'loading') return <LoadingState label="Connecting to monitoring feeds…" />;
  if (status === 'error') return <ErrorState message={error ?? 'Unknown error'} onRetry={refetch} />;

  const isServerLive = aiStatus?.activeSource === 'live';
  const isBrowserLive = aiStatus?.activeSource === 'browser_live';
  const isUnavailable = aiStatus?.activeSource === 'unavailable';

  return (
    <div className="space-y-6">
      {incidentNotice && <div role="status" className="fixed right-5 top-5 z-50 w-[min(24rem,calc(100vw-2rem))] rounded-lg border border-status-danger-border bg-surface p-4 shadow-xl">
        <p className="text-xs font-semibold uppercase tracking-wide text-status-danger-text">New driver safety incident</p>
        <p className="mt-1 text-sm font-semibold text-text-primary">{incidentNotice.type?.replaceAll('_', ' ') ?? 'Safety event'} · {incidentNotice.severity ?? 'unknown'}</p>
        <p className="mt-1 text-xs text-text-muted">Driver {incidentNotice.driverId ?? '—'} · Vehicle {incidentNotice.vehicleId ?? '—'} · {incidentNotice.cameraSource ?? 'camera unavailable'} · {incidentNotice.timestamp ? formatDateTime(incidentNotice.timestamp) : 'just now'}</p>
        <p className="mt-2 text-[11px] text-text-muted">Visual notification only. Driver audio is handled by the driver/Android client.</p>
        <button type="button" className="mt-3 text-xs font-medium text-brand-blue" onClick={() => setIncidentNotice(null)}>Dismiss</button>
      </div>}
      {/* Top Banner: Diagnostics & Audio Warning Controls */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-surface border border-border rounded-lg p-3">
        <div
          className={`flex items-center gap-2 text-xs rounded-md px-3 py-1.5 ${
            (isServerLive || isBrowserLive)
              ? 'bg-status-success-bg border border-status-success-border text-status-success-text'
            : isUnavailable
              ? 'bg-status-danger-bg border border-status-danger-border text-status-danger-text'
              : 'bg-status-info-bg border border-status-info-border text-status-info-text'
          }`}
        >
          {(isServerLive || isBrowserLive) ? <Radio size={14} /> : <Camera size={14} />}
          {(isServerLive || isBrowserLive) ? (
            <span>
              <strong>LIVE AI ACTIVE</strong> — {isBrowserLive ? 'driver browser camera inference' : `server camera #${aiStatus?.cameraIndex}`}
            </span>
          ) : isUnavailable ? (
            <span><strong>LIVE AI UNAVAILABLE</strong> — {aiStatus?.error ?? 'Camera or vision dependencies are unavailable.'}</span>
          ) : (
            <span>
              <strong>DEMO / SIMULATION MODE</strong> — Deterministic AI metrics active
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          <span className="text-xs px-2.5 py-1.5 rounded border border-border bg-surface-inset text-text-muted flex items-center gap-1.5">
            <VolumeX size={13} /> Manager audio disabled · driver/Android only
          </span>
        </div>
      </div>

      <BrowserCameraSessionsCard sessions={browserSessions ?? []} />

      <MonitoringStatusGrid statuses={statuses} drivers={drivers ?? []} vehicles={vehicles ?? []} />

      <EventTimeline events={events} drivers={drivers ?? []} vehicles={vehicles ?? []} />
    </div>
  );
}

function BrowserCameraSessionsCard({ sessions }: { sessions: BrowserCameraSession[] }) {
  return (
    <Card>
      <CardHeader
        title="Driver browser camera sessions"
        action={<span className="rounded-full bg-surface-inset px-2.5 py-1 text-xs text-text-muted">{sessions.length} active</span>}
      />
      {sessions.length === 0 ? (
        <p className="text-sm text-text-muted">No driver browser camera sessions are active.</p>
      ) : (
        <ul className="grid gap-3 md:grid-cols-2">
          {sessions.map((session) => (
            <li key={session.driverId} className="flex items-center justify-between gap-3 rounded-md border border-border p-3">
              <div className="min-w-0">
                <p className="text-sm font-medium text-text-primary">{session.driverId} <span className="text-text-muted">· {session.vehicleId}</span></p>
                <p className="mt-1 text-xs text-text-muted">{session.lastFrameAt ? `Last AI frame ${formatDateTime(session.lastFrameAt)}` : `Started ${formatDateTime(session.startedAt)}`}</p>
              </div>
              <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-medium ${session.status === 'active' && session.aiHealth === 'healthy' ? 'bg-status-success-bg text-status-success-text' : 'bg-status-warning-bg text-status-warning-text'}`}>
                {session.status === 'active' ? session.aiHealth : 'Connecting'}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
