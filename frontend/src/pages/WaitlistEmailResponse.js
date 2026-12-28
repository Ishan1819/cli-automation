import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import api from "../services/api";

export default function WaitlistEmailResponse() {
  const [params] = useSearchParams();
  const token = params.get("token");
  const action = params.get("action");
  const [message, setMessage] = useState("Processing your response…");
  const [failed, setFailed] = useState(false);
  const submitted = useRef(false);

  useEffect(() => {
    if (submitted.current) return;
    submitted.current = true;
    if (!token || !["accept", "decline"].includes(action)) {
      setMessage("This appointment offer link is invalid.");
      setFailed(true);
      return;
    }

    api.post("/waitlist/email-response", { token, action })
      .then(() => {
        setMessage(action === "accept"
          ? "Appointment confirmed. A confirmation email has been sent."
          : "You declined the offer. The slot has been offered to the next patient.");
      })
      .catch((error) => {
        setMessage(error.response?.data?.detail || "Unable to process this appointment offer.");
        setFailed(true);
      });
  }, [action, token]);

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-16">
      <section className="mx-auto max-w-lg rounded-xl border bg-white p-8 text-center shadow-sm">
        <h1 className="text-2xl font-bold text-slate-800">
          {failed ? "Offer response" : "Appointment offer"}
        </h1>
        <p className={`mt-4 text-sm ${failed ? "text-red-700" : "text-slate-600"}`} role="status">
          {message}
        </p>
      </section>
    </main>
  );
}
