import { createContext, useContext, useEffect, useState } from "react";
import api from "../services/api";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);

  useEffect(() => {
    localStorage.removeItem("clinic_token");
    localStorage.removeItem("clinic_refresh_token");
    let active = true;
    api.get("/auth/me")
      .then(({ data }) => {
        if (active) setUser(data);
      })
      .catch((error) => {
        if (error.response?.status === 401) {
          return;
        }
        console.error(`Session restoration failed (${error.response?.status || "network error"})`);
      });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const handleExpiredSession = () => setUser(null);
    window.addEventListener("clinic:session-expired", handleExpiredSession);
    return () => window.removeEventListener("clinic:session-expired", handleExpiredSession);
  }, []);

  const saveSession = (data) => {
    setUser({
      id: data.user_id,
      full_name: data.full_name,
      clinic_name: data.clinic_name,
      role: data.role,
      clinic_id: data.clinic_id,
    });
  };

  const login = async (email, password) => {
    const { data } = await api.post("/auth/doctor/login", { email, password });
    saveSession(data);
    return data;
  };

  const loginAdmin = async (email, password) => {
    const { data } = await api.post("/auth/admin/login", { email, password });
    saveSession(data);
    return data;
  };

  const registerAdmin = async (payload) => {
    const { data } = await api.post("/auth/admin/register", payload);
    saveSession(data);
    return data;
  };

  const requestPatientOtp = async (payload) => {
    const endpoint = payload.full_name ? "/auth/patient/signup" : "/auth/patient/login";
    const { data } = await api.post(endpoint, payload);
    return data;
  };

  const verifyPatientOtp = async (payload) => {
    const { data } = await api.post("/auth/patient/verify-otp", payload);
    saveSession(data);
    return data;
  };

  const register = async (payload) => {
    const { data } = await api.post("/auth/doctor/register", payload);
    saveSession(data);
    return data;
  };

  const logout = async () => {
    try {
      await api.post("/auth/logout");
    } catch (error) {
      console.error(`Sign out failed (${error.response?.status || "network error"})`);
    }
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, login, loginAdmin, registerAdmin, requestPatientOtp, verifyPatientOtp, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
