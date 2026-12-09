import { useState } from 'react';
import { useAsyncData } from '@/hooks/useAsyncData';
import { getDrivers } from '@/services/api/driverService';
import { getVehicles } from '@/services/api/vehicleService';
import { getIncidents, getAlerts } from '@/services/api/incidentService';
import { getVehicleLocations } from '@/services/api/gpsService';
import { getSafetyTrend } from '@/services/api/analyticsService';
import { useFleetSocketEvent } from '@/hooks/useFleetSocketEvent';
import { FleetOverviewCards } from '@/components/dashboard/FleetOverviewCards';
import { AlertsFeed } from '@/components/dashboard/AlertsFeed';
import { FleetActivityChart } from '@/components/dashboard/FleetActivityChart';
import { FleetMap } from '@/components/map/FleetMap';
import { LoadingState, ErrorState } from '@/components/ui/States';
import { Card, CardHeader } from '@/components/ui/Card';
import type { Trip, VehicleLocation } from '@/types';

export default function DashboardPage() {
  const { data: drivers, status: driversStatus, error: driversError, refetch: refetchDrivers } = useAsyncData(() => getDrivers(), []);
  const { data: vehicles, status: vehiclesStatus } = useAsyncData(() => getVehicles(), []);
  const { data: incidents, refetch: refetchIncidents } = useAsyncData(() => getIncidents(), []);
  const { data: alerts, refetch: refetchAlerts } = useAsyncData(() => getAlerts(), []);
  const { data: locations, refetch: refreshLocations } = useAsyncData(() => getVehicleLocations(), []);
  const { data: trend } = useAsyncData(() => getSafetyTrend(), []);

  const [socketGPS, setSocketGPS] = useState<Record<string, VehicleLocation>>({});
  useFleetSocketEvent<VehicleLocation>('gps_update', (point) => {
    setSocketGPS((old) => !old[point.vehicleId] || Date.parse(point.timestamp) > Date.parse(old[point.vehicleId].timestamp)
      ? { ...old, [point.vehicleId]: point } : old);
  });
  useFleetSocketEvent<Trip>('trip_update', (trip) => {
    setSocketGPS((old) => {
      const point = old[trip.vehicleId];
      if (!point || point.tripId !== trip.id) return old;
      return { ...old, [trip.vehicleId]: { ...point, gpsStatus: 'stopped', tripStatus: trip.status } };
    });
    refreshLocations();
  });
  const mapPoints = new Map((locations ?? []).map((point) => [point.vehicleId, point]));
  for (const point of Object.values(socketGPS)) {
    const stored = mapPoints.get(point.vehicleId);
    if (!stored || Date.parse(point.timestamp) > Date.parse(stored.timestamp)) mapPoints.set(point.vehicleId, point);
  }

  useFleetSocketEvent('incident_created', () => {
    refetchIncidents();
  });
  useFleetSocketEvent('alert_created', () => {
    refetchAlerts();
  });

  const loading = driversStatus === 'loading' || vehiclesStatus === 'loading';

  if (loading) return <LoadingState label="Loading fleet overview…" />;
  if (driversStatus === 'error') return <ErrorState message={driversError ?? 'Unknown error'} onRetry={refetchDrivers} />;
  if (!drivers || !vehicles || !incidents || !alerts || !locations || !trend) return null;

  return (
    <div className="space-y-6">
      <FleetOverviewCards drivers={drivers} vehicles={vehicles} incidents={incidents} />

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div className="xl:col-span-2">
          <FleetActivityChart data={trend} />
        </div>
        <AlertsFeed alerts={alerts} />
      </div>

      <Card>
        <CardHeader title="Fleet map" />
        <FleetMap locations={Array.from(mapPoints.values())} vehicles={vehicles} drivers={drivers} />
      </Card>
    </div>
  );
}
