import { useEffect, useRef, useState } from 'react';
import { MapContainer, TileLayer, Marker, Polyline, Popup, CircleMarker, useMap } from 'react-leaflet';
import type { Marker as LeafletMarker } from 'leaflet';
import { vehicleDivIcon } from './VehicleMarker';
import { BENGALURU_CENTER } from '@/utils/constants';
import { Badge } from '@/components/ui/Badge';
import { vehicleStatusTone } from '@/utils/statusColors';
import { timeAgo } from '@/utils/formatDate';
import type { Driver, Vehicle, VehicleLocation } from '@/types';

interface Props {
  locations: VehicleLocation[];
  vehicles: Vehicle[];
  drivers: Driver[];
  height?: string;
  selectedVehicleId?: string | null;
  route?: VehicleLocation[];
  focusRequest?: number;
  destination?: [number, number];
  plannedRoute?: [number, number][];
}

interface MapSelectionProps {
  selectedLocation?: VehicleLocation;
  focusRequest?: number;
  markerRefs: { current: Map<string, LeafletMarker> };
}

function MapBoundsController({ selectedLocation, destination }: { selectedLocation?: VehicleLocation; destination?: [number, number] }) {
  const map = useMap();
  const fittedKey = useRef<string | null>(null);

  useEffect(() => {
    if (!destination) return;
    const key = `${selectedLocation?.vehicleId ?? 'destination'}:${destination[0]}:${destination[1]}`;
    if (fittedKey.current === key) return;
    fittedKey.current = key;
    if (selectedLocation) map.fitBounds([[selectedLocation.lat, selectedLocation.lng], destination], { padding: [32, 32], maxZoom: 15 });
    else map.setView(destination, 13);
  }, [selectedLocation, destination, map]);

  return null;
}

function MapSelectionController({ selectedLocation, markerRefs, focusRequest }: MapSelectionProps) {
  const map = useMap();
  const focused = useRef<string | null>(null);

  useEffect(() => {
    if (!selectedLocation) { focused.current = null; return; }
    const key = `${selectedLocation.vehicleId}:${focusRequest}`;
    if (focused.current === key) return;
    focused.current = key;
    const position: [number, number] = [selectedLocation.lat, selectedLocation.lng];
    map.flyTo(position, 15, { duration: 1.2 });
    markerRefs.current.get(selectedLocation.vehicleId)?.openPopup();
  }, [selectedLocation, map, markerRefs, focusRequest]);

  return null;
}

export function FleetMap({ locations, vehicles, drivers, height = '420px', selectedVehicleId = null, route = [], focusRequest, destination, plannedRoute = [] }: Props) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 3000);
    return () => window.clearInterval(timer);
  }, []);
  const markerRefs = useRef<Map<string, LeafletMarker>>(new Map());
  const selectedLocation = locations.find((loc) => loc.vehicleId === selectedVehicleId);
  const vehicleById = new Map(vehicles.map((v) => [v.id, v]));
  const driverById = new Map(drivers.map((d) => [d.id, d]));
  const segments: [number, number][][] = [];
  let previous: VehicleLocation | undefined;
  for (const point of route) {
    if (!previous || Date.parse(point.timestamp) - Date.parse(previous.timestamp) > point.staleAfterSeconds * 1000) {
      segments.push([]);
    }
    segments.at(-1)?.push([point.lat, point.lng]);
    previous = point;
  }

  return (
    <div style={{ height }} className="rounded-lg overflow-hidden border border-border">
      <MapContainer
        center={BENGALURU_CENTER}
        zoom={12}
        scrollWheelZoom={false}
        style={{ height: '100%', width: '100%' }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <MapSelectionController selectedLocation={selectedLocation} markerRefs={markerRefs} focusRequest={focusRequest} />
        <MapBoundsController selectedLocation={selectedLocation} destination={destination} />
        {segments.some((segment) => segment.length > 1) && <Polyline positions={segments.filter((segment) => segment.length > 1)} />}
        {plannedRoute.length > 1 && <Polyline positions={plannedRoute} pathOptions={{ color: '#64748b', dashArray: '8 8', weight: 4 }} />}
        {destination && <CircleMarker center={destination} radius={8} pathOptions={{ color: '#dc2626', fillColor: '#fca5a5', fillOpacity: 0.9 }}><Popup>Destination</Popup></CircleMarker>}
        {locations.map((loc) => {
          const vehicle = vehicleById.get(loc.vehicleId);
          if (!vehicle) return null;
          const freshness = loc.gpsStatus !== 'stopped' && now - Date.parse(loc.timestamp) > loc.staleAfterSeconds * 1000
            ? 'stale' : loc.gpsStatus;
          const driver = driverById.get(loc.driverId ?? vehicle.assignedDriverId ?? '');
          return (
            <Marker
              key={loc.vehicleId}
              position={[loc.lat, loc.lng]}
              icon={vehicleDivIcon(vehicle.status, loc.heading ?? 0, freshness)}
              ref={(marker) => {
                if (marker) markerRefs.current.set(loc.vehicleId, marker);
                else markerRefs.current.delete(loc.vehicleId);
              }}
            >
              <Popup>
                <div className="text-xs space-y-1.5 min-w-[160px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-sm">{vehicle.plateNumber}</span>
                    <Badge label={vehicle.status} tone={vehicleStatusTone(vehicle.status)} />
                  </div>
                  <p className="text-slate-600">{vehicle.make} {vehicle.model}</p>
                  {driver && <p className="text-slate-600">Driver: {driver.name}</p>}
                  <p className="font-semibold text-slate-700">{freshness === 'live' ? 'LIVE GPS' : freshness === 'stopped' ? 'Tracking stopped' : freshness === 'stale' ? 'Stale position' : 'Simulated GPS'}</p>
                  <p className="text-slate-600">Updated: {timeAgo(loc.timestamp)}</p>
                  <p className="text-slate-600">Accuracy: {loc.accuracyM == null ? 'not reported' : `±${Math.round(loc.accuracyM)} m`}</p>
                  <p className="text-slate-600">Speed: {loc.speedKmh == null ? 'not reported' : `${loc.speedKmh.toFixed(1)} km/h`}</p>
                  <p className="text-slate-600">Coordinates: {loc.lat.toFixed(6)}, {loc.lng.toFixed(6)}</p>
                </div>
              </Popup>
            </Marker>
          );
        })}
      </MapContainer>
    </div>
  );
}
