import type { Driver } from '@/types';
import { mockDrivers } from '@/mock/drivers.mock';
import { USE_MOCK_DATA, mockDelay } from '../config';
import { apiClient } from './client';

export async function getDrivers(): Promise<Driver[]> {
  if (USE_MOCK_DATA) return mockDelay(mockDrivers);
  return apiClient.get<Driver[]>('/drivers');
}

export async function getDriverById(id: string): Promise<Driver | undefined> {
  if (USE_MOCK_DATA) return mockDelay(mockDrivers.find((d) => d.id === id));
  return apiClient.get<Driver>(`/drivers/${id}`);
}

export async function getMyDriverProfile(): Promise<Driver> {
  if (USE_MOCK_DATA) return mockDelay(mockDrivers[0]);
  return apiClient.get<Driver>('/auth/me/driver-profile');
}

export async function updateDriverApproval(id: string, decision: 'approve' | 'reject' | 'suspend' | 'reactivate', reason?: string): Promise<Driver> {
  return apiClient.patch<Driver>(`/drivers/${id}/approval?decision=${decision}${reason ? `&reason=${encodeURIComponent(reason)}` : ''}`, {});
}

export async function assignDriverVehicle(driverId: string, vehicleCode?: string): Promise<Driver> {
  return apiClient.patch<Driver>(`/drivers/${driverId}/vehicle${vehicleCode ? `?vehicle_code=${encodeURIComponent(vehicleCode)}` : ''}`, {});
}
