import axios from "axios";

const api = axios.create({
  baseURL: process.env.REACT_APP_API_BASE_URL || "http://localhost:8001/api/v1",
  withCredentials: true,
});
let refreshRequest = null;

api.interceptors.response.use(
  (response) => response,
  async (error) => {
    const request = error.config;
    const authRoutes = [
      "/auth/doctor/login",
      "/auth/doctor/register",
      "/auth/admin/login",
      "/auth/admin/register",
      "/auth/patient/login",
      "/auth/patient/signup",
      "/auth/patient/verify-otp",
      "/auth/refresh",
      "/auth/logout",
    ];
    if (
      error.response?.status !== 401
      || !request
      || request._retry
      || authRoutes.includes(request.url)
    ) {
      return Promise.reject(error);
    }

    request._retry = true;
    if (!refreshRequest) {
      refreshRequest = api.post("/auth/refresh")
        .then(({ data }) => data)
        .catch((refreshError) => {
          clearStoredSession();
          throw refreshError;
        })
        .finally(() => {
          refreshRequest = null;
        });
    }

    try {
      await refreshRequest;
      return api(request);
    } catch (refreshError) {
      return Promise.reject(refreshError);
    }
  },
);

function clearStoredSession() {
  window.dispatchEvent(new Event("clinic:session-expired"));
}

export default api;
