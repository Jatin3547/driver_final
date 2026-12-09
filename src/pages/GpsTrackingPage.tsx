import { useEffect, useRef, useState } from 'react';
import { useAsyncData } from '@/hooks/useAsyncData';
import { getTripGPSRoute, getVehicleLocations } from '@/services/api/gpsService';
import { getTrips } from '@/services/api/tripService';
import { getVehicles } from '@/services/api/vehicleService';
import { getDrivers } from '@/services/api/driverService';
import { useFleetSocketEvent } from '@/hooks/useFleetSocketEvent';
import { FleetMap } from '@/components/map/FleetMap';
import { NavigationPanel } from '@/components/navigation/NavigationPanel';
import { Card, CardHeader } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { LoadingState, ErrorState } from '@/components/ui/States';
import { timeAgo } from '@/utils/formatDate';
import { USE_MOCK_DATA } from '@/services/config';
import type { VehicleLocation } from '@/types';
import type { Trip } from '@/types/trip';

type RouteStep = { distance: number; name?: string; maneuver?: { instruction?: string; type?: string; modifier?: string } };
type RouteResult = { distance: number; duration: number; geometry?: { coordinates: [number, number][] }; legs?: Array<{ steps?: RouteStep[] }> };

function currentGPSStatus(point: VehicleLocation, trip: Trip | undefined, now: number) {
  if (point.gpsStatus === 'stopped' || (trip && (trip.status !== 'in-progress'
    || (point.source === 'live' ? trip.gpsSource !== point.receiver : trip.gpsSource !== 'simulation')))) return 'stopped';
  if (now - Date.parse(point.timestamp) > point.staleAfterSeconds * 1000) return 'stale';
  return point.source === 'live' ? 'live' : 'simulated';
}

export default function GpsTrackingPage() {
  const { data: initial, status, error, refetch } = useAsyncData(getVehicleLocations, []);
  const { data: trips, refetch: refetchTrips } = useAsyncData(getTrips, []);
  const { data: vehicles } = useAsyncData(getVehicles, []);
  const { data: drivers } = useAsyncData(getDrivers, []);
  const [locations, setLocations] = useState<Record<string, VehicleLocation>>({});
  const [selection, setSelection] = useState<{ vehicle: string; trip?: string }>();
  const [focusRequest, setFocusRequest] = useState(0);
  const [now, setNow] = useState(() => Date.now());
  const [tripChanges, setTripChanges] = useState<Record<string, { trip: Trip; receivedAt: number }>>({});

  useEffect(() => {
    const clock = window.setInterval(() => setNow(Date.now()), 3000);
    const refresh = window.setInterval(() => { refetch(); refetchTrips(); }, 20_000);
    return () => { window.clearInterval(clock); window.clearInterval(refresh); };
  }, [refetch, refetchTrips]);
  useFleetSocketEvent<VehicleLocation>('gps_update', (update) => setLocations((old) =>
    !old[update.vehicleId] || Date.parse(update.timestamp) >= Date.parse(old[update.vehicleId].timestamp)
      ? { ...old, [update.vehicleId]: update } : old));
  useFleetSocketEvent<Trip>('trip_update', (trip) =>
    setTripChanges((old) => ({ ...old, [trip.id]: { trip, receivedAt: Date.now() } })));
  const records = new Map((trips ?? []).map((trip) => [trip.id, trip]));
  for (const { trip, receivedAt } of Object.values(tripChanges)) {
    if (now - receivedAt < 25000) records.set(trip.id, trip);
  }
  const activeTrips = Array.from(records.values()).filter((trip) => trip.status === 'in-progress');
  const firstActiveTripId = activeTrips[0]?.id;
  const firstActiveVehicleId = activeTrips[0]?.vehicleId;
  useEffect(() => {
    if (selection || !firstActiveTripId || !firstActiveVehicleId) return;
    setSelection({ vehicle: firstActiveVehicleId, trip: firstActiveTripId });
  }, [selection, firstActiveTripId, firstActiveVehicleId]);
  const byVehicle = new Map((initial ?? []).map((point) => [point.vehicleId, point]));
  for (const point of Object.values(locations)) {
    const snapshot = byVehicle.get(point.vehicleId);
    if (!snapshot || Date.parse(point.timestamp) > Date.parse(snapshot.timestamp)) byVehicle.set(point.vehicleId, point);
  }
  const points = Array.from(byVehicle.values()).map((point) => ({
    ...point, gpsStatus: currentGPSStatus(point, point.tripId ? records.get(point.tripId) : undefined, now),
  }));
  const selectedPoint = selection ? byVehicle.get(selection.vehicle) : undefined;
  const availableTrips = Array.from(records.values()).filter((trip) => trip.vehicleId === selection?.vehicle)
    .sort((a, b) => b.startTime.localeCompare(a.startTime));
  const routeTrip = selection?.trip ?? availableTrips.find((trip) => trip.status === 'in-progress')?.id
    ?? selectedPoint?.tripId ?? availableTrips[0]?.id;
  const selectedTrip = routeTrip ? records.get(routeTrip) : undefined;
  const latestSelected = selection ? locations[selection.vehicle] : undefined;
  const [resolvedDestination, setResolvedDestination] = useState<[number, number] | undefined>();
  useEffect(() => {
    const stored = selectedTrip?.destinationLat != null && selectedTrip.destinationLng != null
      ? [selectedTrip.destinationLat, selectedTrip.destinationLng] as [number, number]
      : undefined;
    if (stored || !selectedTrip?.endLocation) { setResolvedDestination(stored); return; }
    const controller = new AbortController();
    setResolvedDestination(undefined);
    fetch(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q=${encodeURIComponent(selectedTrip.endLocation)}`, {
      signal: controller.signal, headers: { Accept: 'application/json' },
    }).then((response) => response.ok ? response.json() : []).then((places: Array<{ lat: string; lon: string }>) => {
      const place = places[0];
      if (place) setResolvedDestination([Number(place.lat), Number(place.lon)]);
    }).catch(() => {});
    return () => controller.abort();
  }, [selectedTrip?.id, selectedTrip?.endLocation, selectedTrip?.destinationLat, selectedTrip?.destinationLng]);
  const effectiveDestination = resolvedDestination;
  const { data: history, error: historyError } = useAsyncData(
    () => routeTrip && !USE_MOCK_DATA ? getTripGPSRoute(routeTrip) : Promise.resolve([]),
    [routeTrip, latestSelected?.tripId === routeTrip && latestSelected?.source === 'live' ? latestSelected.timestamp : undefined],
  );
  const route = (history ?? []).filter((point) => point.tripId === routeTrip);
  const [plannedRoute, setPlannedRoute] = useState<[number, number][]>([]);
  const [routeResult, setRouteResult] = useState<RouteResult | undefined>();
  const routeRequestedAt = useRef(0);
  useEffect(() => {
    const point = selectedPoint;
    if (!point || !effectiveDestination || point.gpsStatus === 'stale' || point.gpsStatus === 'stopped') { setPlannedRoute([]); setRouteResult(undefined); return; }
    if (Date.now() - routeRequestedAt.current < 10000) return;
    routeRequestedAt.current = Date.now();
    const controller = new AbortController();
    fetch(`https://router.project-osrm.org/route/v1/driving/${point.lng},${point.lat};${effectiveDestination[1]},${effectiveDestination[0]}?overview=full&geometries=geojson&steps=true&alternatives=true`, { signal: controller.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((payload) => {
        const result = payload?.routes?.[0] as RouteResult | undefined;
        setRouteResult(result);
        setPlannedRoute(result?.geometry?.coordinates?.map(([lng, lat]) => [lat, lng]) ?? []);
      }).catch(() => { setPlannedRoute([]); setRouteResult(undefined); });
    return () => controller.abort();
  }, [selectedPoint?.timestamp, selectedTrip?.id, effectiveDestination?.[0], effectiveDestination?.[1]]);
  const nextStep = routeResult?.legs?.[0]?.steps?.[0];
  const eta = routeResult ? new Date(Date.now() + routeResult.duration * 1000) : undefined;
  const vehicleById = new Map((vehicles ?? []).map((vehicle) => [vehicle.id, vehicle]));
  const driverById = new Map((drivers ?? []).map((driver) => [driver.id, driver]));
  if (!initial && status === 'loading') return <LoadingState label="Loading locations…" />;
  if (!initial && status === 'error') return <ErrorState message={error ?? 'Could not load locations'} onRetry={refetch} />;

  return <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
    {selectedTrip && <div className="xl:col-span-3"><NavigationPanel trip={selectedTrip} location={selectedPoint} vehicle={vehicleById.get(selectedTrip.vehicleId)} driverMode={false} /></div>}
    <Card padded={false} className="p-2 xl:col-span-2">
      <div className="p-3"><CardHeader title="Fleet map" /></div>
      <FleetMap locations={points} vehicles={vehicles ?? []} drivers={drivers ?? []} height="560px"
        selectedVehicleId={selection?.vehicle} route={route} focusRequest={focusRequest}
        destination={effectiveDestination}
        plannedRoute={plannedRoute} />
    </Card>
    <Card>
      <CardHeader title="Navigation" />
      {routeResult ? <div className="mb-4 space-y-2 text-sm">
        <div className="grid grid-cols-2 gap-3"><Info label="Remaining distance" value={`${(routeResult.distance / 1000).toFixed(1)} km`} /><Info label="Estimated arrival" value={eta?.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) ?? '—'} /></div>
        <Info label="Travel time" value={`${Math.round(routeResult.duration / 60)} min · ordinary OSRM estimate`} />
        <Info label="Next maneuver" value={nextStep?.maneuver?.instruction ?? nextStep?.name ?? 'Continue on route'} />
        <p className="text-xs text-text-muted">Traffic information unavailable · no traffic provider configured</p>
      </div> : <p className="mb-4 text-sm text-text-muted">Waiting for a genuine GPS fix and route data.</p>}
      <CardHeader title="Vehicle locations" />
      {activeTrips.length > 0 && <div className="mb-3 space-y-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Ongoing trips</p>
        {activeTrips.map((trip) => {
          const point = byVehicle.get(trip.vehicleId);
          const selected = selection?.trip === trip.id;
          return <button key={trip.id} type="button" className={`w-full rounded border p-2 text-left ${selected ? 'border-primary bg-primary/5' : 'border-border'}`}
            aria-pressed={selected} onClick={() => { setSelection({ vehicle: trip.vehicleId, trip: trip.id }); setFocusRequest((n) => n + 1); }}>
            <div className="flex flex-wrap items-center justify-between gap-1"><strong>{trip.vehiclePlate ?? trip.vehicleCode ?? trip.vehicleId}</strong>
              <Badge label={point ? (point.gpsStatus === 'live' ? 'LIVE GPS' : point.gpsStatus === 'stale' ? 'Stale GPS' : 'GPS status') : 'Waiting for GPS'} tone={point?.gpsStatus === 'live' ? 'success' : 'neutral'} /></div>
            <p className="text-xs text-text-secondary">{trip.driverName ?? trip.driverCode ?? trip.driverId} · {trip.cameraMode === 'droidcam' ? 'DroidCam' : trip.cameraMode === 'webcam' ? 'Webcam' : 'Camera unknown'} · {trip.gpsSource === 'mobile' ? 'Mobile GPS' : trip.gpsSource === 'device' ? 'Laptop GPS' : trip.gpsSource ?? 'GPS not selected'}</p>
            <p className="text-xs text-text-muted">Started {timeAgo(trip.startTime)}{point ? ` · Last fix ${timeAgo(point.timestamp)}` : ' · No accepted location yet'}{trip.endLocation ? ` · → ${trip.endLocation}` : ''}</p>
          </button>;
        })}
      </div>}
      {availableTrips.length > 0 && <div className="mb-3">
        <label htmlFor="gps-trip" className="block text-sm font-medium">Trip route</label>
        <select id="gps-trip" value={routeTrip ?? ''} onChange={(event) => setSelection({ vehicle: selection!.vehicle, trip: event.target.value })}
          className="w-full rounded border border-border bg-surface p-2 text-sm">
          {availableTrips.map((trip) => <option key={trip.id} value={trip.id}>{new Date(trip.startTime).toLocaleString()} · {trip.status}</option>)}
        </select>
        {historyError ? <p role="alert" className="text-xs text-status-danger-text">{historyError}</p>
          : route.length === 0 && <p className="text-xs text-text-muted">No real GPS points recorded for this trip.</p>}
      </div>}
      {points.length === 0 && <p className="text-sm text-text-muted">No vehicle positions yet.</p>}
      <ul className="max-h-[520px] space-y-2 overflow-y-auto">
        {points.map((point) => {
          const vehicle = vehicleById.get(point.vehicleId);
          const driver = point.driverId ? driverById.get(point.driverId) : undefined;
          const trip = point.tripId ? records.get(point.tripId) : undefined;
          const label = point.gpsStatus === 'stopped' ? 'Tracking stopped' : point.gpsStatus === 'live' ? 'LIVE GPS'
            : point.gpsStatus === 'stale' ? 'Stale position' : 'Simulated GPS';
          return <li key={point.vehicleId}>
            <button className="w-full rounded border border-border p-2 text-left" aria-pressed={selection?.vehicle === point.vehicleId}
              onClick={() => {
                if (selection?.vehicle !== point.vehicleId) setSelection({ vehicle: point.vehicleId });
                setFocusRequest((n) => n + 1);
              }}>
              <div className="flex flex-wrap items-center justify-between gap-1"><strong>{vehicle?.plateNumber ?? point.vehicleId}</strong>
                <Badge label={label} tone={point.gpsStatus === 'live' ? 'success' : point.gpsStatus === 'simulated' ? 'info' : 'neutral'} /></div>
              <p className="text-xs text-text-secondary">{driver?.name ?? trip?.driverName ?? 'Unassigned'}{trip ? ` · ${trip.status}` : ''}{point.source === 'simulation' && point.gpsStatus !== 'simulated' ? ' · Simulated' : ''}</p>
              <p className="text-xs text-text-muted">{timeAgo(point.timestamp)}{point.speedKmh != null ? ` · ${point.speedKmh} km/h` : ''}{point.accuracyM != null ? ` · ±${Math.round(point.accuracyM)} m` : ''}</p>
            </button>
          </li>;
        })}
      </ul>
    </Card>
  </div>;
}

function Info({ label, value }: { label: string; value: string }) {
  return <div><p className="text-xs text-text-muted">{label}</p><p className="mt-1 font-medium text-text-primary">{value}</p></div>;
}

