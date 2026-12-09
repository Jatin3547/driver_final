import { useEffect, useMemo, useRef, useState } from 'react';
import { Crosshair, Maximize2, Volume2, VolumeX } from 'lucide-react';
import { Card, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { FleetMap } from '@/components/map/FleetMap';
import { API_BASE_URL } from '@/services/config';
import { getStoredToken } from '@/services/api/authService';
import type { Trip } from '@/types/trip';
import type { Vehicle, VehicleLocation, DriverMonitoringStatus } from '@/types';

type Route = { distance: number; duration: number; geometry?: { coordinates: [number, number][] }; legs?: Array<{ steps?: Array<{ distance: number; name?: string; maneuver?: { instruction?: string } }> }> };

function distanceMeters(a: [number, number], b: [number, number]) {
  const lat = (a[0] + b[0]) * Math.PI / 360;
  const dx = (a[1] - b[1]) * 111320 * Math.cos(lat);
  const dy = (a[0] - b[0]) * 110540;
  return Math.sqrt(dx * dx + dy * dy);
}

interface Props {
  trip?: Trip;
  location?: VehicleLocation;
  vehicle?: Vehicle;
  monitoring?: DriverMonitoringStatus;
  driverMode?: boolean;
  traffic?: boolean;
}

export function NavigationPanel({ trip, location, vehicle, monitoring, driverMode = false, traffic = true }: Props) {
  const [destination, setDestination] = useState<[number, number]>();
  const [routes, setRoutes] = useState<Route[]>([]);
  const [selectedRoute, setSelectedRoute] = useState(0);
  const [muted, setMuted] = useState(false);
  const [follow, setFollow] = useState(true);
  const [trafficInfo, setTrafficInfo] = useState<{ available: boolean; delaySeconds?: number; message?: string }>({ available: false, message: 'Traffic information unavailable' });
  const [error, setError] = useState<string>();
  const [focusRequest, setFocusRequest] = useState(0);
  const shellRef = useRef<HTMLDivElement>(null);
  const lastRouteAt = useRef(0);
  const lastAnnouncement = useRef('');

  useEffect(() => {
    if (!trip) { setDestination(undefined); return; }
    if (trip.destinationLat != null && trip.destinationLng != null) {
      setDestination([trip.destinationLat, trip.destinationLng]);
      return;
    }
    if (!trip.endLocation) return;
    const controller = new AbortController();
    fetch(`https://nominatim.openstreetmap.org/search?format=jsonv2&limit=1&q=${encodeURIComponent(trip.endLocation)}`, { signal: controller.signal, headers: { Accept: 'application/json' } })
      .then((r) => r.ok ? r.json() : []).then((places: Array<{ lat: string; lon: string }>) => places[0] && setDestination([Number(places[0].lat), Number(places[0].lon)])).catch(() => {});
    return () => controller.abort();
  }, [trip?.id, trip?.destinationLat, trip?.destinationLng, trip?.endLocation]);

  const route = routes[selectedRoute];
  const plannedRoute = route?.geometry?.coordinates?.map(([lng, lat]) => [lat, lng] as [number, number]) ?? [];
  const offRoute = Boolean(location && plannedRoute.length > 1 && Math.min(...plannedRoute.map((point) => distanceMeters([location.lat, location.lng], point))) > 150);

  useEffect(() => {
    if (!location || !destination || location.gpsStatus !== 'live' || (!offRoute && Date.now() - lastRouteAt.current < 10000)) return;
    lastRouteAt.current = Date.now();
    const controller = new AbortController();
    setError(undefined);
    fetch(`https://router.project-osrm.org/route/v1/driving/${location.lng},${location.lat};${destination[1]},${destination[0]}?overview=full&geometries=geojson&steps=true&alternatives=true`, { signal: controller.signal })
      .then((r) => r.ok ? r.json() : Promise.reject(new Error('Routing service unavailable')))
      .then((payload) => { setRoutes((payload.routes ?? []) as Route[]); setSelectedRoute(0); })
      .catch((cause) => { if (cause.name !== 'AbortError') { setRoutes([]); setError(cause instanceof Error ? cause.message : 'Route unavailable'); } });
    return () => controller.abort();
  }, [location?.timestamp, location?.lat, location?.lng, location?.gpsStatus, destination?.[0], destination?.[1], offRoute]);

  const nextStep = route?.legs?.[0]?.steps?.[0];
  const eta = route ? new Date(Date.now() + route.duration * 1000) : undefined;

  useEffect(() => {
    if (!traffic || !location || !destination) return;
    const controller = new AbortController();
    fetch(`${API_BASE_URL}/gps/traffic-route?originLat=${location.lat}&originLng=${location.lng}&destinationLat=${destination[0]}&destinationLng=${destination[1]}`, { signal: controller.signal, headers: { Authorization: `Bearer ${getStoredToken() ?? ''}` } })
      .then((r) => r.ok ? r.json() : { available: false, message: 'Traffic information unavailable' })
      .then(setTrafficInfo).catch(() => setTrafficInfo({ available: false, message: 'Traffic information unavailable' }));
    return () => controller.abort();
  }, [traffic, location?.timestamp, destination?.[0], destination?.[1]]);

  useEffect(() => {
    const safetyWarning = monitoring?.drowsinessLevel === 'warning' || monitoring?.drowsinessLevel === 'critical' || monitoring?.phoneUseStatus === 'warning' || monitoring?.phoneUseStatus === 'critical' || monitoring?.distractionStatus === 'warning' || monitoring?.distractionStatus === 'critical';
    if (safetyWarning) { window.speechSynthesis?.cancel(); return; }
    if (!driverMode || muted || !nextStep) return;
    const instruction = nextStep.maneuver?.instruction ?? nextStep.name ?? 'Continue on route';
    if (instruction === lastAnnouncement.current || typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    lastAnnouncement.current = instruction;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(instruction));
  }, [driverMode, muted, nextStep, monitoring?.drowsinessLevel, monitoring?.phoneUseStatus, monitoring?.distractionStatus]);

  useEffect(() => {
    if (follow && location?.timestamp) setFocusRequest((value) => value + 1);
  }, [follow, location?.timestamp]);

  const locationPoints = useMemo(() => location && vehicle ? [location] : [], [location, vehicle]);
  if (!trip) return null;
  return <div ref={shellRef}><Card className="space-y-3">
    <CardHeader title="Live navigation" subtitle={trip.cameraMode === 'droidcam' ? 'Mobile GPS · DroidCam trip' : 'Laptop GPS · Webcam trip'} />
    <div className="flex flex-wrap gap-2">
      {driverMode && <Button size="sm" variant="secondary" onClick={() => { setMuted((value) => !value); if (!muted) window.speechSynthesis?.cancel(); }}>{muted ? <VolumeX size={14} /> : <Volume2 size={14} />}{muted ? 'Unmute' : 'Mute'}</Button>}
      <Button size="sm" variant="secondary" onClick={() => { setFollow((value) => !value); setFocusRequest((value) => value + 1); }}><Crosshair size={14} />{follow ? 'Stop following' : 'Follow vehicle'}</Button>
      <Button size="sm" variant="secondary" onClick={() => setFocusRequest((value) => value + 1)}>Recenter</Button>
      <Button size="sm" variant="secondary" onClick={() => shellRef.current?.requestFullscreen?.()}><Maximize2 size={14} />Fullscreen</Button>
    </div>
    <FleetMap locations={locationPoints} vehicles={vehicle ? [vehicle] : []} drivers={[]} selectedVehicleId={follow ? vehicle?.id : null} focusRequest={focusRequest} destination={destination} plannedRoute={plannedRoute} />
    <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
      <div><p className="text-xs text-text-muted">Distance</p><p className="font-medium">{route ? `${(route.distance / 1000).toFixed(1)} km` : '—'}</p></div>
      <div><p className="text-xs text-text-muted">ETA</p><p className="font-medium">{eta ? eta.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—'}</p></div>
      <div><p className="text-xs text-text-muted">Next turn</p><p className="font-medium truncate">{nextStep?.maneuver?.instruction ?? nextStep?.name ?? 'Waiting for GPS'}</p></div>
      <div><p className="text-xs text-text-muted">Traffic</p><p className="font-medium">{trafficInfo.available ? `${Math.round((trafficInfo.delaySeconds ?? 0) / 60)} min delay` : 'Unavailable'}</p></div>
    </div>
    {routes.length > 1 && <div className="flex gap-2 overflow-x-auto">{routes.map((item, index) => <Button key={index} size="sm" variant={index === selectedRoute ? 'primary' : 'secondary'} onClick={() => setSelectedRoute(index)}>Route {index + 1} · {(item.distance / 1000).toFixed(1)} km</Button>)}</div>}
    {error && <p role="alert" className="text-xs text-status-danger-text">{error}</p>}
    {location?.gpsStatus !== 'live' && <p className="text-xs text-status-warning-text">GPS unavailable or stale; navigation is paused and no simulated movement is used.</p>}
  </Card></div>;
}
