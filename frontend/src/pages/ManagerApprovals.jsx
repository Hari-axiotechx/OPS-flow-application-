import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import BackArrow from '../components/ui/BackArrow';
import { accessService } from '../api/accessService';
import { deploymentService } from '../api/deploymentService';
import Card from '../components/ui/Card';
import Button from '../components/ui/Button';
import { StatusBadge, RecordIdBadge } from '../components/ui/Badge';
import { SkeletonRow } from '../components/ui/Skeleton';
import EmptyState from '../components/ui/EmptyState';
import ErrorState from '../components/ui/ErrorState';
import { formatIndiaDateTime } from '../utils/indiaTime';

/**
 * Manager-only approvals for Read / Write access and deployments.
 */
const TABS = [
  { key: 'ALL', label: 'All approvals' },
  { key: 'PENDING', label: 'Waiting for me' },
  { key: 'APPROVED', label: 'Approved' },
  { key: 'REJECTED', label: 'Rejected' },
  { key: 'COMPLETED', label: 'Completed' },
];

const DECISION_STYLE = {
  PENDING: 'bg-warning-bg text-warning-text',
  APPROVED: 'bg-success-bg text-success-text',
  REJECTED: 'bg-danger-bg text-danger-text',
};

export function ManagerDecisionBadge({ status }) {
  if (!status) return null;
  const label = status === 'PENDING' ? 'Manager: pending' : status === 'APPROVED' ? 'Manager: approved' : 'Manager: rejected';
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold ${DECISION_STYLE[status] || 'bg-neutral-bg text-neutral-text'}`}>
      {label}
    </span>
  );
}

export default function ManagerApprovals() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.key === params.get('tab')) ? params.get('tab') : 'ALL';
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const [accessRows, deploymentRows] = await Promise.all([
        accessService.managerApprovals(),
        deploymentService.listManagerApprovals(),
      ]);
      setRows([
        ...accessRows.map((r) => ({ ...r, ApprovalType: 'ACCESS' })),
        ...deploymentRows.map((r) => ({ ...r, ApprovalType: 'DEPLOYMENT' })),
      ]);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const refresh = () => load();
    window.addEventListener('opsflow:data-changed', refresh);
    return () => window.removeEventListener('opsflow:data-changed', refresh);
  }, []);

  const counts = useMemo(() => {
    const c = { ALL: rows.length, PENDING: 0, APPROVED: 0, REJECTED: 0, COMPLETED: 0 };
    rows.forEach((r) => { if (c[r.ManagerStatus] !== undefined) c[r.ManagerStatus] += 1; });
    rows.forEach((r) => {
      if (
        (r.ApprovalType === 'DEPLOYMENT'
          && ['COMPLETED_SUCCESS', 'COMPLETED_FAILED', 'ROLLED_BACK'].includes(r.Status))
        || (r.ApprovalType === 'ACCESS' && r.Status === 'ACCESS_GIVEN')
      ) c.COMPLETED += 1;
    });
    return c;
  }, [rows]);

  const shown = useMemo(
    () => rows.filter((r) => {
      if (tab === 'ALL') return true;
      if (tab === 'COMPLETED') {
        return (r.ApprovalType === 'DEPLOYMENT'
          && ['COMPLETED_SUCCESS', 'COMPLETED_FAILED', 'ROLLED_BACK'].includes(r.Status))
          || (r.ApprovalType === 'ACCESS' && r.Status === 'ACCESS_GIVEN');
      }
      return r.ManagerStatus === tab;
    }),
    [rows, tab]
  );

  function setTab(key) {
    const next = new URLSearchParams(params);
    next.set('tab', key);
    setParams(next, { replace: true });
  }

  return (
    <div className="space-y-5 animate-fade-in">
      <div>
        <h1 className="text-xl font-bold text-ink-900 flex items-center gap-3">
          <BackArrow />Manager Approvals
        </h1>
        <p className="text-sm text-ink-400 mt-0.5">
          Read / Write access and deployment requests come to you first. An admin can act only after you approve.
        </p>
      </div>

      <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`shrink-0 px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
              tab === t.key ? 'bg-ink-900 text-white border-ink-900' : 'bg-white text-ink-600 border-ink-200 hover:bg-ink-50'
            }`}
          >
            {t.label}
            <span className={`ml-1.5 ${tab === t.key ? 'text-white/70' : 'text-ink-400'}`}>{counts[t.key]}</span>
          </button>
        ))}
      </div>

      {error ? (
        <ErrorState message={error} onRetry={load} />
      ) : (
        <Card className="overflow-hidden">
          <div className="hidden md:grid grid-cols-[120px_1.4fr_1fr_150px_150px_110px] gap-3 px-4 py-2.5 text-xs font-medium text-ink-400 bg-ink-50">
            <span>Request</span><span>Details</span><span>Requested by</span><span>Requested at</span><span>Status</span><span />
          </div>
          <div className="divide-y divide-ink-100">
            {loading && Array.from({ length: 4 }).map((_, i) => <SkeletonRow key={i} />)}

            {!loading && shown.length === 0 && (
              <EmptyState
                icon={tab === 'PENDING' ? '✅' : '🔐'}
                title={tab === 'PENDING' ? 'Nothing is waiting for your approval' : 'No requests here'}
              />
            )}

            {!loading && shown.map((r) => (
              <div
                key={r['Record ID']}
                onClick={() => navigate(`/${r.ApprovalType === 'DEPLOYMENT' ? 'deployments' : 'access'}/${r['Record ID']}`)}
                className="cursor-pointer px-4 py-3 grid grid-cols-1 md:grid-cols-[120px_1.4fr_1fr_150px_150px_110px] gap-1.5 md:gap-3 md:items-center hover:bg-ink-50"
              >
                <span><RecordIdBadge id={r['Record ID']} /></span>
                <span className="text-sm text-ink-900 font-medium min-w-0">
                  {r.ApprovalType === 'DEPLOYMENT' ? 'Deployment' : r.AccessType}
                  <span className="text-ink-400 font-normal"> · {r.Project} · {r.Environment}</span>
                  <span className="block text-xs text-ink-400 font-normal truncate" title={r.Reason || r.ApplicationChangeDetails}>
                    {r.ApprovalType === 'DEPLOYMENT' ? r.Component : `${r.UserResource} — ${r.Reason}`}
                  </span>
                </span>
                <span className="text-sm text-ink-700 truncate">{r.RequesterName || r.RequesterID}</span>
                <span className="text-xs text-ink-500">{formatIndiaDateTime(r.CreatedAt)}</span>
                <span className="flex flex-col items-start gap-1">
                  <ManagerDecisionBadge status={r.ManagerStatus} />
                  {r.ManagerStatus !== 'PENDING' && <StatusBadge status={r.Status} />}
                </span>
                <span className="md:text-right">
                  <Button
                    size="sm"
                    variant={r.ManagerStatus === 'PENDING' ? 'primary' : 'secondary'}
                    onClick={(e) => {
                      e.stopPropagation();
                      navigate(`/${r.ApprovalType === 'DEPLOYMENT' ? 'deployments' : 'access'}/${r['Record ID']}`);
                    }}
                  >
                    {r.ManagerStatus === 'PENDING' ? 'Review' : 'View'}
                  </Button>
                </span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
