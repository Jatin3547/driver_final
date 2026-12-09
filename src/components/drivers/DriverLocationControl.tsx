import { useCallback, useEffect, useState } from 'react';
import { Card, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { gpsDefaults, useTripGeolocation } from '@/hooks/useTripGeolocation';
import { getDriverGPSConfig, issueMobilePair, updateMyGPSLocation } from '@/services/api/gpsService';
import { endMyTrip, startMyTrip } from '@/services/api/tripService';
import { USE_MOCK_DATA } from '@/services/config';
import type { DriverGPSUpdate, VehicleLocation } from '@/types';
import type { Trip, TripCameraMode } from '@/types/trip';

type Place = { display_name: string; lat: string; lon: string };
function isAuthorizedCameraIpv4(value: string) {
  const parts = value.split('.').map(Number);
  if (parts.length !== 4 || !parts.every((part) => Number.isInteger(part) && part >= 0 && part <= 255)) return false;
  const [a, b] = parts;
  const privateNetwork = a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254);
  const trustedTailscaleHosts = (import.meta.env.VITE_TRUSTED_CAMERA_HOSTS || '').split(',').map((item: string) => item.trim()).filter(Boolean);
  const tailscale = a === 100 && b >= 64 && b <= 127;
  return privateNetwork || (tailscale && trustedTailscaleHosts.includes(value));
}

export function DriverLocationControl({ activeTrip, vehicleId, location, onLocation, onTripChanged, onTripStarted }: {
  activeTrip?: Trip; vehicleId?: string; location?: VehicleLocation;
  onLocation: (location: VehicleLocation) => void; onTripChanged: () => void; onTripStarted?: (trip: Trip) => void;
}) {
  const [cameraMode, setCameraMode] = useState<TripCameraMode>('webcam');
  const [destination, setDestination] = useState('');
  const [places, setPlaces] = useState<Place[]>([]);
  const [selectedPlace, setSelectedPlace] = useState<Place>();
  const [ip, setIp] = useState(''); const [port, setPort] = useState('4747');
  const [busy, setBusy] = useState<string | null>(null); const [problem, setProblem] = useState('');
  const [link, setLink] = useState<{ url: string; until: number }>();
  const [now, setNow] = useState(() => Date.now()); const [config, setConfig] = useState(gpsDefaults); const [retry, setRetry] = useState(0);
  const trip = activeTrip;

  useEffect(() => { if (!USE_MOCK_DATA) void getDriverGPSConfig().then(setConfig).catch(() => {}); const id = window.setInterval(() => setNow(Date.now()), 3000); return () => window.clearInterval(id); }, []);
  useEffect(() => { if (trip) { setDestination(trip.endLocation ?? ''); setCameraMode(trip.cameraMode ?? 'webcam'); } }, [trip]);
  useEffect(() => {
    if (trip || destination.trim().length < 3 || selectedPlace?.display_name === destination) { setPlaces([]); return; }
    const controller = new AbortController(); const timer = window.setTimeout(() => {
      fetch(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=5&q=${encodeURIComponent(destination.trim())}`, { signal: controller.signal, headers: { Accept: 'application/json' } })
        .then((response) => response.ok ? response.json() as Promise<Place[]> : []).then(setPlaces).catch(() => {});
    }, 450); return () => { controller.abort(); window.clearTimeout(timer); };
  }, [destination, selectedPlace?.display_name, trip]);

  const send = useCallback((fix: DriverGPSUpdate) => trip ? updateMyGPSLocation(fix, trip.id) : Promise.reject(new Error('No active trip.')), [trip]);
  const device = useTripGeolocation(trip?.gpsSource === 'device' && !busy ? `${trip.id}:${retry}` : null, config, send);
  useEffect(() => { if (device?.location) onLocation(device.location); }, [device?.location, onLocation]);

  const pair = async (tripId: string) => {
    const origin = new URL(import.meta.env.VITE_MOBILE_GPS_ORIGIN || window.location.origin);
    if (origin.protocol !== 'https:' || /^(localhost|127\.|\[?::1\]?$)/i.test(origin.hostname)) throw new Error('Open FleetGuard at its trusted HTTPS network address to connect a phone.');
    const invitation = await issueMobilePair(tripId); const address = new URL('/mobile-gps', origin); address.hash = new URLSearchParams({ code: invitation.code }).toString();
    setLink({ url: address.href, until: Date.now() + invitation.expiresInSeconds * 1000 });
  };
  const run = async (action: string, work: () => Promise<void>) => { if (busy) return; setBusy(action); setProblem(''); try { await work(); } catch (cause) { setProblem(cause instanceof Error ? cause.message : 'Could not update trip.'); } finally { setBusy(null); onTripChanged(); } };
  const start = async () => {
    if (!vehicleId) throw new Error('An assigned vehicle is required.'); if (!destination.trim()) throw new Error('Enter a destination before starting the trip.');
    let numericPort: number | undefined;
    if (cameraMode === 'droidcam') { if (!isAuthorizedCameraIpv4(ip.trim())) throw new Error('Use an authorized private-network or trusted Tailscale IP address shown by DroidCam.'); numericPort = Number(port); if (!Number.isInteger(numericPort) || numericPort < 1 || numericPort > 65535) throw new Error('Enter a valid DroidCam port.'); }
    const started = await startMyTrip({ endLocation: destination.trim(), destinationLat: selectedPlace ? Number(selectedPlace.lat) : undefined, destinationLng: selectedPlace ? Number(selectedPlace.lon) : undefined, cameraMode, cameraHost: cameraMode === 'droidcam' ? ip.trim() : undefined, cameraPort: numericPort });
    onTripStarted?.(started); if (cameraMode === 'droidcam') await pair(started.id);
  };
  const recent = !!trip && !!location && location.tripId === trip.id && now - Date.parse(location.timestamp) <= location.staleAfterSeconds * 1000;
  const live = recent && location?.source === 'live' && location.receiver === trip?.gpsSource;
  const status = trip?.gpsSource === 'mobile' ? (live ? 'Connected · LIVE GPS' : location ? 'GPS disconnected' : 'Waiting for phone GPS') : trip?.gpsSource === 'device' ? (live && device?.status === 'Connected' ? 'Connected · LIVE GPS' : device?.status ?? 'Connecting') : 'Not active';

  return <Card><CardHeader title="Trip setup" />{!trip ? <div className="space-y-3">
    <label className="block text-sm font-medium" htmlFor="trip-destination">Destination</label>
    <input id="trip-destination" value={destination} onChange={(e) => { setDestination(e.target.value); setSelectedPlace(undefined); }} placeholder="Search destination" className="w-full rounded border border-border bg-surface p-2 text-sm" />
    {places.length > 0 && <div className="rounded border border-border bg-surface">{places.map((place) => <button type="button" key={`${place.lat}:${place.lon}`} className="block w-full border-b border-border p-2 text-left text-xs last:border-0 hover:bg-surface-inset" onClick={() => { setSelectedPlace(place); setDestination(place.display_name); setPlaces([]); }}>{place.display_name}</button>)}</div>}
    <label className="block text-sm font-medium" htmlFor="trip-camera-mode">Camera mode</label>
    <select id="trip-camera-mode" value={cameraMode} onChange={(e) => setCameraMode(e.target.value as TripCameraMode)} className="w-full rounded border border-border bg-surface p-2 text-sm"><option value="webcam">Webcam</option><option value="droidcam">DroidCam</option></select>
    {cameraMode === 'droidcam' && <div className="grid grid-cols-2 gap-2"><input aria-label="DroidCam IP address" value={ip} onChange={(e) => setIp(e.target.value)} placeholder="IP address" className="rounded border border-border bg-surface p-2 text-sm" /><input aria-label="DroidCam port" value={port} onChange={(e) => setPort(e.target.value)} placeholder="Port" inputMode="numeric" className="rounded border border-border bg-surface p-2 text-sm" /></div>}
    {!vehicleId && <p className="text-sm text-status-warning-text">No vehicle assigned. Please contact your fleet manager.</p>}<Button disabled={!!busy || USE_MOCK_DATA || !vehicleId} onClick={() => void run('start', start)}>{busy === 'start' ? 'Starting…' : 'Start Trip'}</Button>
  </div> : <div className="space-y-3"><div className="flex flex-wrap items-center justify-between gap-2"><div><p className="text-sm font-medium">{trip.endLocation ?? 'Trip in progress'}</p><p className="text-xs text-text-muted">{trip.cameraMode === 'droidcam' ? 'DroidCam · phone GPS' : 'Webcam · device location'}</p></div><Button variant="secondary" disabled={!!busy} onClick={() => void run('end', async () => { await endMyTrip(trip.id); })}>{busy === 'end' ? 'Ending…' : 'End Trip'}</Button></div><p role="status" className="text-sm font-medium">{status}</p>{trip.cameraMode === 'droidcam' && link && link.until > now && <div className="space-y-2"><input aria-label="Phone GPS connection link" readOnly value={link.url} className="w-full rounded border border-border bg-surface p-2 text-xs" onFocus={(e) => e.currentTarget.select()} /><Button size="sm" variant="secondary" onClick={() => void navigator.clipboard.writeText(link.url)}>Copy phone link</Button></div>}{trip.gpsSource === 'mobile' && <Button size="sm" variant="secondary" onClick={() => void run('pair', () => pair(trip.id))}>Reconnect phone</Button>}{trip.gpsSource === 'device' && device?.status === 'Permission denied' && <Button size="sm" onClick={() => setRetry((n) => n + 1)}>Retry GPS</Button>}</div>}{(problem || device?.error) && <p role="alert" className="mt-3 text-sm text-status-danger-text">{problem || device?.error}</p>}{location && <p className="mt-2 text-xs text-text-muted">Last accepted {new Date(location.timestamp).toLocaleTimeString()} · ±{Math.round(location.accuracyM ?? 0)} m</p>}</Card>;
}
