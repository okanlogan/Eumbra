import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  Activity,
  Box,
  Cpu,
  Dna,
  FileCode2,
  FlaskConical,
  PanelLeftClose,
  PanelLeftOpen,
  Wrench,
} from "lucide-react";
import { fetchHealth, fetchTools } from "../lib/api";
import WorkbenchPage from "../pages/WorkbenchPage";

const NAV_ITEMS = [
  { to: "/", label: "Fovea 3D", icon: Box, soon: false },
  { to: "/batch", label: "Batch Analysis", icon: FlaskConical, soon: false },
  { to: "/converter", label: "Format Converter", icon: FileCode2, soon: false },
  { to: "/tools", label: "Tool Manager", icon: Wrench, soon: false },
  { to: "/sequence", label: "Sequence & MSA", icon: Dna, soon: true },
  { to: "/md", label: "MD & Modeling", icon: Activity, soon: true },
];

export default function Layout() {
  const location = useLocation();
  const isWorkbench = location.pathname === "/";

  const [collapsed, setCollapsed] = useState<boolean>(() => {
    const saved = localStorage.getItem("eumbra_sidebar_collapsed");
    if (saved !== null) return saved === "true";
    return true;
  });
  const [backendOk, setBackendOk] = useState<boolean>(false);
  const [usalignOk, setUsalignOk] = useState<boolean>(false);

  const effectiveCollapsed = isWorkbench ? collapsed : false;

  const toggleSidebar = () => {
    setCollapsed((prev) => {
      const next = !prev;
      localStorage.setItem("eumbra_sidebar_collapsed", String(next));
      return next;
    });
  };

  useEffect(() => {
    let active = true;
    Promise.allSettled([fetchHealth(), fetchTools()]).then(([h, t]) => {
      if (!active) return;
      setBackendOk(h.status === "fulfilled" && h.value.status === "ok");
      if (t.status === "fulfilled") {
        const usa = t.value.tools.find((item) => item.id === "usalign");
        setUsalignOk(Boolean(usa?.found));
      }
    });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#0e0b0a] text-[#f2eae4]">
      <aside
        className={`flex shrink-0 flex-col border-r border-[#362b24] bg-[#161210] transition-all duration-150 ${
          effectiveCollapsed ? "w-12" : "w-60"
        }`}
      >
        <div
          className={`flex items-center border-b border-[#362b24] ${
            effectiveCollapsed ? "justify-center py-3" : "justify-between px-4 py-3.5"
          }`}
        >
          <div className="flex items-center gap-2.5">
            <div
              title="Eumbra — Fovea 3D Workbench"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded bg-gradient-to-br from-[#c68b59] to-[#8c5a32] shadow-inner"
            >
              <svg viewBox="0 0 24 24" className="h-4 w-4 text-[#f2eae4]" fill="none" stroke="currentColor" strokeWidth="1.9">
                <circle cx="12" cy="12" r="8.2" strokeOpacity="0.85" />
                <circle cx="12" cy="12" r="4.2" strokeOpacity="0.95" />
                <circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none" />
                <path d="M12 2.2v2.1M12 19.7v2.1M2.2 12h2.1M19.7 12h2.1" strokeLinecap="round" />
              </svg>
            </div>
            {!effectiveCollapsed && (
              <div>
                <div className="text-sm font-bold tracking-tight text-[#f2eae4]">Eumbra</div>
                <div className="text-[10px] font-medium text-[#b0a195]">Bioinformatics Suite</div>
              </div>
            )}
          </div>

          {!effectiveCollapsed && isWorkbench && (
            <button
              type="button"
              onClick={toggleSidebar}
              title="Collapse sidebar"
              className="text-[#b0a195] hover:text-[#f2eae4]"
            >
              <PanelLeftClose className="h-4 w-4" />
            </button>
          )}
        </div>

        <nav className="flex-1 space-y-1 p-1.5">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === "/"}
                title={item.label}
                className={({ isActive }) =>
                  `group flex items-center ${
                    effectiveCollapsed ? "justify-center px-0 py-2" : "justify-between px-2.5 py-2"
                  } text-xs font-medium transition-colors ${
                    isActive
                      ? "bg-[#c68b59]/[0.18] text-[#e6b88a] border-l-2 border-l-[#c68b59]"
                      : "text-[#b0a195] hover:bg-[#2b231e] hover:text-[#f2eae4]"
                  }`
                }
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!effectiveCollapsed && <span>{item.label}</span>}
                </span>
                {!effectiveCollapsed && item.soon && (
                  <span className="bg-[#201a16] px-1.5 py-0.5 text-[9px] font-semibold uppercase text-[#7c6d62]">
                    Soon
                  </span>
                )}
              </NavLink>
            );
          })}
        </nav>

        <div className="border-t border-[#362b24] p-2 text-[11px] text-[#b0a195]">
          {effectiveCollapsed ? (
            <div className="flex flex-col items-center gap-2">
              {isWorkbench && (
                <button
                  type="button"
                  onClick={toggleSidebar}
                  title="Expand sidebar"
                  className="text-[#b0a195] hover:text-[#f2eae4]"
                >
                  <PanelLeftOpen className="h-4 w-4" />
                </button>
              )}
              <span
                title={backendOk ? "Backend API Connected" : "Checking Backend..."}
                className={`h-2 w-2 rounded-full ${backendOk ? "bg-emerald-400" : "bg-amber-400"}`}
              />
              <span
                title={usalignOk ? "USalign Ready" : "USalign Not Found"}
                className={`h-2 w-2 rounded-full ${usalignOk ? "bg-[#c68b59]" : "bg-[#e06c58]"}`}
              />
            </div>
          ) : (
            <div className="space-y-1.5 px-1.5 py-1">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5">
                  <Cpu className="h-3.5 w-3.5 text-[#7c6d62]" />
                  Backend API
                </span>
                <span className={`font-medium ${backendOk ? "text-emerald-400" : "text-amber-400"}`}>
                  {backendOk ? "Connected" : "Checking..."}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span>USalign Engine</span>
                <span className={`font-medium ${usalignOk ? "text-emerald-400" : "text-[#e06c58]"}`}>
                  {usalignOk ? "Ready" : "Not Found"}
                </span>
              </div>
            </div>
          )}
        </div>
      </aside>

      <main className="relative flex-1 overflow-hidden bg-[#0e0b0a]">
        <div className={isWorkbench ? "h-full w-full" : "hidden"}>
          <WorkbenchPage isActive={isWorkbench} />
        </div>
        <div className={isWorkbench ? "hidden" : "h-full w-full overflow-y-auto"}>
          <Outlet />
        </div>
      </main>
    </div>
  );
}
