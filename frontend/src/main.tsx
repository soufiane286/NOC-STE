import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import "./index.css";
import { AuthProvider, useAuth } from "./lib/auth";
import { Loading, ToastProvider } from "./components/ui";
import Layout from "./components/Layout";
import Login, { ForcedPasswordChange } from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Sites from "./pages/Sites";
import SiteDetail from "./pages/SiteDetail";
import EquipmentPage from "./pages/Equipment";
import EquipmentDetail from "./pages/EquipmentDetail";
import UsersPage from "./pages/Users";
import SettingsPage from "./pages/Settings";
import { ThemeProvider } from "./lib/theme";
import InterfacesPage from "./pages/Interfaces";
import IpamPage, { SubnetDetail } from "./pages/Ipam";
import VlansPage, { ScopeDetail } from "./pages/Vlans";
import ClientsPage, { ClientDetail } from "./pages/Clients";
import ReservationsPage, { ApprovalsPage, ReservationDetail, ReservationWizard } from "./pages/Reservations";
import LegacyPage, { BatchDetail } from "./pages/Legacy";
import OperationsPage, { IncidentDetail } from "./pages/Operations";
import ReportsPage from "./pages/Reports";
import VendorsPage, { VendorDetailPage } from "./pages/Vendors";
import ApiAccessPage from "./pages/ApiAccess";

const MapPage = lazy(() => import("./pages/MapPage"));
const TopologyPage = lazy(() => import("./pages/Topology"));

function App() {
  const { user, loading } = useAuth();
  if (loading) return <Loading label="Starting…" />;
  if (!user) return <Login />;
  if (user.must_change_password) return <ForcedPasswordChange />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="sites" element={<Sites />} />
        <Route path="sites/:id" element={<SiteDetail />} />
        <Route path="equipment" element={<EquipmentPage />} />
        <Route path="equipment/:id" element={<EquipmentDetail />} />
        <Route path="interfaces" element={<InterfacesPage />} />
        <Route path="ipam" element={<IpamPage />} />
        <Route path="ipam/subnets/:id" element={<SubnetDetail />} />
        <Route path="vlans" element={<VlansPage />} />
        <Route path="vlans/:id" element={<ScopeDetail />} />
        <Route path="clients" element={<ClientsPage />} />
        <Route path="clients/:id" element={<ClientDetail />} />
        <Route path="reservations" element={<ReservationsPage />} />
        <Route path="reservations/new" element={<ReservationWizard />} />
        <Route path="reservations/:id" element={<ReservationDetail />} />
        <Route path="reservations/:id/edit" element={<ReservationWizard />} />
        <Route path="approvals" element={<ApprovalsPage />} />
        <Route path="map" element={<Suspense fallback={<Loading />}><MapPage /></Suspense>} />
        <Route path="topology" element={<Suspense fallback={<Loading />}><TopologyPage /></Suspense>} />
        <Route path="legacy" element={<LegacyPage />} />
        <Route path="legacy/:id" element={<BatchDetail />} />
        <Route path="incidents" element={<OperationsPage />} />
        <Route path="incidents/:id" element={<IncidentDetail />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="vendors" element={<VendorsPage />} />
        <Route path="vendors/:id" element={<VendorDetailPage />} />
        <Route path="account/api" element={<ApiAccessPage />} />
        <Route path="users" element={<UsersPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<div className="py-20 text-center text-muted">Page not found.</div>} />
      </Route>
    </Routes>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <ThemeProvider>
        <ToastProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </ToastProvider>
      </ThemeProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
