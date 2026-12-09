import { useCallback, useEffect, useState } from 'react';
import { Card, CardHeader } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { claimMobileGPS, disconnectMobileGPS, fetchMobileGPSStatus, MobileGPSError, sendMobileGPS } from '@/services/api/gpsService';
import { gpsDefaults, useTripGeolocation } from '@/hooks/useTripGeolocation';
import type { DriverGPSUpdate } from '@/types';
import { useAuth } from '@/hooks/useAuth';

const storageKey = 'fleetguard:mobile-gps';
const pendingKey = 'fleetguard:mobile-gps-invitation';

export default function MobileGpsPage() {
  const secure = window.isSecureContext;
  const [code, setCode] = useState(() => new URLSearchParams(location.hash.slice(1)).get('code') || sessionStorage.getItem(pendingKey));
  const [grant, setGrant] = useState(() => sessionStorage.getItem(storageKey));
  const [config, setConfig] = useState(gpsDefaults);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const { user, login, logout } = useAuth();
  const [error, setError] = useState('');
  const [reconnect, setReconnect] = useState(0);
  useEffect(() => {
    if (code) sessionStorage.setItem(pendingKey, code);
    if (location.hash) history.replaceState(null, '', location.pathname);
  }, [code]);
  useEffect(() => {
    if (!grant) return;
    const current = grant;
    let active = true;
    let inFlight = false;
    const status = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const state = await fetchMobileGPSStatus(current);
        if (active) {
          setConfig((existing) => Object.keys(state.config).every((key) =>
            state.config[key as keyof typeof existing] === existing[key as keyof typeof existing]) ? existing : state.config);
          setReady(true);
          setError('');
        }
      } catch (cause) {
        if (!active) return;
        if (cause instanceof MobileGPSError && [401, 403, 409].includes(cause.status)) {
          sessionStorage.removeItem(storageKey);
          setGrant(null);
          setReady(false);
          setError(cause.message);
        } else {
          setError('Reconnecting to FleetGuard…');
        }
      } finally { inFlight = false; }
    };
    void status();
    const timer = window.setInterval(() => { void status(); }, 3500);
    return () => { active = false; window.clearInterval(timer); };
  }, [grant]);
  const send = useCallback((fix: DriverGPSUpdate) => sendMobileGPS(grant!, fix), [grant]);
  const gps = useTripGeolocation(grant && ready ? `mobile:${reconnect}` : null, config, send);
  const connect = async () => {
    if (!code || busy) return;
    if (!window.isSecureContext) { setError('Open the FleetGuard HTTPS address to share location.'); return; }
    setBusy(true);
    try {
      const paired = await claimMobileGPS(code);
      sessionStorage.setItem(storageKey, paired.grant);
      setConfig(paired.config);
      setGrant(paired.grant);
      sessionStorage.removeItem(pendingKey);
      setCode(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not connect this phone.');
    } finally { setBusy(false); }
  };
  const disconnect = async () => {
    if (!grant) return;
    setReady(false);
    sessionStorage.removeItem(storageKey);
    setGrant(null);
    try { await disconnectMobileGPS(grant); }
    catch { setError('Sharing stopped on this phone. Disconnect Mobile GPS on the laptop to revoke the connection.'); }
  };
  return <main className="mx-auto min-h-screen max-w-md p-5 pt-12">
    <Card>
      <CardHeader title="Mobile GPS" />
      <p className="mb-4 text-sm text-text-secondary">Share this phone’s location with your fleet manager for the active trip. Keep this page visible while sharing.</p>
      <p role="status" className="mb-3 font-semibold">{grant ? gps?.status ?? 'Connecting' : 'Disconnected'}</p>
      {(error || gps?.error) && <p role="alert" className="mb-3 text-sm text-status-danger-text">{error || gps?.error}</p>}
      {gps?.location && <p className="mb-3 text-sm">Last accepted {new Date(gps.location.timestamp).toLocaleTimeString()} · ±{Math.round(gps.location.accuracyM ?? 0)} m</p>}
      {!secure && <p role="alert" className="mb-3 text-sm text-status-danger-text">Open the trusted FleetGuard HTTPS address to sign in and share location.</p>}
      {secure && code && !grant && user?.role !== 'driver' && <form className="space-y-3" onSubmit={async (event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        setBusy(true);
        setError('');
        try { await login(String(data.get('email')), String(data.get('password')), 'driver'); }
        catch (cause) { setError(cause instanceof Error ? cause.message : 'Driver sign-in failed.'); }
        finally { setBusy(false); }
      }}>
        <p className="text-sm">Sign in with the driver account that started the trip.</p>
        <label className="block text-sm">Email <input className="block w-full rounded border border-border bg-surface p-2" name="email" type="email" autoComplete="username" required /></label>
        <label className="block text-sm">Password <input className="block w-full rounded border border-border bg-surface p-2" name="password" type="password" autoComplete="current-password" required /></label>
        <Button type="submit" disabled={busy}>Sign in</Button>
      </form>}
      {secure && code && !grant && user?.role === 'driver' && <div className="flex flex-wrap gap-2">
        <Button disabled={busy} onClick={() => void connect()}>{busy ? 'Connecting…' : 'Share location'}</Button>
        <Button variant="ghost" disabled={busy} onClick={logout}>Use another account</Button>
      </div>}
      {grant && <div className="flex flex-wrap gap-2">
        <Button variant="secondary" onClick={() => void disconnect()}>Disconnect</Button>
        {gps?.status === 'Permission denied' && <Button onClick={() => setReconnect((n) => n + 1)}>Retry GPS</Button>}
      </div>}
      {!grant && !code && <p className="text-sm text-text-muted">Open a new connection link from the driver dashboard.</p>}
    </Card>
  </main>;
}

