import type { DriverGPSConfig, DriverGPSUpdate, DriverGPSUpdateResult, VehicleLocation } from '@/types';
import type { TripGPSSource } from '@/types/trip';
import { mockVehicleLocations } from '@/mock/gps.mock';
import { API_BASE_URL, USE_MOCK_DATA, mockDelay } from '../config';
import { apiClient } from './client';
import { getStoredToken } from './authService';

export async function getVehicleLocations(): Promise<VehicleLocation[]> {
  if (USE_MOCK_DATA) return mockDelay(mockVehicleLocations);
  return apiClient.get<VehicleLocation[]>('/gps/locations');
}

export async function getMyVehicleLocation(): Promise<VehicleLocation | undefined> {
  if (USE_MOCK_DATA) return mockDelay(mockVehicleLocations[0]);
  try {
    return await apiClient.get<VehicleLocation>('/gps/my-vehicle');
  } catch (error) {
    if (error instanceof Error && error.message.includes('404')) return undefined;
    throw error;
  }
}

export function updateMyGPSLocation(update: DriverGPSUpdate, tripId: string): Promise<DriverGPSUpdateResult> {
  return apiClient.post<DriverGPSUpdateResult>(`/gps/my-location?trip_id=${encodeURIComponent(tripId)}`, update);
}

export function selectTripGPS(tripId: string, source: TripGPSSource | null) {
  return apiClient.put<{ source: TripGPSSource | null }>(`/gps/trips/${encodeURIComponent(tripId)}/source`, { source });
}

export function issueMobilePair(tripId: string) {
  return apiClient.post<{ code: string; expiresInSeconds: number }>(`/gps/trips/${encodeURIComponent(tripId)}/pair`, {});
}

export function simulateTripGPS(tripId: string) {
  return apiClient.post<DriverGPSUpdateResult>(`/gps/trips/${encodeURIComponent(tripId)}/simulate`, {});
}

export function getTripGPSRoute(tripId: string) {
  return apiClient.get<VehicleLocation[]>(`/gps/trips/${encodeURIComponent(tripId)}/route`);
}

export class MobileGPSError extends Error {
  readonly status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

async function mobileRequest<T>(path: string, method = 'GET', grant?: string, data?: object, bearer?: string | null): Promise<T> {
  const response = await fetch(`${API_BASE_URL}/gps/mobile${path}`, {
    method, cache: 'no-store', signal: AbortSignal.timeout(8000),
    headers: {
      ...(grant ? { 'X-GPS-Grant': grant } : {}),
      ...(bearer ? { Authorization: `Bearer ${bearer}` } : {}),
      ...(data ? { 'Content-Type': 'application/json' } : {}),
    },
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json();
  if (!response.ok) throw new MobileGPSError(response.status, typeof result.detail === 'string' ? result.detail : 'Location update was rejected.');
  return result;
}

export function claimMobileGPS(code: string) {
  return mobileRequest<{ grant: string; config: DriverGPSConfig }>('/claim', 'POST', undefined, { code }, getStoredToken());
}

export function fetchMobileGPSStatus(grant: string) {
  return mobileRequest<{ connected: boolean; config: DriverGPSConfig }>('/status', 'GET', grant);
}

export function sendMobileGPS(grant: string, data: DriverGPSUpdate) {
  return mobileRequest<DriverGPSUpdateResult>('/location', 'POST', grant, data);
}

export function disconnectMobileGPS(grant: string) {
  return mobileRequest<{ connected: boolean }>('', 'DELETE', grant);
}

export function getDriverGPSConfig(): Promise<DriverGPSConfig> {
  return apiClient.get<DriverGPSConfig>('/gps/config');
}


/** Compatibility helper for clients using the GPS payload shape from ZIP 2. */
export function updateDriverGPSLocation(update: {
  lat: number;
  lng: number;
  speedKmh: number;
  heading: number;
  accuracyM?: number;
  timestamp?: string;
}): Promise<DriverGPSUpdateResult> {
  return apiClient.post<DriverGPSUpdateResult>('/gps/update', update);
}
