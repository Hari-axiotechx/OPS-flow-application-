import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import PasswordRules, { passwordValid, PASSWORD_RULE_MESSAGE } from '../components/ui/PasswordRules';
import { authService } from '../api/authService';
import Button from '../components/ui/Button';

const DOMAIN = '@axiotechx.com';

// Shared look for every text box on this page (matches the Expense Hub style).
const fieldCls =
  'w-full border border-ink-200 bg-white rounded-lg px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 ' +
  'focus:border-brand-500 focus:ring-1 focus:ring-brand-500 outline-none focus-visible:outline-none';
const labelCls = 'block text-xs font-medium text-ink-600 mb-1.5';

// Password input with a show/hide eye toggle.
function PasswordInput({ value, onChange, placeholder = 'Enter password', required = true, onFocus, onBlur, autoComplete }) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <input
        required={required}
        type={visible ? 'text' : 'password'}
        value={value}
        onChange={onChange}
        onFocus={onFocus}
        onBlur={onBlur}
        autoComplete={autoComplete}
        placeholder={placeholder}
        className={`${fieldCls} pr-10`}
      />
      <button
        type="button"
        tabIndex={-1}
        onClick={() => setVisible((v) => !v)}
        aria-label={visible ? 'Hide password' : 'Show password'}
        className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-400 hover:text-ink-600"
      >
        {visible ? (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-5 0-9.27-3.11-11-7.5a11.6 11.6 0 0 1 2.94-4.27M9.9 4.24A10.94 10.94 0 0 1 12 4c5 0 9.27 3.11 11 7.5a11.6 11.6 0 0 1-1.66 2.94M14.12 14.12a3 3 0 1 1-4.24-4.24" />
            <line x1="1" y1="1" x2="23" y2="23" />
          </svg>
        ) : (
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
            <path d="M1 12s4-7.5 11-7.5S23 12 23 12s-4 7.5-11 7.5S1 12 1 12Z" />
            <circle cx="12" cy="12" r="3" />
          </svg>
        )}
      </button>
    </div>
  );
}

// Mobile: digits only, and the FIRST digit must be 6, 7, 8 or 9 (other first digits are not accepted).
function cleanMobile(v) {
  return String(v || '').replace(/\D/g, '').replace(/^[0-5]+/, '').slice(0, 10);
}

// Keep only the part before "@" (people sometimes paste the whole address).
function cleanLocal(v) {
  return String(v || '').split('@')[0].replace(/[^a-zA-Z0-9._-]/g, '');
}

// Email box with the company domain shown as a blue chip at the end — the user only types the name.
function DomainEmailInput({ value, onChange, placeholder = 'name', autoFocus = false, onFocus }) {
  return (
    <div className="w-full flex items-stretch border border-ink-200 bg-white rounded-lg overflow-hidden focus-within:border-brand-500 focus-within:ring-1 focus-within:ring-brand-500">
      <input
        required
        autoFocus={autoFocus}
        autoComplete="username"
        value={value}
        onFocus={onFocus}
        onChange={(e) => onChange(cleanLocal(e.target.value))}
        placeholder={placeholder}
        className="flex-1 min-w-0 bg-transparent px-3 py-2 text-sm text-ink-900 placeholder:text-ink-400 outline-none focus:outline-none focus-visible:outline-none"
      />
      <span className="flex items-center px-3 text-sm text-ink-500 bg-ink-50 border-l border-ink-200 select-none whitespace-nowrap">
        {DOMAIN}
      </span>
    </div>
  );
}

// Small round back arrow shown on the "forgot password" screens.
function LoginBackArrow({ onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label="Go back"
      title="Back"
      className="mb-3 inline-flex items-center justify-center w-[29px] h-[29px] rounded-full border border-ink-200 bg-white text-ink-700 shadow-sm hover:bg-ink-50 active:bg-brand-500 active:border-brand-500 active:text-white focus:outline-none focus-visible:bg-brand-500 focus-visible:border-brand-500 focus-visible:text-white transition-colors"
    >
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.25" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4">
        <path d="M19 12H5" />
        <path d="M12 19l-7-7 7-7" />
      </svg>
    </button>
  );
}

const STEPS = [
  'Register with your official work email',
  'An admin confirms you are an AxiotechX employee',
  'Sign in and start raising requests',
];

// mode: 'login' | 'register' | 'forgot-request' | 'forgot-verify'
export default function Login() {
  const [mode, setMode] = useState('login');
  const [form, setForm] = useState({ name: '', email: '', password: '', confirmPassword: '', mobile: '', role: 'Developer' });
  const [emailLocal, setEmailLocal] = useState('');
  const [loginLocal, setLoginLocal] = useState('');
  const [forgotLocal, setForgotLocal] = useState('');
  const [registrationFocus, setRegistrationFocus] = useState('');
  const [forgot, setForgot] = useState({ email: '', otp: '', newPassword: '', confirmPassword: '' });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const { login } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();

  function set(k, v) { setForm((f) => ({ ...f, [k]: v })); setError(''); }
  function setForgotField(k, v) { setForgot((f) => ({ ...f, [k]: v })); setError(''); }

  function switchMode(next) {
    setMode(next);
    setError('');
    setRegistrationFocus('');
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      if (mode === 'login') {
        await login(`${loginLocal}${DOMAIN}`, form.password);
        navigate('/');
      } else if (mode === 'register') {
        if (!form.name.trim()) {
          setRegistrationFocus('name');
          setError('Please enter your full name.');
          setLoading(false);
          return;
        }
        if (!emailLocal.trim()) {
          setRegistrationFocus('email');
          setError('Please enter your company email address.');
          setLoading(false);
          return;
        }
        if (!form.email.trim().toLowerCase().endsWith(DOMAIN)) {
          setRegistrationFocus('email');
          setError('Only @axiotechx.com email addresses can register.');
          setLoading(false);
          return;
        }
        if (!/^[6-9]\d{9}$/.test(form.mobile)) {
          setRegistrationFocus('mobile');
          setError('Enter a valid 10-digit mobile number starting with 6, 7, 8 or 9.');
          setLoading(false);
          return;
        }
        if (!passwordValid(form.password)) {
          setRegistrationFocus('password');
          setError(PASSWORD_RULE_MESSAGE);
          setLoading(false);
          return;
        }
        if (form.password !== form.confirmPassword) {
          setRegistrationFocus('confirmPassword');
          setError("Passwords don't match.");
          setLoading(false);
          return;
        }
        await authService.register(form.name, form.email, form.password, form.mobile, form.role);
        toast.success('Registration submitted — an admin will approve your account.');
        setMode('login');
        setLoginLocal(emailLocal);
        setEmailLocal('');
        setForm((f) => ({ ...f, name: '', email: '', password: '', confirmPassword: '', mobile: '', role: 'Developer' }));
      } else if (mode === 'forgot-request') {
        await authService.requestPasswordReset(`${forgotLocal}${DOMAIN}`);
        toast.success('If that email is registered, a reset code has been sent to it.');
        setMode('forgot-verify');
      } else if (mode === 'forgot-verify') {
        if (!passwordValid(forgot.newPassword)) {
          setError(PASSWORD_RULE_MESSAGE);
          setLoading(false);
          return;
        }
        if (forgot.newPassword !== forgot.confirmPassword) {
          setError("Passwords don't match.");
          setLoading(false);
          return;
        }
        await authService.resetPassword(`${forgotLocal}${DOMAIN}`, forgot.otp, forgot.newPassword);
        toast.success('Password updated — sign in with your email.');
        setLoginLocal(forgotLocal);
        setForm((f) => ({ ...f, password: '' }));
        setForgotLocal('');
        setForgot({ email: '', otp: '', newPassword: '', confirmPassword: '' });
        setMode('login');
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  const titles = {
    login: 'Welcome back',
    register: 'Create your account',
    'forgot-request': 'Reset your password',
    'forgot-verify': 'Enter your code',
  };
  const subtitles = {
    login: 'Sign in with your work account.',
    register: 'New accounts require admin approval.',
    'forgot-request': "We'll email a one-time code to your account's email address.",
    'forgot-verify': `Enter the code we sent to ${forgotLocal ? forgotLocal + DOMAIN : 'your email'} and choose a new password.`,
  };
  const showTabs = mode === 'login' || mode === 'register';

  return (
    <div className="min-h-screen relative overflow-hidden bg-[#0B1030]">
      {/* Original gradient background */}
      <div className="pointer-events-none absolute inset-0">
        <div className="absolute inset-0 bg-gradient-to-br from-[#2E4CDB] via-[#5A31D8] to-[#0B1030]" />
        <div className="absolute -top-24 -left-24 h-96 w-96 rounded-full bg-[#8B5CF6] opacity-40 blur-3xl" />
        <div className="absolute -bottom-32 -right-16 h-[28rem] w-[28rem] rounded-full bg-[#22D3EE] opacity-30 blur-3xl" />
        <div className="absolute top-1/3 right-1/4 h-72 w-72 rounded-full bg-[#F472B6] opacity-20 blur-3xl" />
      </div>

      <div className="relative min-h-screen grid lg:grid-cols-2">
        {/* ───────────── Left: brand panel ───────────── */}
        <aside className="px-6 pt-8 pb-2 sm:px-10 lg:px-16 lg:py-16 flex flex-col justify-center text-white">
          <div className="flex items-center gap-2.5">
            <div className="h-10 w-10 rounded-xl bg-[#2563EB] flex items-center justify-center text-white font-bold shadow-lg shadow-blue-900/30">OPS</div>
            <span className="font-extrabold text-2xl text-white tracking-tight">OPSFlow</span>
          </div>

          <h2 className="mt-8 lg:mt-12 text-3xl sm:text-4xl lg:text-5xl font-extrabold leading-[1.2] text-white">
            Raise requests with details. Get them done faster.
          </h2>
          <p className="mt-4 lg:mt-5 max-w-xl text-base lg:text-lg leading-relaxed text-white/75">
            Built for AxiotechX teams. Every deployment, access and issue request is tracked from draft to decision.
          </p>

          <ol className="hidden lg:block mt-10 space-y-4">
            {STEPS.map((text, i) => (
              <li key={text} className="flex items-center gap-3.5">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white/15 border border-white/30 text-sm font-bold text-white">
                  {i + 1}
                </span>
                <span className="text-base text-white/90">{text}</span>
              </li>
            ))}
          </ol>
        </aside>

        {/* ───────────── Right: sign in / register card ───────────── */}
        <main className="flex items-center justify-center px-4 py-8 sm:px-8">
          <div className="w-full max-w-md bg-white/95 backdrop-blur border border-white/40 rounded-2xl shadow-2xl p-6">
            {showTabs ? (
              <div className="grid grid-cols-2 overflow-hidden rounded-lg border border-ink-200 bg-ink-50" role="tablist">
                {[['login', 'Sign In'], ['register', 'Register']].map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={mode === key}
                    onClick={() => switchMode(key)}
                    className={`py-2.5 text-sm font-semibold transition-colors ${
                      mode === key
                        ? 'bg-gradient-to-r from-brand-500 to-[#8B5CF6] text-white'
                        : 'text-ink-600 hover:bg-ink-100'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            ) : (
              <LoginBackArrow onClick={() => switchMode(mode === 'forgot-verify' ? 'forgot-request' : 'login')} />
            )}

            <h1 className="mt-5 text-xl font-semibold text-ink-900">{titles[mode]}</h1>
            <p className="text-sm text-ink-400 mt-0.5 mb-5">{subtitles[mode]}</p>

          <form onSubmit={handleSubmit} className="space-y-3.5">
            {mode === 'login' && (
              <>
                <div>
                  <label className={labelCls}>Work email</label>
                  <DomainEmailInput value={loginLocal} onChange={(v) => { setLoginLocal(v); setError(''); }} placeholder="name" autoFocus />
                </div>
                <div>
                  <label className={labelCls}>Password</label>
                  <PasswordInput value={form.password} onChange={(e) => set('password', e.target.value)} autoComplete="current-password" />
                </div>
              </>
            )}

            {mode === 'register' && (
              <>
                <div>
                  <label className={labelCls}>Full name</label>
                  <input
                    required
                    value={form.name}
                    onFocus={() => setRegistrationFocus('name')}
                    onChange={(e) => set('name', e.target.value)}
                    placeholder="First and last name"
                    className={fieldCls}
                  />
                  {registrationFocus === 'name' && (
                    <p className="text-[11px] text-ink-400 mt-1">Enter your first and last name.</p>
                  )}
                </div>
                <div>
                  <label className={labelCls}>Work email</label>
                  <DomainEmailInput
                    value={emailLocal}
                    placeholder="name"
                    onFocus={() => setRegistrationFocus('email')}
                    onChange={(v) => {
                      setEmailLocal(v);
                      set('email', v ? `${v}${DOMAIN}` : '');
                    }}
                  />
                  {registrationFocus === 'email' && (
                    <>
                      <p className="text-[11px] text-ink-400 mt-1">Only @axiotechx.com email addresses can register.</p>
                      <p className="text-[11px] mt-1.5 rounded-md bg-amber-50 border border-amber-200 text-amber-800 px-2 py-1.5">
                        ⚠️ Please enter your email correctly. Approval updates, notifications and password-reset codes are sent to this address — if it is wrong, you will not receive them.
                      </p>
                    </>
                  )}
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <label className={labelCls}>Mobile number</label>
                    <input
                      required
                      type="tel"
                      inputMode="numeric"
                      maxLength={10}
                      value={form.mobile}
                      onFocus={() => setRegistrationFocus('mobile')}
                      onChange={(e) => set('mobile', cleanMobile(e.target.value))}
                      placeholder="10-digit number"
                      className={fieldCls}
                    />
                    {registrationFocus === 'mobile' && (
                      <p className={`text-[11px] mt-1 ${form.mobile && form.mobile.length < 10 ? 'text-red-600' : 'text-ink-400'}`}>
                        {form.mobile && form.mobile.length < 10
                          ? `Enter all 10 digits (${form.mobile.length}/10).`
                          : 'Must be 10 digits and start with 6, 7, 8 or 9.'}
                      </p>
                    )}
                  </div>
                  <div>
                    <label className={labelCls}>Role</label>
                    <select
                      required
                      value={form.role}
                      onFocus={() => setRegistrationFocus('role')}
                      onChange={(e) => set('role', e.target.value)}
                      className={`${fieldCls} bg-white`}
                    >
                      <option value="Developer">Developer (DEV)</option>
                      <option value="QA">QA</option>
                      <option value="Manager">Manager</option>
                      <option value="DevOps">DevOps</option>
                    </select>
                    {registrationFocus === 'role' && (
                      <p className="text-[11px] text-ink-400 mt-1">The role you're requesting — an admin confirms it on approval.</p>
                    )}
                  </div>
                </div>
                <div>
                  <label className={labelCls}>Password</label>
                  <PasswordInput
                    value={form.password}
                    onFocus={() => setRegistrationFocus('password')}
                    onChange={(e) => set('password', e.target.value)}
                    autoComplete="new-password"
                  />
                  {registrationFocus === 'password' && <PasswordRules password={form.password} />}
                </div>
                <div>
                  <label className={labelCls}>Re-enter password</label>
                  <PasswordInput
                    value={form.confirmPassword}
                    placeholder="Re-enter password"
                    onFocus={() => setRegistrationFocus('confirmPassword')}
                    onChange={(e) => set('confirmPassword', e.target.value)}
                    autoComplete="new-password"
                  />
                  {registrationFocus === 'confirmPassword' && (
                    <p className={`text-[11px] mt-1 ${form.confirmPassword === form.password ? 'text-green-600' : 'text-red-600'}`}>
                      {form.confirmPassword
                        ? form.confirmPassword === form.password ? '✓ Passwords match' : "✗ Passwords don't match"
                        : 'Re-enter the same password to confirm it.'}
                    </p>
                  )}
                </div>
              </>
            )}

            {mode === 'forgot-request' && (
              <div>
                <label className={labelCls}>Work email</label>
                <DomainEmailInput value={forgotLocal} onChange={(v) => { setForgotLocal(v); setError(''); }} placeholder="name" autoFocus />
              </div>
            )}

            {mode === 'forgot-verify' && (
              <>
                <div>
                  <label className={labelCls}>6-digit code</label>
                  <input
                    required
                    value={forgot.otp}
                    onChange={(e) => setForgotField('otp', e.target.value)}
                    inputMode="numeric"
                    maxLength={6}
                    placeholder="123456"
                    className={`${fieldCls} tracking-[0.3em] text-center font-mono`}
                  />
                </div>
                <div>
                  <label className={labelCls}>New password</label>
                  <PasswordInput value={forgot.newPassword} placeholder="New password" onChange={(e) => setForgotField('newPassword', e.target.value)} autoComplete="new-password" />
                  <PasswordRules password={forgot.newPassword} />
                </div>
                <div>
                  <label className={labelCls}>Confirm new password</label>
                  <PasswordInput value={forgot.confirmPassword} placeholder="Confirm new password" onChange={(e) => setForgotField('confirmPassword', e.target.value)} autoComplete="new-password" />
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    setError('');
                    try { await authService.requestPasswordReset(`${forgotLocal}${DOMAIN}`); toast.success('A new code has been sent.'); }
                    catch (err) { setError(err.message); }
                  }}
                  className="text-xs text-brand-600 hover:text-brand-700 font-medium"
                >
                  Didn't get a code? Resend
                </button>
              </>
            )}

            {error && <div className="text-xs text-danger-text bg-danger-bg rounded-lg px-3 py-2">{error}</div>}

            <Button type="submit" loading={loading} size="lg" className="w-full !bg-gradient-to-r !from-brand-500 !to-[#8B5CF6] hover:!opacity-90">
              {mode === 'login' && 'Sign In'}
              {mode === 'register' && 'Submit registration'}
              {mode === 'forgot-request' && 'Send code'}
              {mode === 'forgot-verify' && 'Update password'}
            </Button>
          </form>

          {mode === 'login' && (
            <div className="mt-4 text-right">
              <button
                type="button"
                onClick={() => switchMode('forgot-request')}
                className="text-xs text-brand-600 hover:text-brand-700 font-medium"
              >
                Forgot password?
              </button>
            </div>
          )}
          </div>
        </main>
      </div>
    </div>
  );
}