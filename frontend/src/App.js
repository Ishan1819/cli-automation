import { useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import AuthPage from "./pages/AuthPage";
import DoctorDashboard from "./pages/DoctorDashboard";
import PatientConsole, { PatientOtpAccess } from "./pages/PatientConsole";
import PatientLandingPage from "./pages/PatientLandingPage";
import { useAuth } from "./context/AuthContext";

function DoctorRoute() {
  const { user } = useAuth();
  if (user?.role === "doctor") return <DoctorDashboard />;
  return <AuthPage />;
}

function PatientRoute() {
  const { user } = useAuth();
  const [showOtp, setShowOtp] = useState(false);

  useEffect(() => {
    if (!user) setShowOtp(false);
  }, [user]);

  if (user?.role === "doctor") return <Navigate to="/doctor" replace />;
  if (user?.role === "patient") return <PatientConsole />;
  if (showOtp) return <PatientOtpAccess onBack={() => setShowOtp(false)} />;
  return <PatientLandingPage onOpenPortal={() => setShowOtp(true)} />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<PatientRoute />} />
      <Route path="/doctor" element={<DoctorRoute />} />
      <Route path="/doctors" element={<Navigate to="/doctor" replace />} />
      <Route path="/login" element={<Navigate to="/doctor" replace />} />
      <Route path="/patient" element={<Navigate to="/" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
