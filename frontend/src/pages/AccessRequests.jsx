import { useEffect, useMemo, useState } from 'react';
import { useStatusFilter } from '../hooks/useStatusFilter';
import BackArrow from '../components/ui/BackArrow';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { isRequesterRole, isWriteAccess } from '../constants/roles';
import { useToast } from '../context/ToastContext';
import { accessService } from '../api/accessService';
import { ENVIRONMENTS, DEFAULT_ENVIRONMENT } from '../constants/environments';
import Card from '../components/ui/Card';
import Button from '../components/ui/Button';
import Modal from '../components/ui/Modal';
import { StatusBadge, RecordIdBadge } from '../components/ui/Badge';
import { SkeletonRow } from '../components/ui/Skeleton';
import EmptyState from '../components/ui/EmptyState';
import ErrorState from '../components/ui/ErrorState';
import EmailNotifyFooter, { useEmailNotify, useEmailRecipients, emailResultText } from '../components/ui/EmailRecipients';
import { countWords, DatePicker, WordLimitTextarea } from '../components/ui/FormBits';
import { Field, inputCls } from './DeploymentRequests';
import { useVoiceForm } from '../voice/useVoiceForm';
import { voiceForms } from '../voice/voiceForms';
import { formatIndiaDateTime, indiaDateInputValue, parseIndiaDateTimeInput } from '../utils/indiaTime';

const STATUS_FILTERS = [
  'PENDING_MANAGER',
  'REQUESTED',
  'APPROVED',
  'IN_PROGRESS',
  'ACCESS_GIVEN',
  'REJECTED'
];

// Fixed Access Type options for the request form (kept as-is per spec,
// independent of whatever is seeded in the ACCESS_TYPE config table).
const ACCESS_TYPES = [
  'AWS',
  'S3',
  'RDS',
  'IAM',
  'Database',
  'Server / EC2',
  'Kubernetes',
  'CI/CD',
  'Monitoring',
  'Cloud Console',
  'Other'
];

// Structured Access Level options (replaces the old free-text
// "Permission Needed" input with a fixed dropdown).
const ACCESS_LEVELS = [
  'Read Only',
  'Read / Write',
];

// Duration (Days) options — includes a "Custom" entry so the user can
// type any exact number of days instead of only picking a preset.
const DURATION_DAY_OPTIONS = [1, 3, 7, 15, 30, 60, 90];

function addDaysToNowLocal(days) {
  const future = parseIndiaDateTimeInput(`${indiaDateInputValue()}T12:00`);
  future.setUTCDate(future.getUTCDate() + days);
  const pad = (value) => String(value).padStart(2, '0');
  return `${future.getUTCFullYear()}-${pad(future.getUTCMonth() + 1)}-${pad(future.getUTCDate())}`;
}

function daysBetweenDates(startDate, endDate) {
  const toUtcDay = (value) => {
    const [year, month, day] = value.split('-').map(Number);
    return Date.UTC(year, month - 1, day);
  };
  return Math.round((toUtcDay(endDate) - toUtcDay(startDate)) / 86400000);
}

function getCurrentDateTime() {
  return formatIndiaDateTime(new Date(), { month: '2-digit' });
}

function getCurrentDateLocal() {
  return indiaDateInputValue();
}

export default function AccessRequests() {
  const [params, setParams] = useSearchParams();
  const statusFilter = useStatusFilter(params, setParams);
  const [records, setRecords] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [createOpen, setCreateOpen] = useState(false);
  const navigate = useNavigate();
  const { config, refreshConfig, user } = useAuth();
  const isRequester = isRequesterRole(user?.role);

  async function load() {
    setLoading(true);
    setError(null);

    try {
      setRecords(await accessService.list());
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    // Pick up applications an admin may have just added.
    refreshConfig?.();
    // Refresh when the voice assistant changes a status.
    const refresh = () => load();
    window.addEventListener('opsflow:data-changed', refresh);
    return () => window.removeEventListener('opsflow:data-changed', refresh);
  }, []);

  // Dashboard "+ New" menu links here with ?new=1 — open the create form.
  useEffect(() => {
    if (params.get('new') === '1') {
      if (true) setCreateOpen(true);
      const next = new URLSearchParams(params);
      next.delete('new');
      setParams(next, { replace: true });
    }
  }, [params]);

  const appFilter = params.get('app') || '';
  const selectedStatus = statusFilter.selected.length > 1
    ? '__multiple__'
    : statusFilter.selected[0] || '';
  function changeApp(value) {
    const next = new URLSearchParams(params);
    if (value) next.set('app', value);
    else next.delete('app');
    setParams(next);
  }
  const appOptions = useMemo(() => {
    const names = [...(config?.applications || [])];
    records.forEach((r) => {
      if (r.Project && !names.some((name) => name.toLowerCase() === String(r.Project).toLowerCase())) {
        names.push(r.Project);
      }
    });
    return names;
  }, [config, records]);

  const filtered = useMemo(
    () => records.filter((r) =>
      statusFilter.matches(r.Status) &&
      (!appFilter || String(r.Project || '').toLowerCase() === appFilter.toLowerCase())
    ),
    [records, statusFilter.selected, appFilter]
  );

  function expiryLabel(r) {
    if (r.Status !== 'ACCESS_GIVEN' || !r.ExpiryDate) return null;

    const days = Math.ceil(
      (new Date(r.ExpiryDate).getTime() - Date.now()) / 86400000
    );

    if (days <= 0) {
      return (
        <span className="text-xs font-semibold text-danger">
          Expired
        </span>
      );
    }

    return (
      <span
        className={`text-xs font-semibold ${
          days <= 10 ? 'text-warning' : 'text-ink-400'
        }`}
      >
        {days} days remaining
      </span>
    );
  }

  return (
    <div className="space-y-5 animate-fade-in">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-ink-900 flex items-center gap-3">
            <BackArrow />{isRequester ? 'My Access Requests' : 'Access Requests'}
          </h1>

          <p className="text-sm text-ink-400 mt-0.5">
            {isRequester
              ? 'Only the access requests you raised are shown here.'
              : 'RDS, IAM, EC2, S3, and other access grants.'}
          </p>
        </div>

        <Button onClick={() => setCreateOpen(true)}>
          + New Access Request
        </Button>
      </div>

      <div className="flex flex-wrap items-center gap-2 pb-1">
        <select
          value={selectedStatus}
          onChange={(e) => statusFilter.setStatus(e.target.value)}
          aria-label="Filter by status"
          className="min-w-40 px-3 py-2 rounded-lg text-sm font-medium border border-ink-200 bg-white text-ink-700 focus:outline-none focus:border-brand-500"
        >
          <option value="">All statuses</option>
          {statusFilter.selected.length > 1 && <option value="__multiple__" disabled>Multiple statuses (saved filter)</option>}
          {STATUS_FILTERS.map(status => <option key={status} value={status}>{status === 'PENDING_MANAGER' ? 'Manager pending' : status.replaceAll('_', ' ')}</option>)}
        </select>
        <select
          value={appFilter}
          onChange={(e) => changeApp(e.target.value)}
          aria-label="Filter by application"
          title="Filter by application"
          className="min-w-48 px-3 py-2 rounded-lg text-sm font-medium border border-ink-200 bg-white text-ink-700 focus:outline-none focus:border-brand-500"
        >
          <option value="">All applications</option>
          {appOptions.map((application) => (
            <option key={application} value={application}>{application}</option>
          ))}
        </select>
      </div>

      {error ? (
        <ErrorState message={error} onRetry={load} />
      ) : (
        <Card className="overflow-hidden">
          <div className="divide-y divide-ink-100">
            {loading &&
              Array.from({ length: 5 }).map((_, i) => (
                <SkeletonRow key={i} />
              ))}

            {!loading && filtered.length === 0 && (
              <EmptyState
                icon="🔑"
                title="No access requests"
              />
            )}

            {!loading &&
              filtered.map(r => (
                <button
                  key={r['Record ID']}
                  onClick={() =>
                    navigate(`/access/${r['Record ID']}`)
                  }
                  className="w-full text-left px-4 py-3 flex flex-col md:flex-row md:items-center gap-1.5 md:gap-3 hover:bg-ink-50"
                >
                  <span className="md:w-32">
                    <RecordIdBadge id={r['Record ID']} />
                  </span>

                  <span className="flex-1 text-sm text-ink-900 font-medium">
                    {r.AccessType}{' '}
                    <span className="text-ink-400 font-normal">
                      · {r.Project} · {r.Environment}
                    </span>
                  </span>

                  {r.ManagerRequired && (
                    <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-orange-50 text-orange-700 border border-orange-200">
                      Read / Write
                    </span>
                  )}

                  {expiryLabel(r)}

                  <span className="md:w-32">
                    <StatusBadge status={r.Status} />
                  </span>
                </button>
              ))}
          </div>
        </Card>
      )}

      <CreateAccessModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={load}
        config={config}
      />
    </div>
  );
}

function emptyAccessForm() {
  return {
    accessType: '',
    customAccessType: '',
    project: '',
    otherProject: '',
    environment: DEFAULT_ENVIRONMENT,
    requestedDateTime: getCurrentDateTime(),
    userResource: '',
    accessLevel: 'Read Only',
    customAccessLevel: '',
    durationDays: 7,
    customDays: '',
    applicationPurpose: '',
    reason: '',
    expiryDate: addDaysToNowLocal(7)
  };
}

/* Shown the moment "Read / Write" is picked: explains the extra Manager step. */
function WriteAccessNotice({ open, managers, onOk, onUseReadOnly }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-[100] flex items-center justify-center p-4" role="alertdialog" aria-modal="true"
      aria-labelledby="write-notice-title">
      <div className="absolute inset-0 bg-slate-900/40" onClick={onOk} />
      <div className="relative w-full max-w-md rounded-2xl bg-white shadow-2xl border border-amber-200 overflow-hidden">
        <div className="px-5 py-4 bg-amber-50 border-b border-amber-200 flex items-center gap-3">
          <span className="text-2xl" aria-hidden>🔏</span>
          <h3 id="write-notice-title" className="text-base font-bold text-amber-900">Read / Write needs Manager approval</h3>
        </div>
        <div className="px-5 py-4 space-y-3 text-sm text-ink-700">
          <p>
            A <b>Read / Write</b> access request is approved by a <b>Manager</b> first.
            Admins cannot act on it until a Manager approves.
          </p>
          <ol className="list-decimal pl-5 space-y-1 text-ink-600">
            <li>You submit the request — the Manager(s) get an email automatically.</li>
            <li>A Manager approves or rejects it.</li>
            <li>After the Manager approves, an Admin grants the access as usual.</li>
          </ol>
          {managers.length > 0 ? (
            <p className="text-xs text-ink-500">
              Added to <b>To</b> automatically: {managers.map((m) => m.name).join(', ')}
            </p>
          ) : (
            <p className="text-xs text-danger">
              There is no active Manager yet, so a Read / Write request cannot be submitted. Ask an admin to add a Manager.
            </p>
          )}
        </div>
        <div className="px-5 py-3 bg-ink-50 flex justify-end gap-2">
          <Button type="button" variant="secondary" onClick={onUseReadOnly}>Use Read Only</Button>
          <Button type="button" onClick={onOk}>OK, continue</Button>
        </div>
      </div>
    </div>
  );
}

function CreateAccessModal({
  open,
  onClose,
  onCreated,
  config
}) {
  const toast = useToast();
  const [requestKind, setRequestKind] = useState('');

  const [form, setForm] = useState({
    accessType: '',
    customAccessType: '',
    project: '',
    otherProject: '',
    environment: DEFAULT_ENVIRONMENT,
    requestedDateTime: getCurrentDateTime(),
    userResource: '',
    accessLevel: 'Read Only',
    customAccessLevel: '',
    durationDays: 7,
    customDays: '',
    applicationPurpose: '',
    reason: '',
    expiryDate: addDaysToNowLocal(7)
  });

  const email = useEmailNotify(open, { mandatory: true });
  const { user } = useAuth();
  const { people } = useEmailRecipients(open);
  const applicationProject = form.project === '__other__' ? form.otherProject.trim() : form.project;

  const [loading, setLoading] = useState(false);
  const [writeNoticeOpen, setWriteNoticeOpen] = useState(false);

  // Read / Write: every Manager goes in To automatically (the server also guarantees this).
  const isWrite = requestKind === 'server' && isWriteAccess(form.accessLevel);
  const managers = useMemo(
    () => people.filter((p) => p.role === 'Manager' && p.id !== user?.id),
    [people, user?.id]
  );
  const managerIds = managers.map((m) => m.id).join(',');
  useEffect(() => {
    // A Manager's own request skips the Manager step, so nobody is added for them.
    if (!open || managers.length === 0 || user?.role === 'Manager') return;
    const ids = managers.map((m) => m.id);
    if (isWrite) {
      const missing = ids.filter((id) => !email.to.includes(id));
      if (missing.length) {
        email.setTo([...email.to, ...missing]);
        email.setCc(email.cc.filter((id) => !ids.includes(id)));
      }
    } else if (ids.some((id) => email.to.includes(id))) {
      const defaults = config?.applicationEmailDefaults?.[form.project]?.to || [];
      email.setTo(email.to.filter((id) => !ids.includes(id) || defaults.includes(id)));
    }
  }, [open, isWrite, managerIds, email.to.join(','), form.project]); // eslint-disable-line react-hooks/exhaustive-deps

  function setAccessLevel(value) {
    set('accessLevel', value);
    if (isWriteAccess(value) && user?.role !== 'Manager') setWriteNoticeOpen(true);
  }

  // Update current date/time whenever the modal is opened
  useEffect(() => {
    if (open) {
      setRequestKind('');
      const currentDisplayDateTime = getCurrentDateTime();

      setForm(f => ({
        ...f,
        requestedDateTime: currentDisplayDateTime,
        expiryDate: addDaysToNowLocal(
          f.durationDays === 'Custom' ? Number(f.customDays) || 0 : f.durationDays
        )
      }));
    }
  }, [open]);

  // Picking a preset number of days recalculates the expiry date
  // automatically. Picking "Custom" reveals a free-entry days input.
  function setDurationDays(value) {
    const days = value === 'Custom' ? Number(form.customDays) || 0 : Number(value);

    setForm(f => ({
      ...f,
      durationDays: value,
      expiryDate: addDaysToNowLocal(days)
    }));
  }

  // Free typing in the custom-days box also recalculates the expiry date live.
  function setCustomDays(value) {
    const days = Number(value) || 0;

    setForm(f => ({
      ...f,
      customDays: value,
      expiryDate: days > 0 ? addDaysToNowLocal(days) : f.expiryDate
    }));
  }

  function setExpiryDate(value) {
    if (!value) {
      set('expiryDate', '');
      return;
    }
    const days = daysBetweenDates(getCurrentDateLocal(), value);
    setForm(f => ({
      ...f,
      expiryDate: value,
      durationDays: 'Custom',
      customDays: String(days)
    }));
  }

  function set(k, v) {
    setForm(f => ({
      ...f,
      [k]: v
    }));
  }

  // Voice assistant ("Hello Ops, I need access to S3") fills this form while it is open.
  // It can never submit: only the Submit Request button does that.
  useVoiceForm('ACCESS', {
    open,
    form,
    reset: () => setForm(emptyAccessForm()),
    close: onClose,
    apply: (patch) =>
      setForm(f => {
        const next = { ...f, ...patch };
        if ('durationDays' in patch || 'customDays' in patch) {
          const days =
            next.durationDays === 'Custom' ? Number(next.customDays) || 0 : Number(next.durationDays);
          if (days > 0) next.expiryDate = addDaysToNowLocal(days);
        }
        return next;
      })
  });

  async function submit(e) {
    e.preventDefault();

    if (form.accessLevel === 'Custom' && !form.customAccessLevel.trim()) {
      toast.error('Please describe the custom access level needed.');
      return;
    }

    if (form.durationDays === 'Custom' && !(Number(form.customDays) > 0)) {
      toast.error('Please enter a valid number of days.');
      return;
    }

    const isApplicationRequest = requestKind === 'application';

    if (!isApplicationRequest && !form.accessType) {
      toast.error('Access Type is required.');
      return;
    }

    if (!isApplicationRequest && form.accessType === 'Other' && !form.customAccessType.trim()) {
      toast.error('Please specify the access type.');
      return;
    }

    if (isApplicationRequest && !form.applicationPurpose) {
      toast.error('Please choose why this application is needed.');
      return;
    }

    if (!(isApplicationRequest ? applicationProject : form.project)) {
      toast.error('Project / App is required.');
      return;
    }

    if (!isApplicationRequest && !form.userResource.trim()) {
      toast.error('User / Resource is required.');
      return;
    }

    if (!form.reason.trim()) {
      toast.error('Reason is required.');
      return;
    }

    if (countWords(form.reason) > 250) {
      toast.error('Reason must be 250 words or fewer.');
      return;
    }

    if (!form.expiryDate) {
      toast.error('Please set an expiry date.');
      return;
    }

    if (form.expiryDate < getCurrentDateLocal()) {
      toast.error('Expiry date cannot be in the past.');
      return;
    }

    const emailError = email.validate();
    if (emailError) {
      toast.error(emailError);
      return;
    }

    setLoading(true);

    // "Access Level" is the structured replacement for the old free-text
    // "Permission Needed" field, so it's sent to the backend under the
    // same `permission` key the API/DB already expects.
    const permission = isApplicationRequest
      ? form.applicationPurpose
      : form.accessLevel === 'Custom'
        ? `Custom - ${form.customAccessLevel.trim()}`
        : form.accessLevel;

    const payload = {
      ...form,
      accessType: isApplicationRequest
        ? 'Application'
        : form.accessType === 'Other'
          ? form.customAccessType.trim()
          : form.accessType,
      project: isApplicationRequest ? applicationProject : form.project,
      userResource: isApplicationRequest ? applicationProject : form.userResource,
      permission
    };

    try {
      const res = await accessService.create(payload, email.options());

      toast.success(
        res.managerApprovalRequired
          ? `${res.record['Record ID']} created and sent to the Manager for approval.${emailResultText(res)}`
          : `${res.record['Record ID']} created.${emailResultText(res)}`
      );

      voiceForms.submitted('ACCESS', res.record['Record ID']);
      onCreated();
      onClose();
      email.reset();

      const currentDisplayDateTime = getCurrentDateTime();

      setForm({
        accessType: '',
        customAccessType: '',
        project: '',
        otherProject: '',
        environment: DEFAULT_ENVIRONMENT,
        requestedDateTime: currentDisplayDateTime,
        userResource: '',
        accessLevel: 'Read Only',
        customAccessLevel: '',
        durationDays: 7,
        customDays: '',
        applicationPurpose: '',
        reason: '',
        expiryDate: addDaysToNowLocal(7)
      });
    } catch (err) {
      toast.error(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={requestKind === 'server' ? 'Service Access Request' : requestKind === 'application' ? 'Cloudflare Application Access Request' : 'New Access Request'}
      variant="brand"
      footer={
        requestKind ? (
          <EmailNotifyFooter email={email} open={open} application={applicationProject}>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="secondary" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" form="access-request-form" loading={loading}>
                Submit Request
              </Button>
            </div>
          </EmailNotifyFooter>
        ) : (
          <div className="flex justify-end">
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          </div>
        )
      }
    >
      {!requestKind ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <button
            type="button"
            onClick={() => setRequestKind('server')}
            className="rounded-xl border border-ink-200 p-6 text-left transition hover:border-brand-400 hover:bg-brand-50 focus:outline-none focus:ring-2 focus:ring-brand-500"
          >
            <span className="block text-base font-semibold text-ink-900">Service Access Request</span>
            <span className="mt-1 block text-sm text-ink-500">Request access to a server, database, cloud service, or other resource.</span>
          </button>
          <button
            type="button"
            onClick={() => setRequestKind('application')}
            className="rounded-xl border border-ink-200 p-6 text-left transition hover:border-brand-400 hover:bg-brand-50 focus:outline-none focus:ring-2 focus:ring-brand-500"
          >
            <span className="block text-base font-semibold text-ink-900">Cloudflare Application Access Request</span>
            <span className="mt-1 block text-sm text-ink-500">Request Cloudflare access to an application for testing or application use.</span>
          </button>
        </div>
      ) : (
      <form
        id="access-request-form"
        className="space-y-4"
        onSubmit={submit}
      >
        <button
          type="button"
          onClick={() => setRequestKind('')}
          className="text-sm font-medium text-brand-700 hover:text-brand-900"
        >
          ← Choose a different request type
        </button>

        {requestKind === 'server' ? (
        <>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">

          {/* Access Type */}
          <Field
            label="Access Type"
            required
          >
            <select
              required
              value={form.accessType}
              onChange={(e) =>
                set('accessType', e.target.value)
              }
              className={inputCls}
            >
              <option value="">
                Select…
              </option>

              {ACCESS_TYPES.map(a => (
                <option
                  key={a}
                  value={a}
                >
                  {a}
                </option>
              ))}
            </select>
          </Field>

          {/* Project / App */}
          <Field
            label="Project / App"
            required
          >
            <select
              required
              value={form.project}
              onChange={(e) =>
                set('project', e.target.value)
              }
              className={inputCls}
            >
              <option value="">
                Select…
              </option>

              {(config?.applications || []).map(a => (
                <option
                  key={a}
                  value={a}
                >
                  {a}
                </option>
              ))}
            </select>
          </Field>

          {/* Environment */}
          <Field
            label="Environment"
            required
          >
            <select
              value={form.environment}
              onChange={(e) =>
                set('environment', e.target.value)
              }
              className={inputCls}
            >
              {ENVIRONMENTS.map(e => (
                <option
                  key={e}
                  value={e}
                >
                  {e}
                </option>
              ))}
            </select>
          </Field>

          </div>

        {form.accessType === 'Other' && (
          <Field label="Specify Access Type" required>
            <input
              required
              value={form.customAccessType}
              onChange={(e) => set('customAccessType', e.target.value)}
              placeholder="Enter the access type"
              className={inputCls}
            />
          </Field>
        )}

        {/* User / Resource */}
        <Field
          label="User / Resource needing access"
          required
        >
          <input
            required
            value={form.userResource}
            onChange={(e) =>
              set('userResource', e.target.value)
            }
            className={inputCls}
          />
        </Field>
        </>
        ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <Field label="Application / Project" required>
              <select
                required
                value={form.project}
                onChange={(e) => set('project', e.target.value)}
                className={inputCls}
              >
              <option value="">Select…</option>
              {(config?.applications || []).map((application) => (
                <option key={application} value={application}>{application}</option>
              ))}
              <option value="__other__">Other…</option>
              </select>
            </Field>
            {form.project === '__other__' && (
              <Field label="Enter Application / Project" required>
                <input
                  required
                  value={form.otherProject}
                  onChange={(e) => set('otherProject', e.target.value)}
                  placeholder="Enter the application or project name"
                  className={inputCls}
                />
              </Field>
            )}
            <Field label="Environment" required>
              <select
                required
                value={form.environment}
                onChange={(e) => set('environment', e.target.value)}
                className={inputCls}
              >
                {ENVIRONMENTS.map((environment) => (
                  <option key={environment} value={environment}>{environment}</option>
                ))}
              </select>
            </Field>
          </div>
        </>
        )}

        {/* Access Level / Duration (Days) row (structured, replaces the
            old free-text "Permission Needed" input, and no more
            Temporary / Permanent — just number of days) */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">

          {/* Access Level */}
        {requestKind === 'server' ? (
          <Field
            label="Access Level"
            required
          >
            <select
              required
              value={form.accessLevel}
              onChange={(e) =>
                setAccessLevel(e.target.value)
              }
              className={inputCls}
            >
              {ACCESS_LEVELS.map(lvl => (
                <option
                  key={lvl}
                  value={lvl}
                >
                  {lvl}
                </option>
              ))}
            </select>
            {isWrite && (
              <p className="mt-1 text-[11px] font-medium text-amber-700">
                {user?.role === 'Manager'
                  ? 'You are a Manager, so this goes straight to the admins.'
                  : 'Needs Manager approval first. Managers are emailed automatically.'}
              </p>
            )}
          </Field>
          ) : (
            <Field label="Why do you need this application?" required>
              <select
                required
                value={form.applicationPurpose}
                onChange={(e) => set('applicationPurpose', e.target.value)}
                className={inputCls}
              >
                <option value="">Select…</option>
                <option value="Testing">Testing</option>
                <option value="Application access">Application access</option>
              </select>
            </Field>
          )}

          {/* Duration (Days) */}
          <Field
            label="Duration (Days)"
            required
          >
            <select
              required
              value={form.durationDays}
              onChange={(e) =>
                setDurationDays(
                  e.target.value === 'Custom' ? 'Custom' : Number(e.target.value)
                )
              }
              className={inputCls}
            >
              {DURATION_DAY_OPTIONS.map(d => (
                <option
                  key={d}
                  value={d}
                >
                  {d} {d === 1 ? 'day' : 'days'}
                </option>
              ))}

              <option value="Custom">
                Custom…
              </option>
            </select>
          </Field>

          <Field
            label="Expiry Date"
            required
          >
            <DatePicker
              value={form.expiryDate}
              min={getCurrentDateLocal()}
              onChange={setExpiryDate}
            />
          </Field>

        </div>

        {/* Custom access level detail - only shown when "Custom" is picked */}
        {requestKind === 'server' && form.accessLevel === 'Custom' && (
          <Field
            label="Describe Custom Access"
            required
          >
            <input
              required
              value={form.customAccessLevel}
              onChange={(e) =>
                set('customAccessLevel', e.target.value)
              }
              placeholder="e.g. Read/Write on S3 bucket only"
              className={inputCls}
            />
          </Field>
        )}

        {/* Custom days entry - only shown when Duration (Days) = Custom.
            Gives the user full freedom to type any exact number of days. */}
        {form.durationDays === 'Custom' && (
          <Field
            label="Enter Number of Days"
            required
          >
            <input
              type="number"
              min="1"
              required
              value={form.customDays}
              onChange={(e) =>
                setCustomDays(e.target.value)
              }
              placeholder="e.g. 45"
              className={inputCls}
            />
          </Field>
        )}

        {/* Reason */}
        <Field
          label="Reason"
          required
        >
          <WordLimitTextarea
            required
            limit={250}
            rows={3}
            value={form.reason}
            onChange={(value) => set('reason', value)}
            placeholder="Explain why this access is needed."
          />
        </Field>

      </form>
      )}

      <WriteAccessNotice
        open={open && requestKind === 'server' && writeNoticeOpen}
        managers={managers}
        onOk={() => setWriteNoticeOpen(false)}
        onUseReadOnly={() => { set('accessLevel', 'Read Only'); setWriteNoticeOpen(false); }}
      />
    </Modal>
  );
}