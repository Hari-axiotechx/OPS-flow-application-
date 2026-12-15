import { useEffect, useState } from 'react';
import BackArrow from '../components/ui/BackArrow';
import { useParams } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { accessService } from '../api/accessService';
import Card from '../components/ui/Card';
import Button from '../components/ui/Button';
import ConfirmDialog from '../components/ui/ConfirmDialog';
import Timeline from '../components/ui/Timeline';
import { StatusBadge } from '../components/ui/Badge';
import RejectionNotice from '../components/ui/RejectionNotice';
import { SkeletonCard } from '../components/ui/Skeleton';
import ErrorState from '../components/ui/ErrorState';
import { useEmailNotify, useEmailRecipients, emailResultText } from '../components/ui/EmailRecipients';
import { DL } from './DeploymentDetail';
import { formatIndiaDateTime } from '../utils/indiaTime';

export default function AccessDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const toast = useToast();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [dialog, setDialog] = useState(null);
  const [managerDialog, setManagerDialog] = useState(null);   // 'APPROVE' | 'REJECT' | null
  const emailOpen = !!dialog && ['ACCESS_GIVEN', 'REJECTED'].includes(dialog.newStatus);
  const email = useEmailNotify(emailOpen, { mandatory: true });
  const { people: mailPeople, loading: mailLoading } = useEmailRecipients(emailOpen);

  async function load() {
    setLoading(true); setError(null);
    try { setData(await accessService.get(id)); } catch (e) { setError(e.message); } finally { setLoading(false); }
  }
  useEffect(() => {
    load();
    // Refresh when the voice assistant changes a status.
    const refresh = () => load();
    window.addEventListener('opsflow:data-changed', refresh);
    return () => window.removeEventListener('opsflow:data-changed', refresh);
  }, [id]);

  useEffect(() => {
    if (!emailOpen || !data?.record || mailLoading || mailPeople.length === 0) return;
    const rec = data.record;
    const ids = mailPeople
      .filter((person) => person.id !== user?.id && (person.id === rec.RequesterID || person.admin))
      .map((person) => person.id);
    email.setTo(ids);
    email.setCc([]);
  }, [emailOpen, mailLoading, mailPeople.length, data?.record?.['Record ID']]); // eslint-disable-line react-hooks/exhaustive-deps

  async function doAction(newStatus, reason, emailOptions) {
    try {
      const result = await accessService.updateStatus(id, newStatus, reason, emailOptions);
      toast.success(`Status updated to ${newStatus.replaceAll('_', ' ')}.${emailResultText(result)}`);
      setDialog(null);
      load();
    }
    catch (e) { toast.error(e.message); }
  }
  async function managerDecide(decision, reason) {
    try {
      const result = await accessService.managerDecide(id, decision, reason);
      toast.success(
        decision === 'APPROVE'
          ? `Approved. The admins can now grant this access.${emailResultText(result)}`
          : `Rejected.${emailResultText(result)}`
      );
      setManagerDialog(null);
      window.dispatchEvent(new Event('opsflow:data-changed'));
      load();
    } catch (e) { toast.error(e.message); }
  }

  if (loading) return <div className="grid gap-4"><SkeletonCard /><SkeletonCard /></div>;
  if (error) return <ErrorState message={error} onRetry={load} />;

  const r = data.record;
  const isDevOps = user.role === 'DevOps';
  const isManager = user.role === 'Manager';
  const waitingManager = r.Status === 'PENDING_MANAGER';
  const actions = [];
  if (isManager && waitingManager && r.RequesterID !== user.id) {
    actions.push({ label: 'Approve Read / Write', variant: 'primary', onClick: () => setManagerDialog('APPROVE') });
    actions.push({ label: 'Reject', variant: 'danger', onClick: () => setManagerDialog('REJECT') });
  }
  if (isDevOps && waitingManager) {
    // Admin / DevOps can see it, but cannot act until a Manager approves.
    const why = 'Waiting for Manager approval — available after a Manager approves this Read / Write request.';
    actions.push({ label: 'Approve', variant: 'primary', disabled: true, title: why });
    actions.push({ label: 'Reject', variant: 'danger', disabled: true, title: why });
  }
  if (isDevOps && !waitingManager) {
    if (r.Status === 'REQUESTED') {
      actions.push({ label: 'Approve', variant: 'primary', onClick: () => doAction('APPROVED') });
      actions.push({ label: 'Reject', variant: 'danger', onClick: () => setDialog({ newStatus: 'REJECTED', title: 'Reject access request', requireReason: true, danger: true, confirmLabel: 'Reject' }) });
    }
    if (r.Status === 'APPROVED') actions.push({ label: 'Start Processing', variant: 'primary', onClick: () => doAction('IN_PROGRESS') });
    if (r.Status === 'IN_PROGRESS') actions.push({ label: 'Mark Access Given', variant: 'primary', onClick: () => setDialog({ newStatus: 'ACCESS_GIVEN', title: 'Mark access as given', description: 'Has the access been given to the requester? Do you want to mark it as Access Given?', confirmLabel: 'Yes', cancelLabel: 'No' }) });
  }
  const days = r.ExpiryDate ? Math.ceil((new Date(r.ExpiryDate).getTime() - Date.now()) / 86400000) : null;

  return (
    <div className="space-y-5 w-full max-w-none animate-fade-in">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-xl font-bold text-ink-900 font-mono flex items-center gap-3"><BackArrow />{r['Record ID']}</h1>
            <StatusBadge status={r.Status} />
          </div>
        </div>
        <div className="flex gap-2 flex-wrap">{actions.map(a => <Button key={a.label} variant={a.variant} size="sm" onClick={a.onClick} disabled={a.disabled} title={a.title}>{a.label}</Button>)}</div>
      </div>

      {r.ManagerRequired && waitingManager && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <span className="text-lg leading-none" aria-hidden>🔏</span>
          <div>
            <p className="font-semibold">Waiting for Manager approval</p>
            <p className="text-amber-800">
              {isManager && r.RequesterID !== user.id
                ? 'This Read / Write request needs your decision. After you approve, an admin can grant the access. Your decision is emailed automatically to the people the requester picked, the admins and the requester.'
                : isDevOps
                  ? 'This is a Read / Write request. The Approve / Reject buttons unlock after a Manager approves it.'
                  : 'This is a Read / Write request. A Manager must approve it first; then an admin grants the access.'}
            </p>
          </div>
        </div>
      )}
      {r.ManagerRequired && r.ManagerStatus === 'APPROVED' && r.Status === 'REQUESTED' && (
        <div className="rounded-xl border border-success/30 bg-success-bg px-4 py-3 text-sm text-success-text">
          <b>Manager approved</b>{r.ManagerName ? ` by ${r.ManagerName}` : ''}. {isDevOps ? 'You can now approve and grant this access.' : 'Now waiting for an admin to grant the access.'}
        </div>
      )}

      {r.Status === 'REJECTED' && <RejectionNotice reason={r.RejectionReason} />}

      {days !== null && r.Status === 'ACCESS_GIVEN' && (
        <div className={`text-sm rounded-lg px-3 py-2 inline-block ${days <= 3 ? 'bg-danger-bg text-danger-text' : days <= 10 ? 'bg-warning-bg text-warning-text' : 'bg-info-bg text-info-text'}`}>
          {days <= 0 ? 'Access has expired' : `${days} days remaining before expiry`}
        </div>
      )}

      <div className="grid lg:grid-cols-4 gap-5">
        <div className="lg:col-span-3 min-w-0 space-y-5">
          <Card className="p-5">
            <h3 className="text-sm font-semibold text-ink-900 mb-3">Request Details</h3>
            <dl className="grid grid-cols-2 gap-4 text-sm">
              <DL label="Access Type" value={r.AccessType || '—'} />
              <DL label="Project / App" value={r.Project || '—'} />
              <DL label="Environment" value={r.Environment || '—'} />
              <DL label={r.AccessType === 'Application' ? 'Application / Resource' : 'User / Resource'} value={r.UserResource} />
              <DL label={r.AccessType === 'Application' ? 'Application Purpose' : 'Permission Needed'} value={r.Permission} />
              <DL label="Expiry Date" value={r.ExpiryDate || 'No expiry'} />
              <DL label="Reason" value={r.Reason} span />
            </dl>
          </Card>
          <Card className="p-5">
            <h3 className="text-sm font-semibold text-ink-900 mb-3">Audit Timeline</h3>
            <Timeline entries={data.audit} />
          </Card>
        </div>
        <div className="min-w-0">
          <Card className="p-5">
            <h3 className="text-sm font-semibold text-ink-900 mb-3">Info</h3>
            <dl className="space-y-3 text-sm">
              <DL label="Requester" value={r.RequesterName ? `${r.RequesterName} (${r.RequesterID})` : r.RequesterID} />
              <DL label="Created" value={formatIndiaDateTime(r.CreatedAt)} />
              <DL label="Last Updated" value={formatIndiaDateTime(r.UpdatedAt)} />
            </dl>
          </Card>
          {r.ManagerRequired && (
            <Card className="p-5 mt-5">
              <h3 className="text-sm font-semibold text-ink-900 mb-3">Manager Approval</h3>
              <dl className="space-y-3 text-sm">
                <DL label="Access Level" value="Read / Write" />
                <DL label="Manager Decision" value={
                  r.ManagerStatus === 'APPROVED' ? 'Approved' : r.ManagerStatus === 'REJECTED' ? 'Rejected' : 'Pending'
                } />
                {r.ManagerStatus !== 'PENDING' && <DL label="Decided By" value={r.ManagerName || r.ManagerID || '—'} />}
                {r.ManagerAt && <DL label="Decided At" value={formatIndiaDateTime(r.ManagerAt)} />}
                {r.ManagerNote && <DL label="Manager Comment" value={r.ManagerNote} />}
              </dl>
            </Card>
          )}
        </div>
      </div>

      <ConfirmDialog open={!!dialog} onClose={() => setDialog(null)} onConfirm={(reason, emailOptions) => doAction(dialog.newStatus, reason, emailOptions)}
        email={emailOpen ? email : undefined}
        title={dialog?.title} description={dialog?.description} cancelLabel={dialog?.cancelLabel} requireReason={dialog?.requireReason} danger={dialog?.danger} confirmLabel={dialog?.confirmLabel} />

      <ConfirmDialog
        open={!!managerDialog}
        onClose={() => setManagerDialog(null)}
        onConfirm={(reason) => managerDecide(managerDialog, reason)}
        title={managerDialog === 'REJECT' ? 'Reject Read / Write request' : 'Approve Read / Write request'}
        description={managerDialog === 'REJECT'
          ? 'The request will be closed. The requester and the people they picked get an email with your reason.'
          : 'After you approve, an admin can grant this Read / Write access. An approval email (signed by you) goes automatically to the admins, the people the requester picked and the requester.'}
        requireReason={managerDialog === 'REJECT'}
        maxReasonLength={500}
        danger={managerDialog === 'REJECT'}
        confirmLabel={managerDialog === 'REJECT' ? 'Reject' : 'Approve'}
      />
    </div>
  );
}
