import { useEffect, useState } from 'react';
import type { DriverGPSConfig, DriverGPSUpdate, DriverGPSUpdateResult, VehicleLocation } from '@/types';

export const gpsDefaults: DriverGPSConfig = {
  updateIntervalSeconds: 5, minimumIntervalSeconds: 2, minMovementMeters: 15,
  staleAfterSeconds: 30, maxAccuracyMeters: 10000,
};

function distance(a: DriverGPSUpdate, b: DriverGPSUpdate) {
  const rad = Math.PI / 180;
  const lat = (b.latitude - a.latitude) * rad;
  const lon = (b.longitude - a.longitude) * rad;
  const h = Math.sin(lat / 2) ** 2 + Math.cos(a.latitude * rad) * Math.cos(b.latitude * rad) * Math.sin(lon / 2) ** 2;
  return 12742000 * Math.asin(Math.sqrt(Math.min(1, h)));
}

export function useTripGeolocation(
  key: string | null, config: DriverGPSConfig,
  send: (fix: DriverGPSUpdate) => Promise<DriverGPSUpdateResult>,
) {
  const [result, setResult] = useState<{ key: string; status: string; location?: VehicleLocation; error?: string }>();
  useEffect(() => {
    if (!key) return;
    const id = key;
    let active = true;
    let stopped = false;
    let watch: number | undefined;
    let timer: number | undefined;
    let release: (() => void) | undefined;
    let latest: DriverGPSUpdate | undefined;
    let previous: DriverGPSUpdate | undefined;
    let location: VehicleLocation | undefined;
    let lastAttempt = 0;
    let lastFix = 0;
    let sending = false;
    const newFix: PositionCallback = ({ coords, timestamp }) => {
      latest = { latitude: coords.latitude, longitude: coords.longitude, accuracy: coords.accuracy,
        speed: coords.speed, heading: coords.heading, timestamp: new Date(timestamp).toISOString() };
      lastFix = Date.now();
    };
    const setStatus = (status: string, error?: string) => {
      if (active) setResult({ key: id, status, location, error });
    };
    const stop = () => {
      stopped = true;
      if (watch !== undefined) navigator.geolocation.clearWatch(watch);
      if (timer !== undefined) window.clearInterval(timer);
      release?.();
    };
    const positionError: PositionErrorCallback = (failure) => {
      if (!active || stopped) return;
      if (failure.code === failure.PERMISSION_DENIED) {
        setStatus('Permission denied', 'Allow location access in browser settings, then reconnect.');
        stop();
      } else {
        setStatus('Location unavailable', failure.code === failure.TIMEOUT ? 'Waiting for a GPS fix.' : 'Check that location services are enabled.');
      }
    };
    const tick = async () => {
      if (!active || stopped) return;
      const now = Date.now();
      if (location && now - Date.parse(location.timestamp) > config.staleAfterSeconds * 1000) {
        setStatus('Disconnected', 'No recent location accepted.');
      }
      if (now - lastFix > 15_000 && document.visibilityState === 'visible') {
        lastFix = now;
        navigator.geolocation.getCurrentPosition(newFix, positionError, { enableHighAccuracy: true, maximumAge: 0, timeout: 10_000 });
      }
      const fix = latest;
      if (!fix || sending || previous?.timestamp === fix.timestamp) return;
      if (fix.accuracy > config.maxAccuracyMeters) {
        setStatus('Location unavailable', `Weak GPS fix (±${Math.round(fix.accuracy)} m).`);
        return;
      }
      const elapsed = now - lastAttempt;
      if (elapsed < config.updateIntervalSeconds * 1000) return;
      if (previous && elapsed < 15_000 && distance(previous, fix) < Math.max(config.minMovementMeters, fix.accuracy)) return;
      sending = true;
      lastAttempt = now;
      try {
        const response = await send(fix);
        if (!active || stopped) return;
        if (response.accepted && response.location) {
          previous = fix;
          location = response.location;
          setStatus('Connected');
        }
      } catch (cause) {
        if (!active || stopped) return;
        const status = (cause as { status?: number }).status;
        setStatus(status === 422 ? 'Location unavailable' : 'Disconnected',
          cause instanceof Error ? cause.message : 'Could not send location.');
        if (status === 401 || status === 403 || status === 409) stop();
        if (status === 422 && latest === fix) latest = undefined;
      } finally {
        sending = false;
      }
    };
    const start = () => {
      lastFix = Date.now();
      setStatus('Connecting');
      watch = navigator.geolocation.watchPosition(newFix, positionError, { enableHighAccuracy: true, maximumAge: 0, timeout: 12_000 });
      timer = window.setInterval(() => { void tick(); }, 1000);
    };
    if (!window.isSecureContext || !navigator.geolocation) {
      setStatus('Location unavailable', 'Open FleetGuard over HTTPS to share location.');
    } else if (navigator.locks) {
      void navigator.locks.request(`fleetguard-gps:${id}`, { ifAvailable: true }, async (lock) => {
        if (!active) return;
        if (!lock) {
          setStatus('Disconnected', 'GPS sharing is already open in another tab.');
          return;
        }
        start();
        await new Promise<void>((resolve) => { release = resolve; });
      }).catch(() => { if (active) setStatus('Location unavailable', 'Could not start GPS sharing.'); });
    } else {
      start();
    }
    return () => { active = false; stop(); };
  }, [key, config, send]);
  return result?.key === key ? result : undefined;
}

