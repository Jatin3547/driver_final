export type TripGPSSource = 'device' | 'mobile' | 'simulation';
export type TripCameraMode = 'webcam' | 'droidcam';

export interface Trip {
  id: string;
  vehicleId: string;
  driverId: string;
  startTime: string; // ISO datetime
  endTime?: string | null;
  startLocation?: string | null;
  endLocation?: string | null;
  distanceKm: number;
  status: 'in-progress' | 'completed' | 'cancelled';
  gpsSource?: TripGPSSource | null;
  destinationLat?: number | null;
  destinationLng?: number | null;
  cameraMode?: TripCameraMode | null;
  cameraHost?: string | null;
  cameraPort?: number | null;
  driverName?: string | null;
  driverCode?: string | null;
  vehiclePlate?: string | null;
  vehicleCode?: string | null;
  incidentCount?: number;
}
