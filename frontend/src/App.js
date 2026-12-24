import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AuthPage from "./pages/AuthPage";
import DoctorDashboard from "./pages/DoctorDashboard";
import AdminPortal from "./pages/AdminPortal";
import PatientConsole, { PatientOtpAccess } from "./pages/PatientConsole";
import PatientLandingPage from "./pages/PatientLandingPage";
import WaitlistEmailResponse from "./pages/WaitlistEmailResponse";
import { useAuth } from "./context/AuthContext";

function DoctorRoute() {
  const { user } = useAuth();
  if (user?.role === "doctor") return <DoctorDashboard />;
  if (user?.role === "admin") return <Navigate to="/admin" replace />;
  return <AuthPage />;
}

function AdminRoute() {
  const { user } = useAuth();
  if (user?.role === "doctor") return <Navigate to="/doctor" replace />;
  if (user?.role === "patient") return <Navigate to="/" replace />;
  return <AdminPortal />;
}

function PatientRoute() {
  const { user } = useAuth();
  const [showOtp, setShowOtp] = useState(false);

  useEffect(() => {
    if (!user) setShowOtp(false);
  }, [user]);

  if (user?.role === "doctor") return <Navigate to="/doctor" replace />;
  if (user?.role === "admin") return <Navigate to="/admin" replace />;
  if (user?.role === "patient") return <PatientConsole />;
  if (showOtp) return <PatientOtpAccess onBack={() => setShowOtp(false)} />;
  return <PatientLandingPage onOpenPortal={() => setShowOtp(true)} />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/waitlist/respond" element={<WaitlistEmailResponse />} />
      <Route path="/" element={<PatientRoute />} />
      <Route path="/doctor" element={<DoctorRoute />} />
      <Route path="/admin" element={<AdminRoute />} />
      <Route path="/doctors" element={<Navigate to="/doctor" replace />} />
      <Route path="/login" element={<Navigate to="/doctor" replace />} />
      <Route path="/patient" element={<Navigate to="/" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
