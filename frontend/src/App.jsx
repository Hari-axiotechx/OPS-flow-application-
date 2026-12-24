import {
  useState,
  useEffect,
} from "react";

import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useNavigate,
} from "react-router-dom";

import {
  AuthProvider,
  useAuth,
} from "./context/AuthContext";

import {
  ToastProvider,
} from "./context/ToastContext";

import {
  NotificationProvider,
} from "./context/NotificationContext";

import AppLayout from "./components/layout/AppLayout";
import SplashScreen from "./components/SplashScreen";

import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";

import DeploymentRequests from "./pages/DeploymentRequests";
import DeploymentDetail from "./pages/DeploymentDetail";

import AccessRequests from "./pages/AccessRequests";
import AccessDetail from "./pages/AccessDetail";

import AwsIssues from "./pages/AwsIssues";
import AwsIssueDetail from "./pages/AwsIssueDetail";

import UserManagement from "./pages/UserManagement";
import UserProfileView from "./pages/UserProfileView";
import Applications from "./pages/Applications";
import Profile from "./pages/Profile";
import ManagerApprovals from "./pages/ManagerApprovals";
import SoftwareCatalog from "./pages/SoftwareCatalog";


/* =========================================================
   PROTECTED ROUTE
   ========================================================= */

function ProtectedRoute({
  children,
  adminOnly = false,
  managerOnly = false,
}) {
  const {
    user,
    loading,
    isAdmin,
    isManager,
  } = useAuth();

  /* Authentication is still loading */
  if (loading) {
    return (
      <div className="app-loading-screen">
        <div className="app-loading-bg" />
        <div className="app-loading-content">
          <div className="app-loading-logo">OPS</div>
          <div className="app-loading-title">OPSFlow</div>
          <div className="app-loading-bar">
            <div className="app-loading-bar-fill" />
          </div>
          <p className="app-loading-text">Loading your workspace…</p>
        </div>
      </div>
    );
  }

  /* User is not logged in */
  if (!user) {
    return <Navigate to="/login" replace />;
  }

  /* Admin-only page */
  if (adminOnly && !isAdmin) {
    return <Navigate to="/" replace />;
  }

  /* Manager-only page */
  if (managerOnly && !isManager) {
    return <Navigate to="/" replace />;
  }

  return children;
}


/* =========================================================
   SPLASH GATE
   Shows the OPSFlow loading animation on every load / refresh,
   then hands off to the router (which decides login vs
   dashboard based on auth state).
   ========================================================= */

function SplashGate({ children }) {
  // The loading screen is shown on EVERY page load / refresh (login page included):
  //  - for at least 0.9 s, so it never flashes and vanishes, and
  //  - for as long as the login check (bootstrap) is still running.
  const { loading } = useAuth();
  const [minTimePassed, setMinTimePassed] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setMinTimePassed(true), 900);
    return () => clearTimeout(timer);
  }, []);

  if (!minTimePassed || loading) {
    return <SplashScreen />;
  }

  return children;
}


/* =========================================================
   APPLICATION ROUTES
   ========================================================= */

function AppRoutes() {
  return (
    <Routes>

      {/* ===================================================
          LOGIN
          =================================================== */}

      <Route
        path="/login"
        element={<Login />}
      />


      {/* ===================================================
          PROTECTED APPLICATION
          =================================================== */}

      <Route
        path="/"
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >

        {/* =================================================
            DASHBOARD
            ================================================= */}

        <Route
          index
          element={<Dashboard />}
        />


        {/* =================================================
            DEPLOYMENTS
            ================================================= */}

        <Route
          path="deployments"
          element={<DeploymentRequests />}
        />

        <Route
          path="deployments/:id"
          element={<DeploymentDetail />}
        />


        {/* =================================================
            ACCESS REQUESTS
            ================================================= */}

        <Route
          path="access"
          element={<AccessRequests />}
        />

        <Route
          path="access/:id"
          element={<AccessDetail />}
        />


        {/* =================================================
            AWS ISSUES
            DEVELOPER, QA AND DEVOPS
            ================================================= */}

        <Route
          path="aws-issues"
          element={<AwsIssues />}
        />

        <Route
          path="aws-issues/:id"
          element={<AwsIssueDetail />}
        />


        {/* =================================================
            READ / WRITE APPROVALS
            MANAGER ONLY
            ================================================= */}

        <Route
          path="manager-approvals"
          element={
            <ProtectedRoute managerOnly>
              <ManagerApprovals />
            </ProtectedRoute>
          }
        />


        {/* =================================================
            PROFILE
            ================================================= */}

        <Route path="software-catalog" element={<SoftwareCatalog />} />
        <Route
          path="profile"
          element={<Profile />}
        />


        {/* =================================================
            USER MANAGEMENT
            ADMIN ONLY
            ================================================= */}

        <Route
          path="users"
          element={
            <ProtectedRoute adminOnly>
              <UserManagement />
            </ProtectedRoute>
          }
        />

        {/* =================================================
            APPLICATIONS
            ADMIN ONLY — add new applications
            ================================================= */}

        <Route
          path="users/:id"
          element={
            <ProtectedRoute adminOnly>
              <UserProfileView />
            </ProtectedRoute>
          }
        />

        <Route
          path="applications"
          element={
            <ProtectedRoute adminOnly>
              <Applications />
            </ProtectedRoute>
          }
        />

      </Route>


      {/* ===================================================
          UNKNOWN ROUTES
          =================================================== */}

      <Route
        path="*"
        element={<Navigate to="/" replace />}
      />

    </Routes>
  );
}


/* =========================================================
   APP
   ========================================================= */

export default function App() {
  return (
    <BrowserRouter>

      <ToastProvider>

        <AuthProvider>

          <NotificationProvider>

            <SplashGate>
              <AppRoutes />
            </SplashGate>

          </NotificationProvider>

        </AuthProvider>

      </ToastProvider>

    </BrowserRouter>
  );
}