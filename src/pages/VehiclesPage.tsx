import { useMemo, useState } from 'react';
import { useVehicles } from '@/hooks/useVehicles';
import { createVehicle } from '@/services/api/vehicleService';
import { useDrivers } from '@/hooks/useDrivers';
import { VehicleTable } from '@/components/vehicles/VehicleTable';
import { Card } from '@/components/ui/Card';
import { SearchInput } from '@/components/ui/SearchInput';
import { Select } from '@/components/ui/Select';
import { LoadingState, ErrorState } from '@/components/ui/States';
import { Button } from '@/components/ui/Button';

const STATUS_OPTIONS = [
  { value: 'all', label: 'All statuses' },
  { value: 'active', label: 'Active' },
  { value: 'idle', label: 'Idle' },
  { value: 'maintenance', label: 'Maintenance' },
  { value: 'offline', label: 'Offline' },
];

export default function VehiclesPage() {
  const { data: vehicles, status, error, refetch } = useVehicles();
  const { data: drivers } = useDrivers();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState({ plateNumber: '', type: 'car', make: '', model: '', year: String(new Date().getFullYear()), status: 'idle' });
  const [formError, setFormError] = useState('');

  const filtered = useMemo(() => {
    if (!vehicles) return [];
    return vehicles.filter((v) => {
      const matchesQuery =
        query.trim() === '' ||
        v.plateNumber.toLowerCase().includes(query.toLowerCase()) ||
        v.model.toLowerCase().includes(query.toLowerCase()) ||
        v.id.toLowerCase().includes(query.toLowerCase());
      const matchesStatus = statusFilter === 'all' || v.status === statusFilter;
      return matchesQuery && matchesStatus;
    });
  }, [vehicles, query, statusFilter]);

  if (status === 'loading') return <LoadingState label="Loading vehicles…" />;
  if (status === 'error') return <ErrorState message={error ?? 'Unknown error'} onRetry={refetch} />;

  return (
    <div className="space-y-4">
      <div className="flex flex-col sm:flex-row gap-3 sm:items-center sm:justify-between">
        <div>
          <h2 className="text-sm font-semibold text-text-primary">All vehicles</h2>
          <p className="text-xs text-text-muted">{filtered.length} of {vehicles?.length ?? 0} vehicles</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" onClick={() => setShowAdd((v) => !v)}>Add vehicle</Button>
          <SearchInput value={query} onChange={setQuery} placeholder="Search by plate, model or ID…" className="w-64" />
          <Select value={statusFilter} onChange={setStatusFilter} options={STATUS_OPTIONS} />
        </div>
      </div>
      {showAdd && <Card><form className="grid gap-2 sm:grid-cols-3" onSubmit={async (e) => { e.preventDefault(); setFormError(''); try { await createVehicle({ ...form, year: Number(form.year) }); setShowAdd(false); refetch(); } catch (cause) { setFormError(cause instanceof Error ? cause.message : 'Could not add vehicle'); } }}><input required placeholder="Registration number" value={form.plateNumber} onChange={e => setForm({ ...form, plateNumber: e.target.value })} className="rounded border border-border bg-surface p-2 text-sm" /><input required placeholder="Manufacturer" value={form.make} onChange={e => setForm({ ...form, make: e.target.value })} className="rounded border border-border bg-surface p-2 text-sm" /><input required placeholder="Model" value={form.model} onChange={e => setForm({ ...form, model: e.target.value })} className="rounded border border-border bg-surface p-2 text-sm" /><select value={form.type} onChange={e => setForm({ ...form, type: e.target.value })} className="rounded border border-border bg-surface p-2 text-sm"><option value="car">Car</option><option value="van">Van</option><option value="truck">Truck</option><option value="bus">Bus</option></select><input required type="number" min="1950" max="2100" value={form.year} onChange={e => setForm({ ...form, year: e.target.value })} className="rounded border border-border bg-surface p-2 text-sm" /><Button type="submit">Save vehicle</Button>{formError && <p role="alert" className="text-xs text-status-danger-text sm:col-span-3">{formError}</p>}</form></Card>}

      <Card>
        <VehicleTable vehicles={filtered} drivers={drivers ?? []} />
      </Card>
    </div>
  );
}
