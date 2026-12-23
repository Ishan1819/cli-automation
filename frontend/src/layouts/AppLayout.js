import { LogOut } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function AppLayout({ title, subtitle, children }) {
  const { logout } = useAuth();
  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <div>
          <p className="text-xs font-bold uppercase tracking-widest text-teal">Clinic Automation</p>
          <h1 className="text-xl font-bold">{title}</h1>
        </div>
        <button onClick={logout} className="flex items-center gap-2 rounded-lg px-3 py-2 text-sm hover:bg-slate-100">
          <LogOut size={16} /> Sign out
        </button>
      </header>
      <main className="mx-auto max-w-6xl p-6">
        {subtitle && <p className="mb-6 text-slate-500">{subtitle}</p>}
        {children}
      </main>
    </div>
  );
}
