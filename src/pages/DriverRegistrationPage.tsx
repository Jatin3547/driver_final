import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ShieldCheck, Eye, EyeOff, AlertCircle } from 'lucide-react';
import { Button } from '@/components/ui/Button';
import { registerDriver } from '@/services/api/authService';
import { APP_NAME } from '@/utils/constants';

export default function DriverRegistrationPage() {
  const navigate = useNavigate();
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(null);
    const form = new FormData(event.currentTarget);
    if (password !== confirm) { setError('Passwords do not match.'); return; }
    if (password.length < 8 || !/[A-Z]/.test(password) || !/[0-9]/.test(password)) { setError('Password must be at least 8 characters and include an uppercase letter and number.'); return; }
    setBusy(true);
    try {
      await registerDriver({ first_name: form.get('firstName'), last_name: form.get('lastName'), email: form.get('email'), phone: form.get('phone'), date_of_birth: form.get('dob'), license_number: form.get('license'), license_expiry: form.get('licenseExpiry'), password, address: form.get('address') || null, driving_experience_years: form.get('experience') ? Number(form.get('experience')) : null, emergency_contact_name: form.get('emergencyName') || null, emergency_contact_phone: form.get('emergencyPhone') || null, policy_agreed: form.get('policy') === 'on' });
      setDone(true);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Registration failed.'); }
    finally { setBusy(false); }
  }
  if (done) return <div className="min-h-screen flex items-center justify-center bg-surface-muted px-4"><div className="w-full max-w-md rounded-lg border border-border bg-surface p-8 text-center"><ShieldCheck className="mx-auto mb-3 text-status-success-text" size={36} /><h1 className="text-lg font-semibold text-text-primary">Account created</h1><p className="mt-2 text-sm text-text-muted">Your driver account has been created successfully. Please wait for fleet manager approval.</p><Button className="mt-5" onClick={() => navigate('/login')}>Return to sign in</Button></div></div>;
  const input = 'w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-text-primary';
  return <div className="min-h-screen bg-surface-muted px-4 py-8"><div className="mx-auto max-w-2xl"><div className="mb-6 text-center"><span className="inline-flex h-11 w-11 items-center justify-center rounded-lg bg-brand-blue"><ShieldCheck size={22} className="text-white" /></span><h1 className="mt-3 text-lg font-semibold text-text-primary">{APP_NAME} driver registration</h1><p className="text-xs text-text-muted">Create an account for fleet manager approval.</p></div><form onSubmit={submit} className="rounded-lg border border-border bg-surface p-6 shadow-sm"><h2 className="mb-3 text-sm font-semibold text-text-primary">Personal and professional information</h2>{error && <div role="alert" className="mb-4 flex gap-2 rounded border border-status-danger-border bg-status-danger-bg p-3 text-xs text-status-danger-text"><AlertCircle size={14} />{error}</div>}<div className="grid gap-4 sm:grid-cols-2">{[['firstName','First name','text'],['lastName','Last name','text'],['email','Email','email'],['phone','Mobile number','tel'],['dob','Date of birth','date'],['license','Driving licence number','text'],['licenseExpiry','Licence expiry date','date'],['experience','Driving experience (years)','number'],['emergencyName','Emergency contact name','text'],['emergencyPhone','Emergency contact number','tel']].map(([name,label,type]) => <label key={name} className="text-xs font-medium text-text-secondary">{label}{!['experience','emergencyName','emergencyPhone'].includes(name) && ' *'}<input className={`${input} mt-1`} name={name} type={type} required={!['experience','emergencyName','emergencyPhone'].includes(name)} min={name === 'experience' ? '0' : undefined} /></label>)}<label className="text-xs font-medium text-text-secondary sm:col-span-2">Residential address (optional)<textarea name="address" className={`${input} mt-1`} rows={2} /></label><label className="text-xs font-medium text-text-secondary">Password *<span className="relative mt-1 block"><input className={`${input} pr-10`} name="password" type={showPassword ? 'text' : 'password'} value={password} onChange={e => setPassword(e.target.value)} required /><button type="button" aria-label="Show password" className="absolute right-2 top-2 text-text-muted" onClick={() => setShowPassword(v => !v)}>{showPassword ? <EyeOff size={16} /> : <Eye size={16} />}</button></span><span className="mt-1 block text-[11px] text-text-muted">Use 8+ characters, uppercase and number.</span></label><label className="text-xs font-medium text-text-secondary">Confirm password *<input className={`${input} mt-1`} name="confirm" type={showPassword ? 'text' : 'password'} value={confirm} onChange={e => setConfirm(e.target.value)} required /></label></div><label className="mt-4 flex items-start gap-2 text-xs text-text-secondary"><input name="policy" type="checkbox" required className="mt-0.5" />I agree to FleetGuard safety monitoring and location tracking policies.</label><Button type="submit" className="mt-5 w-full" disabled={busy}>{busy ? 'Creating account…' : 'Create driver account'}</Button><p className="mt-4 text-center text-xs text-text-muted">Already registered? <Link to="/login" className="text-brand-blue hover:underline">Sign in</Link></p></form></div></div>;
}
