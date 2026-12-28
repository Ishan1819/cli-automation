import { LogOut } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function AppLayout({ title, subtitle, children, navItems, activeSection, onNavigate }) {
  const { logout } = useAuth();
  return (
    <div className="min-h-screen">
      <header className={`app-layout-header flex items-center justify-between border-b bg-white px-6 py-4 ${navItems ? "app-layout-header-nav" : ""}`}>
        <div className="app-layout-heading">
          <p className="text-xs font-bold uppercase tracking-widest text-teal">{navItems ? "Aetheris Health" : "Clinic Automation"}</p>
          <h1 className="text-xl font-bold">{title}</h1>
        </div>
        {navItems && (
          <nav className="patient-console-nav" aria-label="Patient portal sections">
            {navItems.map((item) => (
              <button
                type="button"
                key={item.id}
                className={activeSection === item.id ? "is-active" : ""}
                aria-current={activeSection === item.id ? "page" : undefined}
                onClick={() => onNavigate(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>
        )}
        <button onClick={logout} className="patient-console-signout flex items-center gap-2 rounded-lg px-3 py-2 text-sm hover:bg-slate-100">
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
