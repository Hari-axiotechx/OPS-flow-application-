import { NavLink, useNavigate } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { isRequesterRole, canUseAwsIssues } from '../../constants/roles';
import { accessService } from '../../api/accessService';
import { deploymentService } from '../../api/deploymentService';
import { useNotifications } from '../../context/NotificationContext';
import Modal from '../ui/Modal';
import Button from '../ui/Button';

const NAV = [
  {
    to: '/',
    label: 'Dashboard',
    end: true,
    icon: (
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="w-5 h-5"
      >
        <rect
          x="3"
          y="3"
          width="7"
          height="7"
          rx="1"
        />

        <rect
          x="14"
          y="3"
          width="7"
          height="7"
          rx="1"
        />

        <rect
          x="3"
          y="14"
          width="7"
          height="7"
          rx="1"
        />

        <rect
          x="14"
          y="14"
          width="7"
          height="7"
          rx="1"
        />
      </svg>
    ),
  },

  {
    to: '/software-catalog',
    label: 'Software Catalog',
    icon: (
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
        <path d="M3 7l9-4 9 4v10l-9 4-9-4V7z" />
        <path d="M3 7l9 4 9-4M12 11v10M8 5l9 4" />
      </svg>
    ),
  },
  {
    to: '/deployments',
    label: 'Deployments',
    icon: (
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="w-5 h-5"
      >
        <path d="M12 2l4 8-4 12-4-12 4-8z" />
        <path d="M8 10H4" />
        <path d="M20 10h-4" />
        <path d="M9 14l-3 3" />
        <path d="M15 14l3 3" />
      </svg>
    ),
  },

  {
    to: '/access',
    label: 'Access Requests',
    icon: (
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="w-5 h-5"
      >
        <rect
          x="3"
          y="11"
          width="18"
          height="10"
          rx="2"
        />

        <path d="M7 11V8a5 5 0 0110 0v3" />

        <circle
          cx="12"
          cy="16"
          r="1"
        />
      </svg>
    ),
  },

  {
    to: '/aws-issues',
    label: 'AWS Issues',
    icon: (
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="w-5 h-5"
      >
        <path d="M12 3L2.5 20h19L12 3z" />
        <path d="M12 9v5" />
        <circle
          cx="12"
          cy="17"
          r="1"
        />
      </svg>
    ),
  },
];

export default function Sidebar({ open, onClose }) {
  const { isAdmin, isManager, user, logout } = useAuth();
  const navigate = useNavigate();

  // Manager: count of requests awaiting a decision (badge on the menu item).
  const { unreadCount } = useNotifications();
  const [pendingApprovals, setPendingApprovals] = useState(0);
  useEffect(() => {
    if (!isManager) return;
    let live = true;
    const refresh = () => Promise.all([
      accessService.managerApprovals('PENDING'),
      deploymentService.listManagerApprovals(),
    ]).then(([accessRows, deploymentRows]) => {
      if (live) {
        setPendingApprovals(
          (accessRows || []).filter((row) => row.ManagerStatus === 'PENDING').length
          + (deploymentRows || []).filter((row) => row.ManagerStatus === 'PENDING').length
        );
      }
    }).catch(() => {});
    refresh();
    window.addEventListener('opsflow:data-changed', refresh);
    return () => { live = false; window.removeEventListener('opsflow:data-changed', refresh); };
  }, [isManager, unreadCount]);

  const [confirmOpen, setConfirmOpen] =
    useState(false);

  function confirmLogout() {
    setConfirmOpen(false);

    logout();

    navigate('/login');
  }

  return (
    <>
      {/* Mobile overlay */}
      {open && (
        <div
          className="
            fixed
            inset-0
            bg-slate-950/50
            backdrop-blur-sm
            z-30
            lg:hidden
          "
          onClick={onClose}
        />
      )}

      {/* =========================
          SIDEBAR
      ========================== */}
      <aside
        className={`
          fixed
          lg:sticky
          top-0
          h-screen
          w-64
          bg-[#0B1F3A]
          border-r
          border-[#193B66]
          z-40
          flex
          flex-col
          shadow-xl
          shadow-[#07172B]/20
          transition-transform
          duration-200
          ${open
            ? 'translate-x-0'
            : '-translate-x-full lg:translate-x-0'}
        `}
      >

        {/* =========================
            LOGO / BRAND
        ========================== */}
        <div
          className="
            h-16
            flex
            items-center
            gap-3
            px-5
            border-b
            border-[#193B66]
          "
        >

          {/* Logo */}
          <div
            className="
              h-9
              w-9
              rounded-lg
              bg-[#2563EB]
              flex
              items-center
              justify-center
              text-white
              font-bold
              text-sm
              shadow-md
              shadow-blue-900/30
            "
          >
            OPS
          </div>

          {/* Brand name */}
          <span
            className="
              font-bold
              text-white
              tracking-tight
              text-base
            "
          >
            OPSFlow
          </span>

        </div>

        {/* =========================
            NAVIGATION
        ========================== */}
        <nav
          className="
            flex-1
            overflow-y-auto
            py-5
            px-3
            space-y-1
          "
        >

          {NAV
            .filter(
              (item) =>
                item.to !== '/aws-issues' ||
                canUseAwsIssues(user?.role)
            )
            .map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                onClick={onClose}
                className={({ isActive }) =>
                  `
                  group
                  flex
                  items-center
                  gap-3
                  px-3
                  py-2.5
                  rounded-lg
                  text-sm
                  font-medium
                  transition-all
                  duration-150
                  border
                  border-transparent

                  ${
                    isActive
                      ? `
                        bg-[#2563EB]
                        text-white
                        border-[#3B82F6]
                        shadow-md
                        shadow-blue-950/30
                      `
                      : `
                        text-[#C7D7F2]
                        hover:bg-[#163A63]
                        hover:text-white
                        hover:border-[#234B78]
                      `
                  }
                  `
                }
              >

                {/* Icon */}
                <span
                  className="
                    w-5
                    h-5
                    flex
                    items-center
                    justify-center
                    shrink-0
                  "
                >
                  {item.icon}
                </span>

                {/* Label */}
                <span className="truncate">
                  {isRequesterRole(user?.role) && item.to === '/deployments'
                    ? 'My Deployments'
                    : isRequesterRole(user?.role) && item.to === '/access'
                      ? 'My Access Requests'
                      : item.label}
                </span>

              </NavLink>
            ))}

          {/* =========================
              MANAGER SECTION
          ========================== */}
          {isManager && (
            <>
              <div className="pt-6 pb-2 px-3 text-[11px] font-bold uppercase tracking-wider text-[#60A5FA]">
                Manager
              </div>
              <NavLink
                to="/manager-approvals"
                onClick={onClose}
                className={({ isActive }) =>
                  `group flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-150 border border-transparent ${
                    isActive
                      ? 'bg-[#2563EB] text-white border-[#3B82F6] shadow-md shadow-blue-950/30'
                      : 'text-[#C7D7F2] hover:bg-[#163A63] hover:text-white hover:border-[#234B78]'
                  }`
                }
              >
                <span className="w-5 h-5 flex items-center justify-center shrink-0">
                  <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.8}>
                    <path strokeLinecap="round" strokeLinejoin="round" d="M9 12.75 11.25 15 15 9.75M21 12c0 1.268-.63 2.39-1.593 3.068a3.745 3.745 0 0 1-1.043 3.296 3.745 3.745 0 0 1-3.296 1.043A3.745 3.745 0 0 1 12 21c-1.268 0-2.39-.63-3.068-1.593a3.746 3.746 0 0 1-3.296-1.043 3.745 3.745 0 0 1-1.043-3.296A3.745 3.745 0 0 1 3 12c0-1.268.63-2.39 1.593-3.068a3.745 3.745 0 0 1 1.043-3.297 3.746 3.746 0 0 1 3.296-1.042A3.745 3.745 0 0 1 12 3c1.268 0 2.39.63 3.068 1.593a3.746 3.746 0 0 1 3.296 1.042 3.746 3.746 0 0 1 1.043 3.297A3.745 3.745 0 0 1 21 12Z" />
                  </svg>
                </span>
                <span className="truncate flex-1">Manager Approvals</span>
                {pendingApprovals > 0 && (
                  <span className="ml-auto min-w-[20px] h-5 px-1.5 rounded-full bg-amber-400 text-[#0B1F3A] text-[11px] font-bold flex items-center justify-center">
                    {pendingApprovals}
                  </span>
                )}
              </NavLink>
            </>
          )}

          {/* =========================
              ADMIN SECTION
          ========================== */}
          {isAdmin && (
            <>
              <div
                className="
                  pt-6
                  pb-2
                  px-3
                  text-[11px]
                  font-bold
                  uppercase
                  tracking-wider
                  text-[#60A5FA]
                "
              >
                Admin
              </div>

              {/* User Management */}
              <NavLink
                to="/users"
                onClick={onClose}
                className={({ isActive }) =>
                  `
                  group
                  flex
                  items-center
                  gap-3
                  px-3
                  py-2.5
                  rounded-lg
                  text-sm
                  font-medium
                  transition-all
                  duration-150
                  border
                  border-transparent

                  ${
                    isActive
                      ? `
                        bg-[#2563EB]
                        text-white
                        border-[#3B82F6]
                        shadow-md
                        shadow-blue-950/30
                      `
                      : `
                        text-[#C7D7F2]
                        hover:bg-[#163A63]
                        hover:text-white
                        hover:border-[#234B78]
                      `
                  }
                  `
                }
              >

                {/* User Management Icon */}
                <span
                  className="
                    w-5
                    h-5
                    flex
                    items-center
                    justify-center
                    shrink-0
                  "
                >
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    className="w-5 h-5"
                  >
                    <path d="M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2" />

                    <circle
                      cx="9"
                      cy="7"
                      r="4"
                    />

                    <path d="M19 8v6" />
                    <path d="M22 11h-6" />
                  </svg>
                </span>

                <span>
                  User Management
                </span>

              </NavLink>

              {/* Applications */}
              <NavLink
                to="/applications"
                onClick={onClose}
                className={({ isActive }) =>
                  `group flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-150 border border-transparent ${
                    isActive
                      ? 'bg-[#2563EB] text-white border-[#3B82F6] shadow-md shadow-blue-950/30'
                      : 'text-[#C7D7F2] hover:bg-[#163A63] hover:text-white hover:border-[#234B78]'
                  }`
                }
              >
                <span className="w-5 h-5 flex items-center justify-center shrink-0">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="w-5 h-5">
                    <rect x="3" y="3" width="7" height="7" rx="1.5" />
                    <rect x="14" y="3" width="7" height="7" rx="1.5" />
                    <rect x="3" y="14" width="7" height="7" rx="1.5" />
                    <path d="M17.5 14v7" />
                    <path d="M14 17.5h7" />
                  </svg>
                </span>
                <span>Applications</span>
              </NavLink>
            </>
          )}

        </nav>

        {/* =================================================
            SIGN OUT - BOTTOM OF SIDEBAR
           ================================================= */}
        <div
          className="
            p-3
            border-t
            border-[#193B66]
          "
        >

          <button
            type="button"
            onClick={() =>
              setConfirmOpen(true)
            }
            className="
              w-full
              flex
              items-center
              gap-3
              px-3
              py-3
              rounded-lg
              text-sm
              font-medium
              text-[#C7D7F2]
              bg-[#102B4C]
              border
              border-[#234B78]
              hover:bg-[#163A63]
              hover:text-white
              hover:border-[#32689F]
              transition-all
              duration-150
            "
          >

            {/* Sign out icon */}
            <span
              className="
                w-5
                h-5
                flex
                items-center
                justify-center
                shrink-0
              "
            >
              <svg
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="w-5 h-5"
              >
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />

                <polyline points="16 17 21 12 16 7" />

                <line
                  x1="21"
                  y1="12"
                  x2="9"
                  y2="12"
                />
              </svg>
            </span>

            <span>
              Sign out
            </span>

          </button>

        </div>

      </aside>

      {/* =================================================
          SIGN OUT CONFIRMATION MODAL
         ================================================= */}
      <Modal
        open={confirmOpen}
        onClose={() =>
          setConfirmOpen(false)
        }
        title="Sign out"
        width="max-w-sm"
        variant="brand"
      >
        <div className="space-y-4">

          <div className="flex items-start gap-3">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
            </span>
            <div>
              <p className="text-sm font-semibold text-ink-800">Are you sure you want to sign out?</p>
              <p className="mt-1 text-xs text-ink-500">You can sign back in to continue using OPSFlow.</p>
            </div>
          </div>

          <div className="flex justify-end gap-2">

            <Button
              variant="secondary"
              onClick={() =>
                setConfirmOpen(false)
              }
            >
              Cancel
            </Button>

            <Button
              variant="danger"
              onClick={confirmLogout}
            >
              Sign out
            </Button>

          </div>

        </div>
      </Modal>
    </>
  );
}